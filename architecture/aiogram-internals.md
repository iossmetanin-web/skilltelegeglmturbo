# aiogram 3.x Internals: Dispatcher, Routers, Middleware & Core Systems

> A deep technical reference for every aiogram 3.x subsystem a production bot uses.

---

## 1. Dispatcher Lifecycle

The Dispatcher is the root of all event processing. It is itself a Router.

```mermaid
stateDiagram-v2
    [*] --> Created: Dispatcher()
    Created --> Starting: start_polling() / start_webhook()
    Starting --> Running: Observers bound
    Running --> Processing: Update received
    Processing --> Running: Handler complete
    Running --> ShuttingDown: shutdown signal
    ShuttingDown --> [*]: cleanup complete
```

### Startup / Shutdown Observers

```python
from aiogram import Dispatcher, Bot
from aiogram.enums import UpdateType

dp = Dispatcher()

@dp.startup()
async def on_startup(bot: Bot):
    """Runs once before polling/webhook begins. Set up connections here."""
    await bot.delete_webhook(drop_pending_updates=True)
    # Initialize DB pool, Redis, etc.

@dp.shutdown()
async def on_shutdown(bot: Bot):
    """Runs once after polling/webhook stops. Clean up resources."""
    # Close DB pool, Redis, etc.
    pass
```

### Key Lifecycle Rules

| Rule | Detail |
|------|--------|
| Dispatcher **is** a Router | Inherits all Router methods. `dp.message.register(...)` works. |
| Startup runs **once** | Before any updates are processed. Not per-update. |
| Shutdown runs **once** | After all pending updates finish processing. |
| Startup order | Parent routers' startup runs before children. |
| Shutdown order | Children shut down before parents. |

---

## 2. Router Tree

Routers form a tree. Updates propagate top-down through the tree until a handler accepts them.

```mermaid
flowchart TD
    DP[Dispatcher / Root Router] --> R1[commands_router]
    DP --> R2[callbacks_router]
    DP --> R3[admin_router]
    R1 --> R1a[start_handler]
    R1 --> R1b[help_handler]
    R1 --> R1c[settings_router]
    R2 --> R2a[pagination_handler]
    R2 --> R2b[item_action_handler]
    R3 --> R3a[admin_commands]
    R3 --> R3b[broadcast_handler]
    R1c --> R1c1[language_handler]
    R1c --> R1c2[notifications_handler]
```

### Router Registration

```python
from aiogram import Router, Dispatcher

dp = Dispatcher()

# Top-level feature routers
from src.handlers import commands, callbacks, admin
dp.include_router(commands.router)
dp.include_router(callbacks.router)
dp.include_router(admin.router)

# Nested sub-router (inside commands/router.py)
settings_router = Router()
commands.router.include_router(settings_router)
```

### Propagation Model: Depth-First Search

When an update arrives, aiogram walks the tree:

1. **Root dispatcher** tries its own handlers first.
2. If no handler matches, it tries each **child router** in registration order.
3. Within each child, the same rule applies recursively.
4. Processing stops at the **first handler that returns a non-`None` result** (or completes without raising `SkipHandler`).

```python
from aiogram.exceptions import SkipHandler

@router.message(F.text == "skip me")
async def skip_handler(message: Message):
    raise SkipHandler  # Try next handler in chain

@router.message(F.text)
async def catch_all(message: Message):
    await message.answer("Caught after skip!")
```

### When to Create a New Router

| Signal | Create Router |
|--------|--------------|
| Distinct feature area | ✅ `/start`, `/help`, settings, etc. |
| Different middleware requirements | ✅ Admin panel needs auth middleware |
| Shared filter prefix | ✅ All callbacks with `item:` prefix |
| Single handler | ❌ Overkill. Use decorator on the same router. |

---

## 3. Middleware Chain

aiogram 3.x has **two middleware types** that execute at different points.

### Outer vs Inner Middleware

```mermaid
sequenceDiagram
    participant U as Update
    participant OM as Outer Middleware
    participant F as Filter
    participant IM as Inner Middleware
    participant H as Handler

    U->>OM: Before outer
    OM->>F: Filter evaluation
    F->>IM: Before inner
    IM->>H: Handler execution
    H-->>IM: Response
    IM-->>F: After inner
    F-->>OM: After outer
    OM-->>U: Complete
```

| Aspect | Outer Middleware | Inner Middleware |
|--------|-----------------|-----------------|
| **Runs before** | Filter evaluation | After filter passes |
| **Runs on** | Every update for that event type | Only matching updates |
| **Use for** | Logging, rate limiting, DB session, auth | Response modification, cleanup |
| **Registration** | `router.message.middleware(outer=True)` (default) | `router.message.middleware()` |

### The BaseMiddleware Protocol

```python
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from typing import Any, Callable, Dict, Awaitable

class LoggingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user_id = data.get("event_from_user", {}).id if data.get("event_from_user") else "unknown"
        logger.info(f"Processing event from user={user_id}")
        try:
            result = await handler(event, data)
            logger.info(f"Handler completed for user={user_id}")
            return result
        except Exception as e:
            logger.error(f"Handler failed for user={user_id}: {e}")
            raise
```

### Data Passing Between Middleware

The `data` dict is the shared state bag. Downstream middleware and handlers read from it.

```python
class DbSessionMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        async with async_session_factory() as session:
            data["session"] = session
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise

# Handler accesses it:
@router.message(CommandStart())
async def start(message: Message, session: AsyncSession):
    user = await session.execute(select(User).where(User.id == message.from_user.id))
```

**Warning**: The `data` dict is per-request. Do not store state here between updates.

---

## 4. Magic Filters (`F`)

`F` is aiogram's declarative filter DSL built on magic fields.

### Core Operators

```python
from aiogram import F

# Equality
F.text == "/start"
F.chat.type == ChatType.PRIVATE

# Contains / membership
F.text.contains("hello")
F.from_user.id.in_({123, 456, 789})

# Regex
F.text.regexp(r"^\d{4}$")

# Comparison
F.message.thread_id  # truthy check (exists)
F.date > some_timestamp

# Logical combinators
F.text & (F.photo | F.document)   # AND / OR
~F.text                            # NOT
```

### Building Custom Magic Filters

```python
from aiogram.filters import MagicFilter
from magic_filter import MagicFilter as MF

# Register a custom operator on F
def is_admin(self) -> MagicFilter:
    return self.func(lambda user: user.id in ADMIN_IDS)

F.from_user.is_admin = is_admin  # type: ignore[attr-defined]

# Now usable:
@router.message(F.from_user.is_admin & F.text.startswith("/admin"))
async def admin_panel(message: Message):
    ...
```

### When Magic Filters Are Not Enough

Use a class-based filter for complex logic:

```python
from aiogram.filters import Filter

class SubscriptionActive(Filter):
    async def __call__(self, message: Message, session: AsyncSession) -> bool:
        user = await get_user(session, message.from_user.id)
        return user and user.subscription_active_until > datetime.utcnow()

@router.message(SubscriptionActive(), Command("premium"))
async def premium_feature(message: Message):
    ...
```

---

## 5. FSM Engine

The Finite State Machine tracks per-user (or per-chat) state across updates.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> AwaitingName: /create
    AwaitingName --> AwaitingAge: name provided
    AwaitingAge --> AwaitingPhoto: age provided
    AwaitingPhoto --> Idle: photo provided
    AwaitingName --> Idle: /cancel
    AwaitingAge --> Idle: /cancel
    AwaitingPhoto --> Idle: /cancel
```

### Default Memory Storage vs Redis

```python
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.redis import RedisStorage

# Development: in-process dict (lost on restart)
storage = MemoryStorage()

# Production: Redis-backed (survives restarts, shared across instances)
storage = RedisStorage(redis=redis_instance)

dp = Dispatcher(storage=storage)
```

### State Group Scoping

```python
from aiogram.fsm.state import State, StatesGroup

class CreateProfile(StatesGroup):
    name = State()
    age = State()
    bio = State()

class OrderFlow(StatesGroup):
    selecting_item = State()
    entering_address = State()
    confirming = State()

# States are namespaced: CreateProfile.name, OrderFlow.selecting_item
# No collision between groups.
```

---

## 6. CallbackData Factories

Solves the 64-byte callback data limit with type-safe serialization.

```python
from aiogram.filters.callback_data import CallbackData, CallbackDataException

class PageCB(CallbackData, prefix="pg"):
    page: int

class ActionCB(CallbackData, prefix="act"):
    action: str  # Literal["edit", "delete", "view"]
    target_id: int

# Packing (sending)
keyboard = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="Page 1", callback_data=PageCB(page=1).pack())],
    [InlineKeyboardButton(text="Page 2", callback_data=PageCB(page=2).pack())],
])

# Unpacking (receiving)
@router.callback_query(PageCB.filter())
async def handle_page(callback: CallbackQuery, callback_data: PageCB):
    page = callback_data.page
    await callback.message.edit_text(f"Showing page {page}")

# With additional filter
@router.callback_query(ActionCB.filter(F.action == "delete"))
async def handle_delete(callback: CallbackQuery, callback_data: ActionCB):
    await delete_item(callback_data.target_id)
```

### CallbackData Config

```python
class MyCB(CallbackData, prefix="x"):
    id: int
    name: str

    class Config:
        # Custom separator (default is ":")
        separator = "|"
        # Enforce max field length to stay under 64 bytes
        max_field_length = 32
```

---

## 7. Error Handling: The Error Observer

```python
@dp.errors()
async def global_error_handler(event: Exception, bot: Bot):
    """Catch-all for unhandled exceptions in any handler."""
    if isinstance(event, CallbackDataException):
        # Bad callback data — silently ignore
        logger.warning(f"Invalid callback data: {event}")
        return
    logger.critical(f"Unhandled exception: {event}", exc_info=True)
    # Optionally notify admin
    await bot.send_message(ADMIN_ID, f"🚨 Error: {event}")
```

### Per-Router Error Handling

```python
@payment_router.errors()
async def payment_error(event: Exception, update: Update, bot: Bot):
    """Handle errors only in payment-related handlers."""
    if isinstance(event, PaymentRequired):
        await bot.send_message(
            update.event.message.chat.id,
            "Payment processing failed. Please try again."
        )
```

---

## 8. Feature Decision Matrix

| Feature | Use When | Don't Use When |
|---------|----------|----------------|
| Router tree | Multiple feature areas | Single-command bots (< 5 handlers) |
| Outer middleware | Cross-cutting concerns (logging, DB, auth) | Handler-specific logic |
| Inner middleware | Post-filter processing (response formatting) | Pre-filter concerns |
| Magic Filters | Declarative conditions on event fields | Multi-step async validation |
| Class-based Filters | Async validation, DB lookups | Simple field checks |
| FSM | Multi-step user flows | Single-command responses |
| CallbackData | Inline keyboard navigation | Simple callbacks (< 20 chars) |
| Error observer | Graceful degradation | Expected business exceptions (handle inline) |