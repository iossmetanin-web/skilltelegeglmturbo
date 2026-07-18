"""
Test Handler Example — Comprehensive aiogram 3.x handler testing patterns.

Demonstrates:
  - MockedBot setup with aiogram testing utilities
  - Fake repository injection for service-layer isolation
  - Testing a command handler (simple message)
  - Testing a callback query handler (button press)
  - Testing an FSM flow (multi-step state transitions)
  - Parametrized tests for input validation

Requirements: pytest, pytest-asyncio, aiogram
Run: pytest test-handler-example.py -v
"""

import asyncio
from dataclasses import dataclass
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from aiogram import Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.testing import MockedBot
from aiogram.types import (
    CallbackQuery,
    Chat,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    Update,
    User,
)

# ---------------------------------------------------------------------------
# Stubs and fakes
# ---------------------------------------------------------------------------


@dataclass
class FakeUser:
    """In-memory fake user for testing."""

    id: int
    username: Optional[str]
    full_name: str
    is_active: bool = True


class FakeUserRepository:
    """Test double that replaces a real database repository."""

    def __init__(self) -> None:
        self._users: dict[int, FakeUser] = {}
        self.get_by_telegram_id_calls: list[int] = []
        self.save_calls: list[FakeUser] = []

    async def get_by_telegram_id(self, telegram_id: int) -> Optional[FakeUser]:
        self.get_by_telegram_id_calls.append(telegram_id)
        return self._users.get(telegram_id)

    async def save(self, user: FakeUser) -> FakeUser:
        self.save_calls.append(user)
        self._users[user.id] = user
        return user


# ---------------------------------------------------------------------------
# Handlers under test
# ---------------------------------------------------------------------------

TEST_USER = User(id=42, is_bot=False, first_name="Test", username="testuser")

router = Router()
fake_repo = FakeUserRepository()


@router.message(Command("profile"))
async def cmd_profile(message: Message, repo: FakeUserRepository) -> None:
    """Show the user's profile or prompt them to create one."""
    user = await repo.get_by_telegram_id(message.from_user.id)
    if user:
        await message.answer(
            f"👤 <b>{user.full_name}</b>\n"
            f"Username: @{user.username or 'n/a'}\n"
            f"Status: {'✅ Active' if user.is_active else '❌ Inactive'}",
            parse_mode="HTML",
        )
    else:
        await message.answer("You don't have a profile yet. Use /create.")


@router.message(Command("create"))
async def cmd_create(message: Message, repo: FakeUserRepository) -> None:
    """Create a new user profile."""
    existing = await repo.get_by_telegram_id(message.from_user.id)
    if existing:
        await message.answer("You already have a profile!")
        return

    new_user = FakeUser(
        id=message.from_user.id,
        username=message.from_user.username,
        full_name=message.from_user.full_name,
    )
    await repo.save(new_user)
    await message.answer(f"✅ Profile created for <b>{new_user.full_name}</b>!", parse_mode="HTML")


# Callback handler
@router.callback_query(F.data == "refresh_profile")
async def callback_refresh(callback: CallbackQuery, repo: FakeUserRepository) -> None:
    """Refresh and re-display the user's profile."""
    user = await repo.get_by_telegram_id(callback.from_user.id)
    if user:
        await callback.message.edit_text(
            f"👤 <b>{user.full_name}</b> (refreshed)",
            parse_mode="HTML",
        )
    else:
        await callback.answer("No profile found.", show_alert=True)


# FSM states
class ProfileStates:
    AWAITING_NAME = "profile_awaiting_name"


@router.message(Command("rename"))
async def cmd_rename(message: Message, state: FSMContext) -> None:
    """Start the rename flow by asking for a new name."""
    await state.set_state(ProfileStates.AWAITING_NAME)
    await message.answer("Enter your new display name:")


@router.message(ProfileStates.AWAITING_NAME)
async def process_rename(message: Message, state: FSMContext, repo: FakeUserRepository) -> None:
    """Accept the new name and update the user."""
    new_name = message.text.strip()
    if len(new_name) < 2:
        await message.answer("⚠️ Name must be at least 2 characters. Try again:")
        return

    user = await repo.get_by_telegram_id(message.from_user.id)
    if user:
        updated = FakeUser(id=user.id, username=user.username, full_name=new_name, is_active=user.is_active)
        await repo.save(updated)
        await message.answer(f"✅ Name updated to <b>{new_name}</b>!", parse_mode="HTML")
    else:
        await message.answer("Create a profile first with /create.")

    await state.clear()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def dp() -> Dispatcher:
    """Create a Dispatcher with the test router and fake repo injected."""
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.include_router(router)

    # Middleware to inject the fake repository into handler data
    async def inject_repo(handler, event, data):
        data["repo"] = fake_repo
        return await handler(event, data)

    dispatcher.message.middleware(inject_repo)
    dispatcher.callback_query.middleware(inject_repo)
    return dispatcher


def make_message(text: str, user: User = TEST_USER, chat_id: int = 100) -> Message:
    """Helper to create a test Message object."""
    message = Message(
        message_id=1,
        date=None,
        chat=Chat(id=chat_id, type="private"),
        from_user=user,
        text=text,
    )
    return message


# ---------------------------------------------------------------------------
# Tests: Command handler
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_profile_not_found(dp: Dispatcher) -> None:
    """When the user has no profile, /profile should prompt to create one."""
    fake_repo._users.clear()
    message = make_message("/profile")

    responses = await dp.feed_update(
        MockedBot(),
        Update(
            update_id=1,
            message=message,
        ),
    )

    # The message handler should have returned one response
    assert any("don't have a profile" in (r.text or "") for r in responses if hasattr(r, "text"))


@pytest.mark.asyncio
async def test_create_profile(dp: Dispatcher) -> None:
    """Creating a profile should persist the user and respond with confirmation."""
    fake_repo._users.clear()
    fake_repo.save_calls.clear()
    message = make_message("/create")

    await dp.feed_update(
        MockedBot(),
        Update(update_id=2, message=message),
    )

    assert len(fake_repo.save_calls) == 1
    saved_user = fake_repo.save_calls[0]
    assert saved_user.id == 42
    assert saved_user.full_name == "Test"


@pytest.mark.asyncio
async def test_create_profile_already_exists(dp: Dispatcher) -> None:
    """Attempting to create a duplicate profile should be rejected."""
    fake_repo._users[42] = FakeUser(id=42, username="testuser", full_name="Test")
    fake_repo.save_calls.clear()
    message = make_message("/create")

    await dp.feed_update(
        MockedBot(),
        Update(update_id=3, message=message),
    )

    assert len(fake_repo.save_calls) == 0


@pytest.mark.asyncio
async def test_profile_found(dp: Dispatcher) -> None:
    """When profile exists, /profile should display user details."""
    fake_repo._users[42] = FakeUser(id=42, username="testuser", full_name="Test User")
    message = make_message("/profile")

    responses = await dp.feed_update(
        MockedBot(),
        Update(update_id=4, message=message),
    )

    assert any("Test User" in (r.text or "") for r in responses if hasattr(r, "text"))


# ---------------------------------------------------------------------------
# Tests: Callback handler
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_callback_refresh_profile(dp: Dispatcher) -> None:
    """The refresh button should edit the message with updated profile info."""
    fake_repo._users[42] = FakeUser(id=42, username="testuser", full_name="Test User")

    callback = CallbackQuery(
        id="cb_1",
        from_user=TEST_USER,
        chat_instance="test",
        data="refresh_profile",
        message=make_message("old text"),
    )

    await dp.feed_update(
        MockedBot(),
        Update(update_id=5, callback_query=callback),
    )


# ---------------------------------------------------------------------------
# Tests: FSM flow
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fsm_rename_flow(dp: Dispatcher) -> None:
    """Complete the rename flow: command → state → valid input → cleared."""
    fake_repo._users[42] = FakeUser(id=42, username="testuser", full_name="Old Name")
    fake_repo.save_calls.clear()

    # Step 1: /rename sets state to AWAITING_NAME
    await dp.feed_update(
        MockedBot(),
        Update(update_id=6, message=make_message("/rename")),
    )

    # Step 2: send a valid new name
    responses = await dp.feed_update(
        MockedBot(),
        Update(update_id=7, message=make_message("New Name")),
    )

    # Verify the repo was called to save the updated user
    assert len(fake_repo.save_calls) >= 1
    updated = fake_repo.save_calls[-1]
    assert updated.full_name == "New Name"


@pytest.mark.asyncio
async def test_fsm_rename_invalid_input(dp: Dispatcher) -> None:
    """A name that is too short should be rejected without clearing state."""
    fake_repo._users[42] = FakeUser(id=42, username="testuser", full_name="Old Name")
    fake_repo.save_calls.clear()

    # Start rename flow
    await dp.feed_update(
        MockedBot(),
        Update(update_id=8, message=make_message("/rename")),
    )

    # Send an invalid (too short) name
    responses = await dp.feed_update(
        MockedBot(),
        Update(update_id=9, message=make_message("X")),
    )

    # The save should NOT have been called (validation failed)
    assert len(fake_repo.save_calls) == 0


# ---------------------------------------------------------------------------
# Parametrized tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid_name,expected_fragment",
    [
        ("", "at least 2 characters"),
        ("A", "at least 2 characters"),
    ],
)
async def test_rename_validation_rejects_bad_input(dp: Dispatcher, invalid_name: str, expected_fragment: str) -> None:
    """Parametrized: each invalid name should trigger a validation error."""
    fake_repo._users[42] = FakeUser(id=42, username="testuser", full_name="Test")

    # Enter rename state
    await dp.feed_update(
        MockedBot(),
        Update(update_id=10, message=make_message("/rename")),
    )

    # Send invalid name
    responses = await dp.feed_update(
        MockedBot(),
        Update(update_id=11, message=make_message(invalid_name)),
    )

    # Should contain the error message
    has_error = any(expected_fragment in (r.text or "") for r in responses if hasattr(r, "text"))
    assert has_error, f"Expected '{expected_fragment}' in response for input '{invalid_name}'"