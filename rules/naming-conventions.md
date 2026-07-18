# Naming Conventions — telegram-ai-master

Single source of truth for all naming decisions. When in doubt, check this table first.

---

## Core Naming Reference

| Category | Style | Example | Notes |
|----------|-------|---------|-------|
| **Files — modules** | `snake_case.py` | `user_service.py`, `payment_router.py` | No hyphens, no camelCase |
| **Files — packages** | `snake_case/` | `features/payment/` | Contains `__init__.py` |
| **Files — test** | `test_{module}.py` | `test_user_service.py` | Mirrors source filename |
| **Files — migration** | `{version}_{description}.py` | `0003_add_subscription_table.py` | Alembic auto-generated |

---

## Python Identifiers

| Category | Style | Example | Notes |
|----------|-------|---------|-------|
| **Classes** | `PascalCase` | `SubscriptionService`, `UserRepository` | All classes, no exceptions |
| **Abstract classes** | `PascalCase` (prefix `Abstract`) | `AbstractUserRepository` | Or `BaseUserRepository` |
| **Data classes / DTOs** | `PascalCase` (suffix `DTO` or `VM`) | `UserProfileVM`, `TokenResponseDTO` | `VM` = view model, `DTO` = data transfer |
| **Functions** | `snake_case` | `get_user_by_id`, `calculate_quota` | Verb-first, descriptive |
| **Handler functions** | `on_{trigger}` | `on_start`, `on_payment_success`, `on_page_select` | Always `on_` prefix |
| **Async functions** | `snake_case` (no `async_` prefix) | `fetch_balance`, `generate_response` | Type hint reveals async nature |
| **Variables** | `snake_case` | `user_id`, `retry_count`, `is_active` | Descriptive, no single letters except loop index |
| **Constants** | `UPPER_SNAKE_CASE` | `MAX_CONTEXT_MESSAGES`, `DEFAULT_TEMPERATURE` | Module-level only |
| **Private attributes** | `_leading_underscore` | `_session`, `_cache`, `_retry_count` | Convention, not enforced |
| **Dunder methods** | `__dunder__` | `__init__`, `__aenter__`, `__repr__` | Standard protocol methods only |

---

## aiogram-Specific Identifiers

| Category | Style | Example | Notes |
|----------|-------|---------|-------|
| **Router instances** | `{feature}_router` | `payment_router`, `chat_router` | Module-level, exported from `__init__` |
| **FSM state groups** | `{Feature}States` | `OnboardingStates`, `PaymentStates` | Subclass of `StatesGroup` |
| **FSM state members** | `UPPER_SNAKE_CASE` | `AWAITING_NAME`, `CHOOSING_PLAN` | Constants within the group |
| **CallbackData classes** | `{Action}Callback` | `PageSelectCallback`, `ConfirmDeleteCallback` | Subclass of `CallbackData` with `prefix` |
| **CallbackData fields** | `snake_case` | `user_id`, `page_number`, `action_type` | Mapped to callback payload |
| **Filter classes** | `{Name}Filter` | `AdminFilter`, `ActiveSubscriptionFilter` | Subclass of `Filter` or `MagicFilter` combo |
| **Middleware classes** | `{Name}Middleware` | `DbSessionMiddleware`, `RateLimitMiddleware` | Subclass of `BaseMiddleware` |

---

## Database Identifiers

| Category | Style | Example | Notes |
|----------|-------|---------|-------|
| **Tables** | `snake_case` (plural) | `users`, `subscriptions`, `chat_messages` | Always plural noun |
| **Columns** | `snake_case` | `telegram_id`, `created_at`, `is_active` | No prefixes like `tbl_` or `col_` |
| **Primary key** | `id` | `id: Mapped[int] = mapped_column(primary_key=True)` | Always `id`, never `user_id` on users table |
| **Foreign keys** | `{table_singular}_id` | `user_id`, `plan_id`, `chat_id` | References target table |
| **Indexes** | `ix_{table}_{column}` | `ix_users_telegram_id` | SQLAlchemy auto-naming or explicit |
| **Unique constraints** | `uq_{table}_{column}` | `uq_users_telegram_id` | For composite: `uq_subscriptions_user_plan` |
| **Boolean columns** | `is_` or `has_` prefix | `is_banned`, `is_active`, `has_subscription` | Never bare `banned`, `active` |

---

## Environment Variables

| Category | Style | Example | Notes |
|----------|-------|---------|-------|
| **All env vars** | `UPPER_SNAKE_CASE` | `BOT_TOKEN`, `DATABASE_URL` | No lowercase, no dots |
| **Grouped by prefix** | `{GROUP}_*` | `REDIS_URL`, `REDIS_MAX_CONNECTIONS` | `BOT_*`, `DB_*`, `REDIS_*`, `LLM_*` |
| **Lists** | Comma-separated, parse in code | `ADMIN_IDS=12345,67890` | Parse: `settings.admin_telegram_ids: list[int]` |
| **Booleans** | `true`/`false` (lowercase) | `DEBUG=false`, `ENABLE_METRICS=true` | Pydantic parses case-insensitively |
| **Feature flags** | `FEATURE_{NAME}` | `FEATURE_RATE_LIMIT=true` | Default to `false` if absent |

---

## Configuration Fields (Pydantic Settings)

| Category | Style | Example | Notes |
|----------|-------|---------|-------|
| **Settings fields** | `snake_case` | `bot_token`, `database_url`, `max_retries` | Same as env var, lowercased |
| **Nested config groups** | `snake_case` (nested model) | `class RedisConfig: url: str; max_connections: int` | Composed into `Settings` |
| **Literal fields** | `snake_case` | `log_level: str = "INFO"` | Document valid values in docstring |

---

## Test Identifiers

| Category | Style | Example | Notes |
|----------|-------|---------|-------|
| **Test file** | `test_{module}.py` | `test_user_service.py`, `test_payment_router.py` | Same directory or `tests/` mirror |
| **Test class** | `Test{Feature}` | `TestUserService`, `TestSubscriptionService` | Groups related tests |
| **Test method** | `test_{behavior}` | `test_create_user_success`, `test_create_user_duplicate_raises` | Behavior-driven naming |
| **Fixtures** | `snake_case` | `fake_user`, `db_session`, `mock_llm` | Descriptive, no abbreviations |

---

## Quick Decision Table

When you're unsure, answer these questions:

| You're naming... | Use this pattern | Example |
|------------------|-----------------|---------|
| A file that handles messages | `{feature}_router.py` | `onboarding_router.py` |
| A function a handler calls | `{verb}_{noun}` | `get_subscription`, `create_user` |
| A handler function | `on_{what_happened}` | `on_start`, `on_callback_pay` |
| A class that talks to DB | `SQLAlchemy{Entity}Repository` | `SQLAlchemyUserRepository` |
| A class with business logic | `{Feature}Service` | `PaymentService` |
| Something the user sees | `{Purpose}VM` | `SubscriptionInfoVM` |
| Something transferred between layers | `{Purpose}DTO` | `WebhookPayloadDTO` |
| A thing that never changes at runtime | `UPPER_SNAKE_CASE` constant | `MAX_RETRY_ATTEMPTS` |
| A thing the bot stores in DB | `snake_case` (plural table) | `chat_messages` |
| A thing aiogram uses for routing | `{Name}Filter` or `{Name}Callback` | `AdminFilter`, `PageCallback` |
| A test for a specific behavior | `test_{what}_{expected}` | `test_duplicate_user_returns_existing` |