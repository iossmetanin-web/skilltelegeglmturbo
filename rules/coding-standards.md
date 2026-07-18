# Python Coding Standards — telegram-ai-master

Enforced via `ruff` (formatter + linter) and `mypy --strict`. CI rejects non-compliant code.

## 1. Import Ordering

Three groups separated by blank lines. No wildcards, no relative parent imports.

```python
# 1. Standard library
from __future__ import annotations
import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Callable

# 2. Third-party
from aiogram import Bot, Router, types
from aiogram.filters import CommandStart, StateFilter
from dishka import FromDishka, Provider, Scope
from sqlalchemy.ext.asyncio import AsyncSession

# 3. First-party (absolute only)
from src.core.config import Settings
from src.domain.models import User
from src.domain.repositories import UserRepository
```

| Rule | Detail |
|------|--------|
| Sort within groups | Alphabetical, case-insensitive |
| `from __future__` | Always first import |
| Relative imports | Banned — use absolute `src.` paths |
| `__all__` | Define on every non-`__init__` module |
| Circular-safety | Use `TYPE_CHECKING` guard for type-only imports |

```python
from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from src.domain.models import Chat
```

## 2. Type Hint Rules

All public functions, methods, and callbacks **must** have full type annotations.

```python
# ✅ Correct
async def get_user(telegram_id: int, session: AsyncSession) -> User | None: ...

# ❌ Wrong
async def get_user(telegram_id, session): ...
```

| Construct | Style | Example |
|-----------|-------|---------|
| Union | `X \| Y` (3.10+) | `str \| None` |
| Collections | Built-in generics | `list[User]`, `dict[str, int]` |
| Callbacks | `Callable[[int], Awaitable[None]]` | Parametrized |
| Dataclasses | `@dataclass(slots=True, frozen=True)` | Immutability |

Handler type hints — use the narrowest aiogram type:

```python
# ✅ Narrow types
@router.message(CommandStart(), StateFilter(None))
async def on_start(message: types.Message, state: FSMContext) -> None: ...

@router.callback_query(F.data == "refresh")
async def on_refresh(callback: types.CallbackQuery) -> None: ...
```

## 3. Async Function Conventions

Every I/O operation **must** be `async`. Synchronous wrappers are banned in the bot process.

| Rule | Enforcer |
|------|----------|
| No `requests`/sync `httpx` | ruff rule |
| No `time.sleep()` — use `asyncio.sleep()` | ruff rule |
| `asyncio.gather()` for independent concurrent calls | code review |

```python
# ✅ Concurrent independent calls
user, subscription = await asyncio.gather(
    uow.users.get_by_id(user_id),
    uow.subscriptions.get_active(user_id),
)
```

## 4. Docstring Format

Google-style. Every public class, function, and module gets one.

```python
async def generate_response(
    prompt: str,
    user_id: int,
    llm_provider: LLMProvider,
    history: list[MessageRecord],
) -> str:
    """Generate an LLM response with history context.

    Args:
        prompt: The user's latest message text.
        user_id: Telegram user ID for quota tracking.
        llm_provider: Configured LLM provider instance.
        history: Ordered list of prior messages (oldest first).

    Returns:
        The assistant's generated text response.

    Raises:
        LLMRateLimitError: If the provider's rate limit is exceeded.
    """
```

| Type | Required Sections |
|------|-------------------|
| Module | One-line summary |
| Class | Summary, Attributes |
| Function | Summary, Args, Returns, Raises (if applicable) |
| Handler | Summary, Args, Side effects |

## 5. Naming Conventions for Layers

| Layer | Pattern | Example |
|-------|---------|---------|
| Router file | `{feature}_router.py` | `payment_router.py` |
| Handler function | `on_{trigger}` | `on_start`, `on_payment_success` |
| Service class | `{Feature}Service` | `SubscriptionService` |
| Repository interface | `{Entity}Repository` | `UserRepository` (abstract) |
| Repository impl | `SQLAlchemy{Entity}Repository` | `SQLAlchemyUserRepository` |
| DTO / View model | `{Purpose}DTO` / `{Purpose}VM` | `UserProfileVM` |
| FSM state group | `{Feature}States` | `OnboardingStates` |
| Callback data class | `{Action}Callback` | `RefreshCallback` |

## 6. File Organization Rules

```
src/features/payment/
    __init__.py          # Export router
    payment_router.py    # aiogram Router with all handlers
    payment_service.py   # Business logic
    payment_dto.py       # DTOs and view models
    payment_callback.py  # CallbackData classes
    payment_states.py    # FSM state group
```

| Rule | Detail |
|------|--------|
| Max file length | 300 lines |
| Max function length | 40 lines, complexity max 10 (`radon`) |
| Handler body | Max 15 lines — delegate to services |
| Import direction | Handler → Service → Repository (one way) |

```python
@router.callback_query(PageSelectCallback.filter())
async def on_page_select(
    callback: types.CallbackQuery,
    callback_data: PageSelectCallback,
    page_service: FromDishka[PageService],
) -> None:
    """Handle page navigation callback."""
    await callback.answer()
    view = await page_service.get_page(callback_data.page_number, callback.from_user.id)
    await callback.message.edit_text(text=view.text, reply_markup=view.markup)
```

## 7. Formatting

| Setting | Value |
|---------|-------|
| Max line length | 99 characters |
| Indent | 4 spaces |
| Trailing comma | Multi-line collections only |
| Quote style | Double quotes |
| No bare `except:` | Always specify exception type |

Constants in `src/core/constants.py` (`UPPER_SNAKE_CASE`). Secrets **never** in source — env vars only.