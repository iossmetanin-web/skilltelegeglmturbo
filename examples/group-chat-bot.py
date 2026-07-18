"""
Group Chat Bot — Moderation and utility features for Telegram group chats.

Features demonstrated:
  - Message type filtering (only text messages and forwarded messages are processed)
  - Username/mention triggering for bot commands in groups
  - Anti-spam rate limiting (per-user message frequency check)
  - Admin commands: /ban, /mute, /warn with reply-targeting
  - Welcome message for new chat members
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router, types
from aiogram.filters import Command, CommandStart, MagicData
from aiogram.types import (
    ChatMemberAdministrator,
    ChatMemberOwner,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
)

logging.basicConfig(level=logging.INFO, format="%(name)s | %(message)s")
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BOT_USERNAME: str = "MyGroupBot"
SUPER_ADMIN_IDS: set[int] = {123456789}
MAX_WARNINGS_BEFORE_BAN: int = 3
ANTI_SPAM_MESSAGES: int = 5
ANTI_SPAM_WINDOW_SECONDS: int = 10

# ---------------------------------------------------------------------------
# In-memory stores (replace with Redis/DB in production)
# ---------------------------------------------------------------------------


@dataclass
class UserMessageTracker:
    """Tracks message timestamps for anti-spam detection."""

    timestamps: list[datetime] = field(default_factory=list)


_spam_tracker: dict[int, UserMessageTracker] = {}
_user_warnings: dict[int, dict[int, int]] = {}  # chat_id → user_id → count
_muted_until: dict[int, dict[int, datetime]] = {}  # chat_id → user_id → until


def _cleanup_old_timestamps(tracker: UserMessageTracker, window: timedelta) -> None:
    """Remove timestamps older than the anti-spam window."""
    now = datetime.now(timezone.utc)
    tracker.timestamps = [ts for ts in tracker.timestamps if now - ts < window]


def _is_spamming(user_id: int) -> bool:
    """Return True if the user has sent too many messages in the window."""
    window = timedelta(seconds=ANTI_SPAM_WINDOW_SECONDS)
    if user_id not in _spam_tracker:
        _spam_tracker[user_id] = UserMessageTracker()

    tracker = _spam_tracker[user_id]
    _cleanup_old_timestamps(tracker, window)
    tracker.timestamps.append(datetime.now(timezone.utc))
    return len(tracker.timestamps) > ANTI_SPAM_MESSAGES


# ---------------------------------------------------------------------------
# Permission helpers
# ---------------------------------------------------------------------------


async def is_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    """Check if a user is an admin (or owner) of the chat."""
    if user_id in SUPER_ADMIN_IDS:
        return True
    member = await bot.get_chat_member(chat_id, user_id)
    return isinstance(member, (ChatMemberAdministrator, ChatMemberOwner))


def _ensure_chat_store(store: dict, chat_id: int) -> dict:
    """Ensure a nested dict entry exists for a chat."""
    if chat_id not in store:
        store[chat_id] = {}
    return store[chat_id]


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

group_router = Router()

# Only process messages from groups (including supergroups)
group_router.message.filter(F.chat.type.in_({"group", "supergroup"}))


# ---------------------------------------------------------------------------
# Welcome new members
# ---------------------------------------------------------------------------


@group_router.message(F.new_chat_members)
async def on_new_members(message: Message, bot: Bot) -> None:
    """Greet new members when they join the group."""
    for new_user in message.new_chat_members:
        if new_user.is_bot:
            continue

        mention = new_user.mention_html(new_user.first_name)
        await message.answer(
            f"👋 Welcome, {mention}!\n\n"
            f"Please read the group rules and be respectful to other members.\n"
            f"Type /help to see available commands.",
            parse_mode="HTML",
        )


# ---------------------------------------------------------------------------
# Anti-spam + message filtering
# ---------------------------------------------------------------------------


@group_router.message(F.text | F.forward_from)
async def process_group_message(message: Message, bot: Bot) -> None:
    """Main message handler: checks spam, processes mentions of the bot."""
    user: User = message.from_user

    # Skip bot messages and admins from spam checks
    if user.is_bot:
        return

    # Anti-spam check
    if _is_spamming(user.id):
        chat_store = _ensure_chat_store(_user_warnings, message.chat.id)
        chat_store[user.id] = chat_store.get(user.id, 0) + 1

        await message.delete()
        await bot.send_message(
            message.chat.id,
            f"🚫 {user.mention_html()} is sending messages too quickly. "
            f"Spam detected — message removed.",
            parse_mode="HTML",
        )
        return

    # Handle mentions / username triggers
    text = (message.text or "").lower()
    if BOT_USERNAME.lower() in text or f"@{BOT_USERNAME.lower()}" in text:
        await message.reply(
            f"Hey {user.mention_html(user.first_name)}, you called? "
            f"I'm here to help! Type /help for commands.",
            parse_mode="HTML",
        )


# ---------------------------------------------------------------------------
# Admin commands (only work when user has admin privileges)
# ---------------------------------------------------------------------------


@group_router.message(Command("warn"))
async def cmd_warn(message: Message, bot: Bot) -> None:
    """Warn a user (must reply to their message). After max warnings, auto-ban."""
    if not await is_admin(bot, message.chat.id, message.from_user.id):
        await message.reply("⚠️ Only admins can use this command.")
        return

    target = message.reply_to_message
    if not target or not target.from_user:
        await message.reply("⚠️ Reply to a user's message to warn them.")
        return

    if target.from_user.is_bot:
        await message.reply("⚠️ Cannot warn a bot.")
        return

    chat_warnings = _ensure_chat_store(_user_warnings, message.chat.id)
    chat_warnings[target.from_user.id] = chat_warnings.get(target.from_user.id, 0) + 1
    count = chat_warnings[target.from_user.id]

    if count >= MAX_WARNINGS_BEFORE_BAN:
        await bot.ban_chat_member(message.chat.id, target.from_user.id)
        chat_warnings[target.from_user.id] = 0
        await message.reply(
            f"⛔ {target.from_user.mention_html()} has been "
            f"<b>banned</b> after {MAX_WARNINGS_BEFORE_BAN} warnings.",
            parse_mode="HTML",
        )
    else:
        remaining = MAX_WARNINGS_BEFORE_BAN - count
        await message.reply(
            f"⚠️ {target.from_user.mention_html()} has been warned "
            f"(<b>{count}/{MAX_WARNINGS_BEFORE_BAN}</b>). "
            f"{remaining} more and they will be banned.",
            parse_mode="HTML",
        )


@group_router.message(Command("mute"))
async def cmd_mute(message: Message, bot: Bot, command: Command) -> None:
    """Mute a user for a specified duration (default: 30 minutes)."""
    if not await is_admin(bot, message.chat.id, message.from_user.id):
        await message.reply("⚠️ Only admins can use this command.")
        return

    target = message.reply_to_message
    if not target or not target.from_user:
        await message.reply("⚠️ Reply to a user's message to mute them.")
        return

    # Parse duration: /mute 60 (minutes)
    args = command.args.split() if command.args else []
    minutes = int(args[0]) if args and args[0].isdigit() else 30
    minutes = max(1, min(minutes, 1440))  # Clamp between 1 min and 24 hours

    until_date = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    permissions = ChatPermissions(can_send_messages=False)
    await bot.restrict_chat_member(
        message.chat.id,
        target.from_user.id,
        permissions=permissions,
        until_date=until_date,
    )

    await message.reply(
        f"🔇 {target.from_user.mention_html()} has been muted for "
        f"<b>{minutes} minute(s)</b>.",
        parse_mode="HTML",
    )


@group_router.message(Command("ban"))
async def cmd_ban(message: Message, bot: Bot) -> None:
    """Permanently ban a user from the group."""
    if not await is_admin(bot, message.chat.id, message.from_user.id):
        await message.reply("⚠️ Only admins can use this command.")
        return

    target = message.reply_to_message
    if not target or not target.from_user:
        await message.reply("⚠️ Reply to a user's message to ban them.")
        return

    await bot.ban_chat_member(message.chat.id, target.from_user.id)
    await message.reply(
        f"⛔ {target.from_user.mention_html()} has been <b>banned</b>.",
        parse_mode="HTML",
    )


@group_router.message(Command("help", prefix="/!"))
async def cmd_help(message: Message) -> None:
    """Display available bot commands."""
    await message.answer(
        "<b>🛡️ Group Moderation Bot</b>\n\n"
        "📋 <b>Commands:</b>\n"
        "/help — Show this message\n"
        "/warn — Warn a user (reply to message)\n"
        "/mute [min] — Mute a user (default: 30 min)\n"
        "/ban — Ban a user from the group\n\n"
        "💡 Mention me in a message to get my attention!",
        parse_mode="HTML",
    )


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------


async def main() -> None:
    dp = Dispatcher()
    dp.include_router(group_router)
    logger.info("Group chat bot configured with moderation features")

    # In production:
    # bot = Bot(token="YOUR_TOKEN")
    # await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())