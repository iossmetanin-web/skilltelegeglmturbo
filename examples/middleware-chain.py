"""
Middleware Chain — Structured logging, database session, and rate limiting.

This file shows three production middleware implementations and how they
compose on the dispatcher. The order of registration matters: middleware
registered later wraps the handlers more tightly.

Registration order on dispatcher (outermost → innermost):
  1. StructuredLoggingMiddleware  — logs every update with timing
  2. RateLimitMiddleware          — rejects requests exceeding threshold
  3. DbSessionMiddleware          — provides a DB session per request

Each middleware demonstrates the BaseMiddleware pattern from aiogram 3.x.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

import redis.asyncio as aioredis
from aiogram import BaseMiddleware, Dispatcher, Router
from aiogram.types import TelegramObject, Update, User
from aiogram.dispatcher.event.bases import CancelHandler

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. Structured Logging Middleware (outer)
# ---------------------------------------------------------------------------


class StructuredLoggingMiddleware(BaseMiddleware):
    """Logs every incoming update with structured fields and elapsed time.

    This should be registered first so it wraps all other middleware and
    captures the total handler processing duration.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, Update):
            return await handler(event, data)

        user: Optional[User] = event.message_from if hasattr(event, "message_from") else None
        user_id = user.id if user else None

        update_type = event.event_type
        start = time.perf_counter()

        logger.info(
            "update_received",
            extra={
                "update_id": event.update_id,
                "update_type": update_type,
                "user_id": user_id,
            },
        )

        try:
            result = await handler(event, data)
        except Exception:
            elapsed = time.perf_counter() - start
            logger.error(
                "update_failed",
                extra={
                    "update_type": update_type,
                    "user_id": user_id,
                    "elapsed_ms": round(elapsed * 1000, 2),
                },
                exc_info=True,
            )
            raise

        elapsed = time.perf_counter() - start
        logger.info(
            "update_handled",
            extra={
                "update_type": update_type,
                "user_id": user_id,
                "elapsed_ms": round(elapsed * 1000, 2),
            },
        )
        return result


# ---------------------------------------------------------------------------
# 2. Rate Limiting Middleware (outer, Redis-based)
# ---------------------------------------------------------------------------


@dataclass
class RateLimitConfig:
    """Configuration for the sliding-window rate limiter."""

    max_requests: int = 20
    window_seconds: int = 60
    redis_key_prefix: str = "ratelimit"


class RateLimitMiddleware(BaseMiddleware):
    """Sliding-window rate limiter backed by Redis.

    Rejects updates from users who exceed the configured request count
    within the time window. Uses Redis INCR + EXPIRE for atomic counting.
    """

    def __init__(self, redis: aioredis.Redis, config: RateLimitConfig | None = None) -> None:
        self._redis = redis
        self._config = config or RateLimitConfig()

    async def _get_user_id(self, event: TelegramObject) -> Optional[int]:
        """Extract user ID from various update types."""
        if isinstance(event, Update):
            if event.message and event.message.from_user:
                return event.message.from_user.id
            if event.callback_query and event.callback_query.from_user:
                return event.callback_query.from_user.id
        return None

    async def _is_rate_limited(self, user_id: int) -> bool:
        """Check if the user has exceeded the rate limit. Returns True if limited."""
        key = f"{self._config.redis_key_prefix}:{user_id}"
        current = await self._redis.incr(key)

        if current == 1:
            await self._redis.expire(key, self._config.window_seconds)

        return current > self._config.max_requests

    async def __call__(
        self,
        handler: Callable[[TelegramObject], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user_id = await self._get_user_id(event)

        if user_id is not None and await self._is_rate_limited(user_id):
            logger.warning(
                "rate_limit_exceeded",
                extra={"user_id": user_id, "max": self._config.max_requests},
            )
            # Silently drop the update; alternatively, send a warning message
            raise CancelHandler()

        return await handler(event, data)


# ---------------------------------------------------------------------------
# 3. Database Session Middleware (inner)
# ---------------------------------------------------------------------------


class FakeAsyncSession:
    """Stub async database session for demonstration purposes.

    In production, replace this with an actual SQLAlchemy AsyncSession
    obtained from an async session factory.
    """

    async def commit(self) -> None:
        logger.debug("db_session_committed")

    async def rollback(self) -> None:
        logger.debug("db_session_rollback")

    async def close(self) -> None:
        logger.debug("db_session_closed")


class DbSessionMiddleware(BaseMiddleware):
    """Provides a database session for each request via `data["db_session"]`.

    The session is created before the handler runs and is automatically
    committed on success or rolled back on exception.
    """

    def __init__(self, session_factory: Callable[[], Awaitable[FakeAsyncSession]]) -> None:
        self._session_factory = session_factory

    async def __call__(
        self,
        handler: Callable[[TelegramObject], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        session = await self._session_factory()
        data["db_session"] = session

        try:
            result = await handler(event, data)
            await session.commit()
            return result
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ---------------------------------------------------------------------------
# Middleware registration on dispatcher
# ---------------------------------------------------------------------------


async def create_session() -> FakeAsyncSession:
    """Factory function that creates a new DB session."""
    return FakeAsyncSession()


def setup_dispatcher(redis_client: aioredis.Redis) -> Dispatcher:
    """Build a dispatcher with the full middleware chain configured.

    Middleware registration order (outer → inner):
      1. StructuredLoggingMiddleware — logs every request
      2. RateLimitMiddleware         — rate-limits abusive users
      3. DbSessionMiddleware         — provides a DB session per request
    """
    dp = Dispatcher()

    # Register middleware from outermost to innermost
    dp.update.outer_middleware(StructuredLoggingMiddleware())
    dp.update.outer_middleware(RateLimitMiddleware(redis_client))
    dp.update.middleware(DbSessionMiddleware(create_session))

    return dp


# ---------------------------------------------------------------------------
# Example: a handler that uses the injected DB session
# ---------------------------------------------------------------------------

example_router = Router()


@example_router.message(commands=["ping"])
async def cmd_ping(message, db_session: FakeAsyncSession) -> None:
    """Example handler that relies on the DB session from middleware."""
    await message.answer("🏓 Pong! DB session is active.")


async def main() -> None:
    """Demonstrate middleware chain setup."""
    logging.basicConfig(level=logging.DEBUG, format="%(name)s | %(message)s")

    redis_client = aioredis.Redis(host="localhost", port=6379, decode_responses=True)
    try:
        dp = setup_dispatcher(redis_client)
        dp.include_router(example_router)
        # In production: await dp.start_polling(bot)
        logger.info("Dispatcher configured with 3 middleware layers")
    finally:
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())