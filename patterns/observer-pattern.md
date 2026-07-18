# Observer Pattern — telegram-ai-master

In-process event bus for decoupled notifications. Services emit events; listeners react without coupling.

## The Problem

```python
# ❌ Service directly calls admin, analytics, notifications
class ChatService:
    async def send_message(self, user_id, text, uow):
        await uow.messages.create(...)
        await self._notify_admin(user_id)       # coupling
        await self._track_analytics("sent")      # coupling
```

## The Solution

```python
# ✅ Service emits, listeners handle independently
class ChatService:
    def __init__(self, bus: EventBus) -> None: self._bus = bus
    async def send_message(self, user_id, text, uow):
        await uow.messages.create(...)
        await self._bus.emit(MessageSentEvent(user_id=user_id, text_preview=text[:20]))
```

## 1. Event Definitions

```python
# src/domain/events.py
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum

class EventType(str, Enum):
    USER_REGISTERED = "user.registered"
    MESSAGE_SENT = "message.sent"
    LLM_CALL_COMPLETED = "llm.call_completed"
    SUBSCRIPTION_EXPIRED = "subscription.expired"

@dataclass(frozen=True, slots=True)
class BaseEvent:
    event_type: EventType
    timestamp: datetime

@dataclass(frozen=True, slots=True)
class UserRegisteredEvent(BaseEvent):
    event_type: EventType = EventType.USER_REGISTERED
    user_id: int
    telegram_id: int
    username: str | None = None

@dataclass(frozen=True, slots=True)
class MessageSentEvent(BaseEvent):
    event_type: EventType = EventType.MESSAGE_SENT
    user_id: int
    chat_id: int
    text_preview: str

@dataclass(frozen=True, slots=True)
class LLMCallCompletedEvent(BaseEvent):
    event_type: EventType = EventType.LLM_CALL_COMPLETED
    user_id: int
    model: str
    prompt_tokens: int
    completion_tokens: int
    duration_ms: float
```

## 2. Event Bus

```python
# src/domain/event_bus.py
import asyncio, logging
from collections import defaultdict
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)
Handler = Callable[[BaseEvent], Awaitable[None]]

class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[EventType, list[Handler]] = defaultdict(list)
        self._global: list[Handler] = []

    def on(self, event_type: EventType) -> Callable:
        """Decorator to register a handler for a specific event type."""
        def decorator(fn: Handler) -> Handler:
            self._handlers[event_type].append(fn)
            return fn
        return decorator

    def on_any(self, fn: Handler) -> Handler:
        """Register a handler that receives ALL events (e.g., audit logger)."""
        self._global.append(fn)
        return fn

    async def emit(self, event: BaseEvent) -> None:
        handlers = self._handlers.get(event.event_type, []) + self._global
        if not handlers: return
        await asyncio.gather(*(self._safe(h, event) for h in handlers))

    async def _safe(self, handler: Handler, event: BaseEvent) -> None:
        try: await handler(event)
        except Exception:
            logger.exception("Handler failed", extra={"event": event.event_type.value})
```

## 3. Registering Handlers

```python
# src/features/analytics/analytics_handlers.py
def register_analytics_handlers(bus: EventBus) -> None:
    @bus.on(EventType.MESSAGE_SENT)
    async def track_message(event: MessageSentEvent) -> None:
        logger.info("analytics:message_sent", extra={"user_id": event.user_id})

    @bus.on(EventType.LLM_CALL_COMPLETED)
    async def track_llm(event: LLMCallCompletedEvent) -> None:
        logger.info("analytics:llm", extra={
            "user_id": event.user_id, "model": event.model,
            "tokens": event.prompt_tokens + event.completion_tokens})
```

## Event Flow

| Event | Emitter | Possible Listeners |
|-------|---------|-------------------|
| `USER_REGISTERED` | `UserService.register` | Analytics, welcome message |
| `MESSAGE_SENT` | `ChatService.send` | Analytics, admin monitor, quota |
| `LLM_CALL_COMPLETED` | `ChatService.generate` | Token tracker, cost accumulator |
| `SUBSCRIPTION_EXPIRED` | Cron job | Notification sender, downgrade |

| Property | Value |
|----------|-------|
| Handler isolation | One failure doesn't block others |
| Execution | `asyncio.gather` — concurrent |
| Delivery | At-most-once (in-process, no persistence) |
| Testing | Emit event, assert on fake listeners |