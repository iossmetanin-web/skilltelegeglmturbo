# ═══════════════════════════════════════════════════════════════════════════════
# BotConfig — Centralized Configuration via pydantic-settings
# ═══════════════════════════════════════════════════════════════════════════════
#
# All settings are loaded from environment variables with sensible defaults.
# Required fields (no default) will raise ValidationError at startup if missing.
# Usage:  config = BotConfig()   # reads os.environ automatically
#
# Load a .env file before instantiation if needed:
#   from dotenv import load_dotenv; load_dotenv()
# ═══════════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMProvider(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    OPENROUTER = "openrouter"


class BotConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BOT_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ── Telegram ────────────────────────────────────────────────────────────
    # REQUIRED — must be set via BOT_TOKEN env var
    token: str

    # ── Database ────────────────────────────────────────────────────────────
    database_url: str = "sqlite+aiosqlite:///bot.db"
    # Maximum concurrent database connections in the async pool
    db_pool_size: int = 10
    db_max_overflow: int = 5

    # ── Redis ───────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    # Key TTL for FSM state in seconds (24 hours default)
    redis_fsm_ttl: int = 86400

    # ── LLM ─────────────────────────────────────────────────────────────────
    llm_provider: LLMProvider = LLMProvider.OPENAI
    # REQUIRED for the active provider — validated at model level
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    openrouter_api_key: str | None = None
    # Default model identifiers
    openai_model: str = "gpt-4o-mini"
    anthropic_model: str = "claude-sonnet-4-20250514"
    openrouter_model: str = "anthropic/claude-sonnet-4-20250514"
    # Per-request token budget (input + output)
    llm_max_tokens: int = 4096
    # Request timeout in seconds
    llm_timeout: float = 30.0
    # System prompt override (empty string uses built-in defaults)
    llm_system_prompt_override: str = ""

    # ── Access Control ──────────────────────────────────────────────────────
    admin_ids: list[int] = []
    # Restrict bot to admin users only
    admin_only_mode: bool = False

    # ── Observability ───────────────────────────────────────────────────────
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Sentry DSN — empty string disables Sentry
    sentry_dsn: str = ""

    # ── Application ─────────────────────────────────────────────────────────
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    # Number of concurrent bot polling workers
    bot_workers: int = 1

    # ── Validation ──────────────────────────────────────────────────────────
    @model_validator(mode="after")
    def _validate_llm_credentials(self) -> BotConfig:
        """Ensure the active LLM provider has its API key configured."""
        key_map: dict[LLMProvider, str | None] = {
            LLMProvider.OPENAI: self.openai_api_key,
            LLMProvider.ANTHROPIC: self.anthropic_api_key,
            LLMProvider.OPENROUTER: self.openrouter_api_key,
        }
        api_key = key_map[self.llm_provider]
        if not api_key:
            raise ValueError(
                f"API key for provider '{self.llm_provider.value}' is required "
                f"(set BOT_{self.llm_provider.value.upper()}_API_KEY)"
            )
        return self

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _parse_admin_ids(cls, v: str | list[int]) -> list[int]:
        """Accept comma-separated string or list from env."""
        if isinstance(v, str):
            return [int(x.strip()) for x in v.split(",") if x.strip()]
        return v