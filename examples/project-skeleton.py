"""
Project Skeleton — Production-ready aiogram 3.x bot with Dishka DI.

This is the starting point for any new bot. It demonstrates:
  - Configuration via pydantic-settings
  - Dispatcher setup with Dishka dependency injection
  - Router inclusion pattern
  - Graceful shutdown with signal handling
  - Structured logging configuration

Run: python project-skeleton.py
"""

import asyncio
import logging
import signal
import sys
from pathlib import Path
from typing import AsyncGenerator

from aiogram import Bot, Dispatcher, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message
from dishka import Provider, Scope, make_async_container, provide
from dishka.integrations.aiogram import setup_dishka
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class BotConfig(BaseModel):
    """Telegram bot connection parameters."""

    token: str = Field(..., description="Bot API token from @BotFather")
    parse_mode: ParseMode = ParseMode.HTML
    skip_updates: bool = True


class AppSettings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent / ".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
    )

    bot: BotConfig = Field(default_factory=lambda: BotConfig(token=""))

    log_level: str = "INFO"
    debug: bool = False


# ---------------------------------------------------------------------------
# Dependencies (Dishka providers)
# ---------------------------------------------------------------------------


class AppProvider(Provider):
    """Top-level Dishka provider that wires up application dependencies."""

    scope = Scope.APP

    @provide
    def get_settings(self) -> AppSettings:
        return AppSettings()

    @provide
    def get_bot(self, settings: AppSettings) -> Bot:
        return Bot(
            token=settings.bot.token,
            default=DefaultBotProperties(
                parse_mode=settings.bot.parse_mode,
            ),
        )


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

start_router = Router()


@start_router.message(commands=["start"])
async def cmd_start(message: Message) -> None:
    """Reply to the /start command with a welcome message."""
    await message.answer(
        "👋 Welcome! I am a production bot skeleton.\n\n"
        "Use /help to see available commands."
    )


@start_router.message(commands=["help"])
async def cmd_help(message: Message) -> None:
    """Reply to /help with a list of available commands."""
    await message.answer(
        "<b>Available commands:</b>\n"
        "/start — Start the bot\n"
        "/help — Show this help message\n"
        "/status — Check bot health",
        parse_mode=ParseMode.HTML,
    )


@start_router.message(commands=["status"])
async def cmd_status(message: Message) -> None:
    """Return a simple health-check response."""
    await message.answer("✅ Bot is running and healthy.")


# ---------------------------------------------------------------------------
# Application bootstrap
# ---------------------------------------------------------------------------


def setup_logging(log_level: str) -> None:
    """Configure structured logging for the application."""
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    # Silence noisy libraries
    logging.getLogger("aiogram").setLevel(logging.WARNING)
    logging.getLogger("dishka").setLevel(logging.WARNING)


async def on_startup(bot: Bot) -> None:
    """Lifecycle hook called when the bot starts polling."""
    me = await bot.get_me()
    logging.getLogger(__name__).info("Bot @%s started successfully", me.username)


async def on_shutdown(bot: Bot) -> None:
    """Lifecycle hook called right before the bot shuts down."""
    logging.getLogger(__name__).info("Shutting down bot...")


def build_dispatcher() -> Dispatcher:
    """Build and wire the dispatcher with all routers."""
    dp = Dispatcher(storage=MemoryStorage())
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    # Include feature routers here
    dp.include_router(start_router)

    return dp


async def main() -> None:
    """Application entry point — sets up DI, dispatcher, and starts polling."""
    settings = AppSettings()
    setup_logging(settings.log_level)

    container = make_async_container(AppProvider())

    dp = build_dispatcher()
    setup_dishka(container=container, router=dp)

    bot: Bot = await container.get(Bot)

    stop_event = asyncio.Event()

    def _signal_handler() -> None:
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _signal_handler)

    logging.getLogger(__name__).info("Starting polling (skip_updates=%s)", settings.bot.skip_updates)

    try:
        await dp.start_polling(
            bot,
            skip_updates=settings.bot.skip_updates,
            close_bot_session=False,
        )
    finally:
        await dp.stop_polling()
        await bot.session.close()
        await container.close()
        logging.getLogger(__name__).info("Bot stopped cleanly.")


if __name__ == "__main__":
    asyncio.run(main())