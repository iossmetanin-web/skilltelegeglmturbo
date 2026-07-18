# Middleware Patterns — telegram-ai-master

Production middleware that runs on every update. First registered = outermost wrapper.

## Registration Order

```python
dp.message.middleware(RateLimitMiddleware(redis))       # 2. Rate limiting
dp.message.middleware(UserAutoRegisterMiddleware(uow_fn))  # 3. Ensure user exists
dp.message.middleware(StructuredLoggingMiddleware())    # 4. Logging
dp.callback_query.middleware(RateLimitMiddleware(redis))
dp.callback_query.middleware(StructuredLoggingMiddleware())
```

## 1. Rate Limiter — Redis Sliding Window

```python
# src/bot/middleware/rate_limit_middleware.py
import time
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery
from redis.asyncio import Redis

class RateLimitMiddleware(BaseMiddleware):
    """Redis sliding window: 30 msg/min, 5 callbacks/sec per user."""
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def _is_limited(self, key: str, max_req: int, window: int) -> bool:
        now = time.time()
        pipe = self._redis.pipeline(transaction=False)
        pipe.zremrangebyscore(key, 0, now - window)
        pipe.zadd(key, {f"{now}": now})
        pipe.zcard(key)
        pipe.expire(key, window)
        _, _, count, _ = await pipe.execute()
        return count > max_req

    async def __call__(self, handler, event: TelegramObject, data: dict) -> Any:
        user_id = getattr(getattr(event, "from_user", None), "id", None)
        if user_id is None:
            return await handler(event, data)
        if isinstance(event, CallbackQuery):
            if await self._is_limited(f"rl:cb:{user_id}", 5, 1):
                await event.answer("Too many requests.", show_alert=True)
                return None
        elif isinstance(event, Message):
            if await self._is_limited(f"rl:msg:{user_id}", 30, 60):
                await event.answer("Rate limit exceeded. Wait a minute.")
                return None
        return await handler(event, data)
```

## 2. User Auto-Registration

```python
# src/bot/middleware/user_auto_register_middleware.py
import logging
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery

logger = logging.getLogger(__name__)

class UserAutoRegisterMiddleware(BaseMiddleware):
    """Ensure every user has a DB record before the handler runs."""
    def __init__(self, uow_factory) -> None:
        self._uow_factory = uow_factory

    async def __call__(self, handler, event: TelegramObject, data: dict) -> Any:
        tg_user = None
        if isinstance(event, Message) and event.from_user:
            tg_user = event.from_user
        elif isinstance(event, CallbackQuery) and event.from_user:
            tg_user = event.from_user
        if tg_user is None:
            return await handler(event, data)

        async with self._uow_factory() as uow:
            user, created = await uow.users.get_or_create(
                telegram_id=tg_user.id, username=tg_user.username,
                first_name=tg_user.first_name)
            if created:
                logger.info("Auto-registered user", extra={"user_id": user.id})
            await uow.commit()
            data["current_user"] = user
        return await handler(event, data)
```

## 3. Structured Logging

```python
# src/bot/middleware/structured_logging_middleware.py
import time, logging
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery

logger = logging.getLogger(__name__)

class StructuredLoggingMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: dict) -> Any:
        meta = self._meta(event)
        start = time.perf_counter()
        try:
            result = await handler(event, data)
            ms = (time.perf_counter() - start) * 1000
            logger.info("Update handled", extra={**meta, "duration_ms": round(ms, 2)})
            return result
        except Exception:
            ms = (time.perf_counter() - start) * 1000
            logger.exception("Update failed", extra={**meta, "duration_ms": round(ms, 2)})
            raise

    @staticmethod
    def _meta(event: TelegramObject) -> dict:
        uid = chat_id = text = None
        if isinstance(event, Message):
            uid = event.from_user.id if event.from_user else None
            chat_id, text = event.chat.id, (event.text or "")[:20]
        elif isinstance(event, CallbackQuery):
            uid = event.from_user.id if event.from_user else None
            chat_id = event.message.chat.id if event.message else None
            text = (event.data or "")[:20]
        return {"user_id": uid, "chat_id": chat_id, "type": type(event).__name__, "preview": text}
```

## 4. Error Recovery

```python
# src/bot/middleware/error_recovery_middleware.py
from aiogram import BaseMiddleware, Bot
from aiogram.types import TelegramObject, Message, CallbackQuery

class ErrorRecoveryMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: dict) -> Any:
        try:
            return await handler(event, data)
        except Exception:
            bot: Bot | None = data.get("bot")
            cid = None
            if isinstance(event, Message): cid = event.chat.id
            elif isinstance(event, CallbackQuery) and event.message: cid = event.message.chat.id
            if bot and cid:
                try:
                    await bot.send_message(cid, "An internal error occurred. Try again later.")
                except Exception: pass
            return None  # Swallow — bot stays alive
```

## Decision Table

| Need | Class | Depends On |
|------|-------|------------|
| Prevent flooding | `RateLimitMiddleware` | `Redis` |
| Auto-create users | `UserAutoRegisterMiddleware` | `UnitOfWork` factory |
| Request/response logs | `StructuredLoggingMiddleware` | None |
| Catch unhandled errors | `ErrorRecoveryMiddleware` | `Bot` |