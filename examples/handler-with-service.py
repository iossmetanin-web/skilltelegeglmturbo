"""
Handler with Service — Thin handler + rich service pattern.

Demonstrates the separation of concerns where:
  - Handler: only extracts data from the Telegram update and delegates
  - Service: contains all business logic (validation, persistence, notifications)
  - DTO: typed data transfer object passed between handler and service
  - DI: Dishka wires the service into the handler automatically

This example implements a complete user registration flow with both a command
handler (/register) and a callback handler (confirm registration button).
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from aiogram import Bot, Router, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from pydantic import BaseModel, EmailStr, Field, field_validator

# ---------------------------------------------------------------------------
# Pydantic DTO — data transfer object between handler and service
# ---------------------------------------------------------------------------


class RegistrationDTO(BaseModel):
    """Validated registration payload from the user."""

    telegram_id: int
    username: Optional[str] = None
    full_name: str = Field(..., min_length=2, max_length=128)
    email: EmailStr

    @field_validator("full_name")
    @classmethod
    def name_must_contain_space(cls, v: str) -> str:
        """Enforce at least a first and last name."""
        if " " not in v.strip():
            raise ValueError("Please provide both first and last name.")
        return v.strip()


# ---------------------------------------------------------------------------
# Domain model
# ---------------------------------------------------------------------------


class UserStatus(str, Enum):
    PENDING = "pending"
    ACTIVE = "active"


@dataclass(frozen=True)
class User:
    """Domain user entity returned by the service layer."""

    id: int
    telegram_id: int
    username: Optional[str]
    full_name: str
    email: str
    status: UserStatus


# ---------------------------------------------------------------------------
# Service — all business logic lives here
# ---------------------------------------------------------------------------


class RegistrationService:
    """Handles user registration business logic.

    In production this would be injected via Dishka and depend on a
    UserRepository for persistence. Here we use an in-memory store.
    """

    def __init__(self) -> None:
        self._users: dict[int, User] = {}

    async def check_existing(self, telegram_id: int) -> bool:
        """Return True if the user has already registered."""
        return telegram_id in self._users

    async def register(self, dto: RegistrationDTO) -> User:
        """Validate, persist, and return the newly created user."""
        if await self.check_existing(dto.telegram_id):
            raise ValueError("You are already registered.")

        user = User(
            id=len(self._users) + 1,
            telegram_id=dto.telegram_id,
            username=dto.username,
            full_name=dto.full_name,
            email=dto.email,
            status=UserStatus.PENDING,
        )
        self._users[dto.telegram_id] = user
        return user

    async def confirm(self, telegram_id: int) -> User:
        """Activate a pending registration."""
        if telegram_id not in self._users:
            raise ValueError("No pending registration found.")
        user = self._users[telegram_id]
        active_user = User(
            id=user.id,
            telegram_id=user.telegram_id,
            username=user.username,
            full_name=user.full_name,
            email=user.email,
            status=UserStatus.ACTIVE,
        )
        self._users[telegram_id] = active_user
        return active_user


# ---------------------------------------------------------------------------
# FSM states for the registration flow
# ---------------------------------------------------------------------------


class RegistrationStates(StatesGroup):
    AWAITING_FULL_NAME = State()
    AWAITING_EMAIL = State()


# ---------------------------------------------------------------------------
# Router — thin handlers that delegate to the service
# ---------------------------------------------------------------------------

registration_router = Router()


@registration_router.message(commands=["register"])
async def cmd_register(message: Message, state: FSMContext, service: RegistrationService) -> None:
    """Start the registration flow or inform if already registered."""
    if await service.check_existing(message.from_user.id):
        await message.answer("You are already registered! ✅")
        return

    await state.set_state(RegistrationStates.AWAITING_FULL_NAME)
    await message.answer(
        "📝 Let's register you.\n\nPlease enter your <b>full name</b> "
        "(first and last, e.g. <i>John Doe</i>):",
        parse_mode="HTML",
    )


@registration_router.message(RegistrationStates.AWAITING_FULL_NAME)
async def process_full_name(message: Message, state: FSMContext) -> None:
    """Capture the full name and move to email collection."""
    name = message.text.strip()
    if len(name) < 2 or " " not in name:
        await message.answer("⚠️ Please provide both first and last name. Try again:")
        return

    await state.update_data(full_name=name)
    await state.set_state(RegistrationStates.AWAITING_EMAIL)
    await message.answer("📧 Now enter your <b>email address</b>:", parse_mode="HTML")


@registration_router.message(RegistrationStates.AWAITING_EMAIL)
async def process_email(
    message: Message,
    state: FSMContext,
    service: RegistrationService,
    bot: Bot,
) -> None:
    """Validate email, attempt registration, and send confirmation button."""
    email = message.text.strip()

    try:
        data = await state.get_data()
        dto = RegistrationDTO(
            telegram_id=message.from_user.id,
            username=message.from_user.username,
            full_name=data["full_name"],
            email=email,
        )
    except (ValueError, KeyError) as exc:
        await message.answer(f"⚠️ Invalid input: {exc}\nPlease enter a valid email:")
        return

    try:
        user = await service.register(dto)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        await state.clear()
        return

    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Confirm Registration", callback_data=f"reg_confirm:{user.id}")]
        ]
    )
    await bot.send_message(
        message.chat.id,
        f"Review your registration:\n\n"
        f"👤 <b>Name:</b> {user.full_name}\n"
        f"📧 <b>Email:</b> {user.email}\n\n"
        f"Tap the button below to confirm.",
        reply_markup=markup,
        parse_mode="HTML",
    )
    await state.clear()


@registration_router.callback_query(F.data.startswith("reg_confirm:"))
async def callback_confirm_registration(
    callback: CallbackQuery,
    service: RegistrationService,
) -> None:
    """Handle the inline confirmation button press."""
    user_id = callback.from_user.id

    try:
        user = await service.confirm(user_id)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await callback.message.edit_text(
        f"🎉 Registration confirmed!\n\n"
        f"👤 <b>{user.full_name}</b>\n"
        f"📧 {user.email}\n"
        f"Status: ✅ <b>Active</b>",
        parse_mode="HTML",
    )
    await callback.answer("Registered successfully!")