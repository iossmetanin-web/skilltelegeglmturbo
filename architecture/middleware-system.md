# Middleware System: Complete Reference for aiogram 3.x

> When to use outer vs inner middleware, data passing, error handling, and production-ready patterns.

---

## 1. Middleware Types at a Glance

| Type | Position | Runs When | Typical Use |
|------|----------|-----------|-------------|
| **Outer** | Before filters | Every update for that event type | Logging, rate limiting, DB session, auth |
| **Inner** | After filters pass | Only on matching handlers | Response wrapping, telemetry |
| **Error** | On exception | Any handler raises | Error reporting, recovery |

```mermaid
flowchart LR
    subgraph "Per Update"
        A[Update arrives] --> B[Outer MW 1]
        B --> C[Outer MW 2]
        C --> D{Filters pass?}
        D -->|No| E[Next router]
        D -->|Yes| F[Inner MW 1]
        F --> G[Handler]
        G --> H[Inner MW 1 — after]
        H --> I[Outer MW 2 — after]
        I --> J[Outer MW 1 — after]
    end
```

---

## 2. Outer Middleware

### Registration

```python
from aiogram import BaseMiddleware, Router

router = Router()

# Default: outer=True (applies to all events of this type)
router.message.middleware(MyMiddleware())

# Explicit
router.callback_query.middleware(MyMiddleware(), outer=True)
```

### Execution Order

Middleware execute in **registration order** on the way in, and **reverse order** on the way out.

```python
router.message.middleware(MiddlewareA())  # Runs 1st in, 2nd out
router.message.middleware(MiddlewareB())  # Runs 2nd in, 1st out
```

### Outer Middleware vs Router-Level Filters

| Approach | Can do async work? | Short-circuits update? | Runs on every event? |
|----------|-------------------|----------------------|---------------------|
| Outer middleware | ✅ Yes | ✅ Yes (don't call handler) | ✅ Yes (for that event type) |
| Router filter | ✅ Yes | ✅ Yes (update goes to next router) | ✅ Yes (evaluated before any handler) |

**Rule of thumb**: Use outer middleware when you need a cleanup phase (try/finally). Use router filters for simple acceptance/rejection.

---

## 3. Inner Middleware

Inner middleware runs only after all filters pass. Use it for handler-specific cross-cutting logic.

```python
from aiogram import BaseMiddleware

class ResponseTimerMiddleware(BaseMiddleware):
    """Track how long handlers take to respond."""
    async def __call__(self, handler, event, data):
        start = time.perf_counter()
        try:
            return await handler(event, data)
        finally:
            elapsed = time.perf_counter() - start
            logger.info(f"Handler for {type(event).__name__} took {elapsed:.3f}s")

# inner=True is the default when not specifying outer
router.message.middleware(ResponseTimerMiddleware())
```

**When to use inner over outer**:
- You only care about successful filter matches (don't track rejected updates).
- You need access to handler-specific data injected by filters.

---

## 4. The BaseMiddleware Protocol

```python
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from typing import Any, Callable, Dict, Awaitable

class BaseMiddleware:
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        """
        handler  — The next middleware or final handler.
        event    — The Telegram update object (Message, CallbackQuery, etc.)
        data     — Mutable dict shared across the chain.
        Returns  — Whatever the handler returns (usually None).
        """
        return await handler(event, data)
```

### Minimal Viable Middleware

```python
class SpyMiddleware(BaseMiddleware):
    """Log every event type passing through."""
    async def __call__(self, handler, event, data):
        logger.debug(f"[SPY] {type(event).__name__} from user {event.from_user.id}")
        return await handler(event, data)
```

### Middleware That Short-Circuits

```python
class MaintenanceMiddleware(BaseMiddleware):
    """Block all updates during maintenance."""
    def __init__(self, is_maintenance: Callable[[], bool]):
        self.is_maintenance = is_maintenance

    async def __call__(self, handler, event, data):
        if self.is_maintenance():
            if hasattr(event, "message"):
                await event.message.answer("🚧 Bot is under maintenance. Try again later.")
            return  # Don't call handler — update is consumed
        return await handler(event, data)
```

---

## 5. Data Passing Between Middleware

The `data` dict is the communication channel. aiogram pre-populates it with:

| Key | Type | Source |
|-----|------|--------|
| `event_from_user` | `User` | Auto-extracted from update |
| `event_chat` | `Chat` | Auto-extracted from update |
| `state` | `FSMContext` | Auto-injected if FSM storage exists |
| `bot` | `Bot` | Auto-injected |
| `event` | Original event | The raw TelegramObject |

### Writing to data

```python
class DbSessionMiddleware(BaseMiddleware):
    def __init__(self, session_factory):
        self.session_factory = session_factory

    async def __call__(self, handler, event, data):
        async with self.session_factory() as session:
            data["session"] = session
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise
```

### Reading from data in handlers

```python
from sqlalchemy.ext.asyncio import AsyncSession

@router.message(CommandStart())
async def start_handler(message: Message, session: AsyncSession, state: FSMContext):
    user = await session.get(User, message.from_user.id)
    # session and state were injected by middleware
```

### Reading from data in downstream middleware

```python
class AuditMiddleware(BaseMiddleware):
    """Log actions — requires session from upstream middleware."""
    async def __call__(self, handler, event, data):
        session: AsyncSession = data["session"]  # Must be registered before this MW
        result = await handler(event, data)
        await log_audit_entry(session, event)
        return result

# Registration order matters:
router.message.middleware(DbSessionMiddleware(session_factory))  # 1st — sets data["session"]
router.message.middleware(AuditMiddleware())                       # 2nd — reads data["session"]
```

---

## 6. Error Middleware

Error middleware catches exceptions from handlers and other middleware.

```python
class ErrorReportingMiddleware(BaseMiddleware):
    """Send errors to monitoring and notify user."""
    def __init__(self, admin_chat_id: int):
        self.admin_chat_id = admin_chat_id

    async def __call__(self, handler, event, data):
        try:
            return await handler(event, data)
        except Exception as e:
            logger.exception(f"Unhandled error: {e}")

            # Notify user
            if hasattr(event, "message"):
                try:
                    await event.message.answer(
                        "⚠️ An error occurred. Our team has been notified."
                    )
                except Exception:
                    pass  # Even the error message failed

            # Notify admin
            try:
                await data["bot"].send_message(
                    self.admin_chat_id,
                    f"🚨 Error in {type(event).__name__}:\n{e}\n\n"
                    f"User: {event.from_user.id if event.from_user else 'N/A'}"
                )
            except Exception:
                pass

            # Re-raise if you want the error observer to also fire
            raise
```

---

## 7. Production Middleware Patterns

### 7.1 Database Session Middleware

```python
class DbSessionMiddleware(BaseMiddleware):
    def __init__(self, session_factory):
        self.session_factory = session_factory

    async def __call__(self, handler, event, data):
        async with self.session_factory() as session:
            data["session"] = session
            data["session_factory"] = self.session_factory
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise
```

### 7.2 Rate Limiting Middleware

```python
import time
from collections import defaultdict

class RateLimitMiddleware(BaseMiddleware):
    def __init__(self, max_requests: int = 5, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window = window_seconds
        self._buckets: dict[int, list[float]] = defaultdict(list)

    async def __call__(self, handler, event, data):
        user_id = event.from_user.id if event.from_user else 0
        now = time.time()

        # Prune old entries
        self._buckets[user_id] = [
            t for t in self._buckets[user_id] if now - t < self.window
        ]

        if len(self._buckets[user_id]) >= self.max_requests:
            if hasattr(event, "message"):
                await event.message.answer(
                    f"⚠️ Rate limit: {self.max_requests} requests per {self.window}s."
                )
            return

        self._buckets[user_id].append(now)
        return await handler(event, data)
```

### 7.3 User Registration Middleware

```python
class AutoRegisterMiddleware(BaseMiddleware):
    """Ensure every user exists in the database."""
    async def __call__(self, handler, event, data):
        user = event.from_user
        if not user:
            return await handler(event, data)

        session: AsyncSession = data["session"]
        db_user = await session.get(User, user.id)

        if db_user is None:
            db_user = User(
                id=user.id,
                username=user.username,
                first_name=user.first_name,
                last_name=user.last_name,
                language_code=user.language_code,
                registered_at=datetime.utcnow(),
            )
            session.add(db_user)
            logger.info(f"New user registered: {user.id} (@{user.username})")
        else:
            # Update stale fields
            db_user.username = user.username
            db_user.first_name = user.first_name
            db_user.last_name = user.last_name
            db_user.last_active_at = datetime.utcnow()

        return await handler(event, data)
```

### 7.4 Language Detection Middleware

```python
class LanguageMiddleware(BaseMiddleware):
    """Detect user language and inject i18n function."""
    def __init__(self, translations: dict):
        self.translations = translations

    async def __call__(self, handler, event, data):
        session: AsyncSession = data["session"]
        user = event.from_user

        # DB-stored preference > Telegram language_code > default
        if user:
            db_user = await session.get(User, user.id)
            lang = db_user.language if db_user and db_user.language else user.language_code or "en"
        else:
            lang = "en"

        def t(key: str) -> str:
            return self.translations.get(lang, {}).get(key, self.translations["en"].get(key, key))

        data["lang"] = lang
        data["t"] = t  # Translation function
        return await handler(event, data)

# Handler usage:
@router.message(CommandStart())
async def start(message: Message, t: Callable[[str], str]):
    await message.answer(t("welcome_message"))
```

### 7.5 Structured Logging Middleware

```python
import uuid

class LoggingMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        request_id = str(uuid.uuid4())[:8]
        user_id = event.from_user.id if event.from_user else "system"
        event_type = type(event).__name__

        logger.info(
            "[%s] START %s user=%s",
            request_id, event_type, user_id,
        )
        start = time.perf_counter()

        try:
            result = await handler(event, data)
            elapsed = (time.perf_counter() - start) * 1000
            logger.info(
                "[%s] DONE %s user=%s %.1fms",
                request_id, event_type, user_id, elapsed,
            )
            return result
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            logger.error(
                "[%s] FAIL %s user=%s %.1fms error=%s",
                request_id, event_type, user_id, elapsed, e,
            )
            raise
```

---

## 8. Middleware Registration Checklist

| Pattern | Registration | Scope |
|---------|-------------|-------|
| DB session | `router.message.middleware(DbSessionMW())` | All message handlers on this router |
| Rate limiting | `dp.message.middleware(RateLimitMW())` | Global — all messages |
| User registration | `dp.message.middleware(AutoRegisterMW())` | Global — all messages |
| Language detection | `dp.message.middleware(LanguageMW())` | Global — all messages |
| Admin auth | `admin_router.callback_query.middleware(AdminAuthMW())` | Admin callbacks only |
| Response timing | `router.message.middleware(TimerMW())` | Specific router |
| Error reporting | `dp.message.middleware(ErrorMW())` | Global — catches all |

---

## 9. Anti-Patterns

| Anti-Pattern | Problem | Solution |
|-------------|---------|----------|
| Heavy work in middleware | Blocks all updates | Move to handler or background task |
| Mutable shared state | Race conditions across updates | Use Redis or per-request data only |
| Middleware depends on registration order | Silent failures when reordered | Document dependencies explicitly |
| Swallowing exceptions | Error observer never fires | Always re-raise unless intentionally handled |
| Using `global` for caches | Memory leaks, not multi-process safe | Use Redis with TTL |