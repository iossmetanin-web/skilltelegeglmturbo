"""
FSM Onboarding — A complete three-step onboarding flow using aiogram FSM.

States:
  1. AWAITING_NAME — collect the user's display name
  2. AWAITING_LANGUAGE — choose a preferred language via inline keyboard
  3. AWAITING_PREFERENCES — select topic preferences via inline keyboard

Uses Redis-backed FSM storage for persistence across bot restarts.
Includes per-step validation, error recovery, and clean state clearing.
"""

import asyncio
import logging
from enum import Enum
from typing import Optional

import redis.asyncio as aioredis
from aiogram import Bot, Dispatcher, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.fsm.strategy import FSMStrategy
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

logging.basicConfig(level=logging.INFO, format="%(name)s | %(message)s")
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class Language(str, Enum):
    ENGLISH = "en"
    SPANISH = "es"
    GERMAN = "de"
    FRENCH = "fr"


LANGUAGE_LABELS: dict[Language, str] = {
    Language.ENGLISH: "🇬🇧 English",
    Language.SPANISH: "🇪🇸 Spanish",
    Language.GERMAN: "🇩🇪 German",
    Language.FRENCH: "🇫🇷 French",
}


class Preference(str, Enum):
    TECHNOLOGY = "tech"
    SCIENCE = "science"
    ART = "art"
    SPORTS = "sports"
    MUSIC = "music"


PREFERENCE_LABELS: dict[Preference, str] = {
    Preference.TECHNOLOGY: "💻 Technology",
    Preference.SCIENCE: "🔬 Science",
    Preference.ART: "🎨 Art",
    Preference.SPORTS: "⚽ Sports",
    Preference.MUSIC: "🎵 Music",
}

# ---------------------------------------------------------------------------
# FSM States
# ---------------------------------------------------------------------------


class OnboardingStates:
    """Onboarding flow states — defined as plain class attributes to avoid
    Issues with StatesGroup when this file is imported without a full app."""

    AWAITING_NAME = "onboarding_name"
    AWAITING_LANGUAGE = "onboarding_language"
    AWAITING_PREFERENCES = "onboarding_preferences"


# ---------------------------------------------------------------------------
# Keyboard builders
# ---------------------------------------------------------------------------


def build_language_keyboard() -> InlineKeyboardMarkup:
    """Two-column inline keyboard for language selection."""
    buttons = [
        InlineKeyboardButton(text=label, callback_data=f"lang:{lang.value}")
        for lang, label in LANGUAGE_LABELS.items()
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons[:2], buttons[2:]])


def build_preferences_keyboard(
    selected: set[Preference],
) -> InlineKeyboardMarkup:
    """Build a keyboard showing current preference selections."""
    rows: list[list[InlineKeyboardButton]] = []
    for pref, label in PREFERENCE_LABELS.items():
        marker = "✅ " if pref in selected else ""
        rows.append(
            [InlineKeyboardButton(text=f"{marker}{label}", callback_data=f"pref:{pref.value}")]
        )
    rows.append([InlineKeyboardButton(text="✅ Done — Finish Setup", callback_data="pref:done")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def validate_name(raw: str) -> tuple[bool, str]:
    """Return (is_valid, error_message). Name must be 2-40 alphanumeric characters."""
    stripped = raw.strip()
    if not stripped:
        return False, "Name cannot be empty."
    if len(stripped) < 2:
        return False, "Name is too short (min 2 characters)."
    if len(stripped) > 40:
        return False, "Name is too long (max 40 characters)."
    if not stripped.replace(" ", "").replace("-", "").isalpha():
        return False, "Name must contain only letters, spaces, and hyphens."
    return True, ""


# ---------------------------------------------------------------------------
# Router & Handlers
# ---------------------------------------------------------------------------

onboarding_router = Router()


@onboarding_router.message(F.text == "/start")
async def cmd_start(message: Message, state: FSMContext) -> None:
    """Begin the onboarding flow by asking for the user's name."""
    data = await state.get_data()
    if data.get("onboarding_completed"):
        await message.answer(f"Welcome back, {data['name']}! You're already set up. 🎉")
        return

    await state.set_state(OnboardingStates.AWAITING_NAME)
    await message.answer(
        "👋 Welcome! Let's set up your profile.\n\n"
        "Step <b>1/3</b> — What should I call you?\n\n"
        "Send me your display name (letters and spaces only, 2-40 chars):",
        parse_mode="HTML",
    )


@onboarding_router.message(OnboardingStates.AWAITING_NAME)
async def process_name(message: Message, state: FSMContext) -> None:
    """Validate the name and advance to language selection."""
    is_valid, error = validate_name(message.text or "")
    if not is_valid:
        await message.answer(f"⚠️ {error}\nPlease try again:")
        return

    await state.update_data(name=message.text.strip())
    await state.set_state(OnboardingStates.AWAITING_LANGUAGE)
    await message.answer(
        "✅ Great, <b>{name}</b>!\n\n"
        "Step <b>2/3</b> — Choose your preferred language:".format(
            name=message.text.strip()
        ),
        parse_mode="HTML",
        reply_markup=build_language_keyboard(),
    )


@onboarding_router.callback_query(OnboardingStates.AWAITING_LANGUAGE, F.data.startswith("lang:"))
async def process_language(callback: CallbackQuery, state: FSMContext) -> None:
    """Handle language selection and advance to preferences."""
    lang_code = callback.data.split(":")[1]

    try:
        language = Language(lang_code)
    except ValueError:
        await callback.answer("⚠️ Invalid language choice.", show_alert=True)
        return

    label = LANGUAGE_LABELS[language]
    await state.update_data(language=language.value)
    await state.set_state(OnboardingStates.AWAITING_PREFERENCES)

    await callback.message.edit_text(
        f"✅ Language set to {label}\n\n"
        "Step <b>3/3</b> — Select the topics you're interested in "
        "(tap to toggle, then press Done):",
        parse_mode="HTML",
        reply_markup=build_preferences_keyboard(selected=set()),
    )
    await callback.answer()


@onboarding_router.callback_query(OnboardingStates.AWAITING_PREFERENCES, F.data.startswith("pref:"))
async def process_preferences(callback: CallbackQuery, state: FSMContext) -> None:
    """Toggle a preference or finalize onboarding."""
    pref_value = callback.data.split(":")[1]
    data = await state.get_data()
    selected: set[str] = set(data.get("preferences", []))

    if pref_value == "done":
        if not selected:
            await callback.answer("Please select at least one topic!", show_alert=True)
            return
        # Finalize onboarding
        data["onboarding_completed"] = True
        data["preferences"] = list(selected)
        await state.set_data(data)
        await state.clear()

        pref_names = [PREFERENCE_LABELS[Preference(p)].split(" ", 1)[1] for p in selected]
        await callback.message.edit_text(
            f"🎉 <b>Onboarding complete!</b>\n\n"
            f"👤 Name: {data['name']}\n"
            f"🌐 Language: {LANGUAGE_LABELS[Language(data['language'])]}\n"
            f"📌 Topics: {', '.join(pref_names)}\n\n"
            f"You're all set! Use /start anytime to see your profile.",
            parse_mode="HTML",
        )
        await callback.answer("Setup complete! 🎉")
        return

    # Toggle a single preference
    try:
        preference = Preference(pref_value)
    except ValueError:
        await callback.answer("Invalid preference.", show_alert=True)
        return

    if pref_value in selected:
        selected.discard(pref_value)
    else:
        selected.add(pref_value)

    await state.update_data(preferences=list(selected))
    selected_prefs = {Preference(p) for p in selected}
    await callback.message.edit_reply_markup(
        reply_markup=build_preferences_keyboard(selected=selected_prefs),
    )
    await callback.answer()


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------


async def main() -> None:
    """Create a Redis-backed FSM storage and start the bot."""
    redis_client = aioredis.Redis(host="localhost", port=6379, decode_responses=True)

    storage = RedisStorage(
        redis=redis_client,
        state_ttl=3600,
        data_ttl=86400,
    )

    dp = Dispatcher(storage=storage, fsm_strategy=FSMStrategy.CHAT)
    dp.include_router(onboarding_router)

    # Example: print FSM storage info (replace with start_polling in production)
    logger.info("Onboarding bot configured with Redis FSM storage")
    logger.info("States: name → language → preferences → complete")

    # In production, uncomment:
    # bot = Bot(token="YOUR_TOKEN")
    # await dp.start_polling(bot)
    await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())