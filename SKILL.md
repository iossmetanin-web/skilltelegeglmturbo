---
name: telegram-ai-master
description: Enterprise-grade Agent Skill for building production Telegram bots with aiogram 3.x and LLM integration. Enforces Clean Architecture, DDD, async best practices, and comprehensive engineering standards for AI coding agents.
---

# Telegram AI Master — Agent Skill

> Professional Telegram bot development with aiogram 3.x, LLM integration, and enterprise Python architecture.
> This skill is for: production Telegram bots, group chat bots, AI-powered assistants, multi-user SaaS bots, and any bot requiring reliable architecture.
> Every rule below is contextual. Read the project state first, then apply only what fits.

---

## 0. PROJECT STATE INFERENCE

Before writing any code, assess the current state of the project.

### 0.A Determine the State

Read these signals in order:

1. **Project state** — greenfield (no code yet), existing bot (read all files first), extension (adding features to a working bot), or fix (bug in production code).
2. **Architecture level** — flat handlers, src/ layout, layered, or full Clean Architecture / DDD.
3. **Dependencies installed** — read `pyproject.toml` or `requirements.txt` to know what is available. Never assume a package exists.
4. **Existing patterns** — identify the DI approach, router structure, middleware chain, database access pattern, and configuration method already in use.
5. **Testing state** — check if tests exist, what framework they use, and what coverage looks like.

### 0.B Output a one-line Project Read

Before generating code, state:

**"Project: [greenfield/existing/extension/fix] | Architecture: [flat/layered/clean/ddd] | Stack: [frameworks detected] | Action: [what you are about to do]"**

### 0.C If the State is Ambiguous

Ask exactly one clarifying question. If you can confidently infer from context, do not ask — proceed.

---

## 1. MANDATORY STACK CONVENTIONS

### 1.A Framework

- **Telegram:** aiogram 3.x exclusively. Never use aiogram 2.x, python-telegram-bot, or telebot unless explicitly asked.
- **Python:** 3.11+. Use type hints everywhere. Use `from __future__ import annotations` for forward references.
- **Async:** All I/O must be async. Never use synchronous libraries for network, database, or file operations in handlers or services.

### 1.B Dependency Verification

Before importing any third-party package, verify it exists in `pyproject.toml` or `requirements.txt`. If missing, output the install command before the code.

```
Package `dishka` not found in pyproject.toml. Install:
  uv add dishka
```

### 1.C Package Manager

- Prefer `uv` as the package manager.
- Use `pyproject.toml` as the single source of dependency truth.
- Group optional dependencies with `[project.optional-dependencies]`:
  ```toml
  [project.optional-dependencies]
  dev = ["pytest", "pytest-asyncio", "ruff", "mypy"]
  redis = ["redis[hiredis]"]
  postgres = ["asyncpg", "alembic"]
  ```

---

## 2. PROJECT STRUCTURE

### 2.A Default Structure for New Projects

```
bot/
├── pyproject.toml
├── alembic.ini
├── alembic/
│   └── versions/
├── docker/
│   ├── Dockerfile
│   └── docker-compose.yml
├── tests/
│   ├── conftest.py
│   ├── unit/
│   └── integration/
├── src/
│   └── bot/
│       ├── __init__.py
│       ├── main.py              # Entry point, dispatcher setup
│       ├── config.py            # Pydantic BaseSettings
│       ├── dependencies.py      # DI container wiring (Dishka)
│       ├── routers/
│       │   ├── __init__.py
│       │   ├── start.py
│       │   ├── admin.py
│       │   └── ...              # One file per feature domain
│       ├── services/
│       │   ├── __init__.py
│       │   ├── chat.py
│       │   ├── user.py
│       │   └── llm.py
│       ├── models/
│       │   ├── __init__.py
│       │   ├── dto.py           # Pydantic schemas for boundaries
│       │   └── domain.py        # Domain models, value objects
│       ├── infrastructure/
│       │   ├── __init__.py
│       │   ├── database.py      # Engine, session factory
│       │   ├── repositories/
│       │   │   ├── __init__.py
│       │   │   ├── base.py      # Abstract repository
│       │   │   └── user.py
│       │   └── redis/
│       │       ├── __init__.py
│       │       └── client.py
│       ├── middlewares/
│       │   ├── __init__.py
│       │   ├── db.py            # Database session middleware
│       │   ├── logging.py
│       │   └── rate_limit.py
│       ├── filters/
│       │   ├── __init__.py
│       │   └── ...              # Custom MagicFilter extensions
│       ├── fsm/
│       │   ├── __init__.py
│       │   ├── states.py        # FSM state groups
│       │   └── handlers.py      # FSM flow handlers
│       ├── llm/
│       │   ├── __init__.py
│       │   ├── provider.py      # LLM provider abstraction
│       │   ├── openai.py        # OpenAI implementation
│       │   ├── anthropic.py     # Anthropic implementation
│       │   ├── memory.py        # Conversation memory
│       │   ├── tools.py         # Tool calling definitions
│       │   └── prompts.py       # System prompt templates
│       └── exceptions/
│           ├── __init__.py
│           └── ...              # Domain-specific exceptions
└── .github/
    └── workflows/
        ├── ci.yml
        └── deploy.yml
```

### 2.B Structure Rules

- **One router file per feature domain.** Do not put unrelated handlers in the same file.
- **Services contain business logic.** Handlers call services, never implement logic directly.
- **Infrastructure is isolated.** Database, Redis, and external API access live under `infrastructure/`.
- **LLM integration is encapsulated.** All provider logic lives under `llm/`, never in handlers or services.
- **Models are split.** Pydantic DTOs in `models/dto.py`, domain models in `models/domain.py`. Never expose ORM models outside infrastructure.
- **Configuration is centralized.** One `config.py` with Pydantic `BaseSettings`. No scattered env reads.

### 2.C When Modifying Existing Projects

Read all existing files first. Identify the current structure and follow it consistently. Introduce new patterns only when extending, not when fixing bugs. Never restructure without being asked.

---

## 3. ARCHITECTURE RULES

### 3.A Layered Architecture

All code must follow dependency direction:

```
Routers (presentation) → Services (application) → Domain Models → Infrastructure
```

- **Routers** depend on services. They parse Telegram updates and call service methods.
- **Services** contain use cases. They orchestrate domain logic and infrastructure calls.
- **Domain models** define business entities. They have zero framework imports.
- **Infrastructure** implements database access, Redis, and external APIs. It depends on domain interfaces.

### 3.B Dependency Rule

- **Inward only.** Outer layers depend on inner layers. Inner layers never import from outer layers.
- **Domain has zero dependencies.** The `models/domain.py` file imports only Python stdlib and Pydantic.
- **Interfaces in domain.** Repository interfaces are defined in domain, implemented in infrastructure.
- **No circular imports.** If two modules need each other, the design is wrong. Extract a shared abstraction.

### 3.C Single Responsibility Per Module

- A router file handles one feature (start, admin, chat, etc.).
- A service file handles one domain (user management, LLM interaction, etc.).
- A repository file handles one aggregate root.

---

## 4. AIOGRAM 3.X RULES

### 4.A Dispatcher and Bot Initialization

```python
from dishka import make_async_container
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.redis import RedisStorage

from bot.config import BotConfig
from bot.dependencies import Providers

async def main() -> None:
    config = BotConfig()  # loads from env vars
    bot = Bot(token=config.bot_token.get_secret_value())

    container = make_async_container(Providers(), config=config)
    dp = Dispatcher()
    dp.include_router(setup_routers(container))

    await dp.start_polling(bot)
```

### 4.B Router Registration

- Use `Router` objects. Never attach handlers directly to the dispatcher.
- Sub-routers are included via `router.include_router(child_router)`.
- Each router file exports a function `def build_router() -> Router`.

```python
# src/bot/routers/start.py
from aiogram import Router

router = Router()

@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    ...
```

### 4.C Middleware

- **Outer middleware** (on the dispatcher): logging, error handling, rate limiting. These wrap the entire update processing.
- **Inner middleware** (on routers or individual handlers): database session, user context. These run per-handler.
- Use aiogram's `BaseMiddleware` class. Return `None` to continue, or a response to short-circuit.

```python
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

class DbSessionMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with async_session_maker() as session:
            data["session"] = session
            return await handler(event, data)
```

### 4.D Filters

- Use aiogram's Magic Filters (`F`) for all update matching.
- Never use raw `if message.text == "/start"` when `F.message.text == "/start"` is available.
- Create custom filters for complex conditions. Put them in `filters/`.

```python
from aiogram.filters import CommandObject, CommandStart
from aiogram import F

@router.message(CommandStart(deep_link=True))
async def cmd_start_deep(message: Message, command: CommandObject) -> None:
    ...
```

### 4.E FSM (Finite State Machine)

- Use FSM for any multi-step conversation flow (onboarding, settings, forms).
- Define state groups in `fsm/states.py`. Use `StatesGroup` with descriptive state names.
- Store FSM in Redis for multi-instance deployments. Never use `MemoryStorage` in production.
- Clear state explicitly after the flow completes. Never leave users in a dangling state.

```python
from aiogram.fsm.state import State, StatesGroup

class OnboardingStates(StatesGroup):
    awaiting_name = State()
    awaiting_language = State()
    awaiting_preferences = State()
```

### 4.F Handler Rules

- Handlers are thin. They parse the update, call a service, and send a response.
- Never put business logic in handlers.
- Never import infrastructure (database, Redis) directly in handlers.
- Use `callback_data` factories for inline button callbacks. Never parse callback data strings manually.

```python
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

builder = InlineKeyboardBuilder()
builder.button(text="Option A", callback_data=ActionCB(action="select", value="a"))
builder.button(text="Option B", callback_data=ActionCB(action="select", value="b"))
builder.adjust(1)
```

---

## 5. LLM INTEGRATION RULES

### 5.A Provider Abstraction

Define a protocol/interface for LLM providers. Implement per-provider adapters.

```python
from typing import Protocol, AsyncIterator

class LLMProvider(Protocol):
    async def chat(
        self,
        messages: list[dict[str, str]],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ) -> str: ...

    async def stream(
        self,
        messages: list[dict[str, str]],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
    ) -> AsyncIterator[str]: ...
```

### 5.B Provider Configuration

- Select provider via environment variable: `LLM_PROVIDER=openai|anthropic|openrouter`.
- Each provider reads its own API key from environment: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`.
- Support streaming for long responses. Send "typing" action while streaming.

### 5.C Conversation Memory

- Store conversation history in PostgreSQL per user per session.
- Implement a sliding window: keep the last N messages (configurable, default 20).
- System prompt is prepended to every request, never stored in history.
- Provide commands to manage sessions: `/new` (reset), `/history` (show count), `/forget` (delete).

### 5.D Tool Calling

- Define tools as typed Python functions with docstrings (docstring becomes the tool description).
- Validate tool arguments with Pydantic models before execution.
- Implement a ReAct loop: LLM calls tool → execute tool → return result → LLM continues.
- Never execute tools that modify state without user confirmation for destructive actions.

### 5.E Prompt Management

- System prompts are stored in configuration files, never hardcoded in service code.
- Use Pydantic models for structured prompt templates with variable substitution.
- Every prompt must include: role definition, constraints, output format, and examples (few-shot when needed).

---

## 6. DATABASE RULES

### 6.A Engine and Sessions

- Use SQLAlchemy 2.0 with `asyncpg` driver for PostgreSQL.
- One engine per application. One session factory per engine.
- Sessions are created per-request via middleware. Never use a global session.
- Always use `async with session.begin()` for transactions. Never commit manually.

```python
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

engine = create_async_engine(
    config.database_url.unicode_string(),
    pool_size=20,
    max_overflow=10,
    pool_pre_ping=True,
)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)
```

### 6.B Repository Pattern

- Define abstract repository interfaces in the domain layer.
- Implement concrete repositories in the infrastructure layer.
- Repositories return domain models or Pydantic DTOs, never raw ORM objects.
- Use generic base repository for common CRUD operations.

```python
from typing import Generic, TypeVar, Protocol

T = TypeVar("T")
K = TypeVar("K")

class Repository(Protocol, Generic[T, K]):
    async def get_by_id(self, id: K) -> T | None: ...
    async def add(self, entity: T) -> T: ...
    async def update(self, entity: T) -> T: ...
    async def delete(self, id: K) -> None: ...
```

### 6.C Migrations

- Use Alembic for all schema changes. Never modify the database manually.
- Every migration must be reversible. Always write `downgrade()`.
- Run migrations in CI before tests. Run migrations in deployment before app start.
- Use async migrations with `asyncpg`.

### 6.D Query Performance

- Use `selectinload` or `joinedload` for relationships that are always needed. Avoid N+1 queries.
- Add indexes on columns used in `WHERE`, `JOIN`, and `ORDER BY` clauses.
- Never use `SELECT *`. Always specify columns explicitly.
- Use `yield_per()` for large result sets.

---

## 7. REDIS RULES

### 7.A When to Use Redis

- FSM storage for multi-instance deployments.
- Rate limiting counters (sliding window or token bucket).
- Caching LLM responses for repeated queries.
- Temporary data storage (verification codes, one-time tokens).
- Pub/Sub for cross-instance invalidation.

### 7.B Client Setup

```python
import redis.asyncio as redis

redis_client = redis.from_url(
    config.redis_url.unicode_string(),
    encoding="utf-8",
    decode_responses=True,
)
```

### 7.C Key Naming Convention

- Use colon-separated namespaces: `{service}:{entity}:{identifier}`
- Examples: `fsm:12345`, `cache:llm:sha256_hash`, `rate:group:-100123`, `session:user:67890`

---

## 8. DEPENDENCY INJECTION

### 8.A Framework

- Use Dishka as the DI container. It is async-native and integrates with aiogram.
- Wire providers in `dependencies.py`. Group by domain.
- Never use singletons for database sessions. Use factory/scope-based providers.

### 8.B Provider Pattern

```python
from dishka import Provider, Scope, provide

class CoreProviders(Provider):
    scope = Scope.APP

    @provide
    async def get_redis(self, config: BotConfig) -> redis.Redis:
        return redis.from_url(config.redis_url.unicode_string())

    @provide
    async def get_llm_provider(self, config: BotConfig) -> LLMProvider:
        if config.llm_provider == "openai":
            return OpenAIProvider(config.openai_api_key.get_secret_value())
        ...
```

### 8.C Testing with DI

- Override providers in tests to inject fakes.
- Use `make_async_container` with test providers that return in-memory implementations.
- Never patch with `unittest.mock` when DI overriding is available.

---

## 9. ERROR HANDLING

### 9.A Exception Hierarchy

Define domain exceptions that map to user-facing messages:

```python
class BotError(Exception): ...
class UserNotFoundError(BotError): ...
class RateLimitExceededError(BotError): ...
class LLMProviderError(BotError): ...
class InvalidStateError(BotError): ...
```

### 9.B Handler-Level Errors

- Catch domain exceptions in middleware. Translate to user-facing messages.
- Never expose stack traces to users.
- Log all unhandled exceptions with full context (user ID, chat ID, message text, traceback).
- For LLM errors, implement retry with exponential backoff (max 3 retries, base 2s).

### 9.C Telegram API Errors

- Catch `aiogram.exceptions.TelegramAPIError` at the dispatcher level.
- Handle `TelegramForbiddenError` (bot was blocked) by logging and stopping updates for that user.
- Handle `TelegramRetryAfter` by sleeping the requested duration.
- Handle `TelegramBadRequest` by logging the problematic call details.

---

## 10. CONFIGURATION

### 10.A Settings Class

```python
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr

class BotConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    bot_token: SecretStr
    database_url: SecretStr
    redis_url: SecretStr
    llm_provider: str = "openai"
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    admin_ids: list[int] = []
    log_level: str = "INFO"
```

### 10.B Configuration Rules

- All secrets use `SecretStr`. Never store plain text secrets.
- Provide sensible defaults for non-secret values.
- Validate configuration at startup. Fail fast if required secrets are missing.
- Use `.env` files for local development only. Never commit `.env` to the repository.
- Use environment variables in production. Never mount `.env` files in Docker without explicit documentation.

---

## 11. LOGGING AND MONITORING

### 11.A Logging Setup

- Use Python's `logging` module with `structlog` for structured output.
- Log level: `DEBUG` in development, `INFO` in production.
- Log format must include: timestamp, level, logger name, message, and optional context fields.

### 11.B What to Log

- Every incoming update (user ID, chat ID, message type).
- Every LLM call (provider, model, token usage, latency).
- Every database query (query, duration) at DEBUG level.
- Every error with full traceback and context.
- Middleware entry/exit at DEBUG level.

### 11.C What NOT to Log

- User message content in plain text (log hashes or truncated versions for PII).
- API keys, tokens, or any secret value.
- Full conversation history dumps.

---

## 12. SECURITY

### 12.A Authentication and Authorization

- Verify `user.id` against `admin_ids` for admin commands.
- For group bots, check `chat.type` and bot permissions.
- Use deep-linking with signed payloads for user identification.
- Implement rate limiting per user and per group.

### 12.B Input Validation

- Validate all user input with Pydantic models before processing.
- Sanitize text before including in LLM prompts (strip control characters, limit length).
- Validate callback data with `CallbackData` factories. Never trust raw callback strings.

### 12.C Secrets Management

- Never hardcode secrets. Ever.
- Use environment variables or a secrets manager (HashiCorp Vault, AWS Secrets Manager) in production.
- Rotate API keys regularly.
- Use `SecretStr` in Pydantic settings. Never log secret values.

---

## 13. TESTING

### 13.A Test Structure

- **Unit tests:** Domain logic, services with fake repositories, prompt formatting.
- **Integration tests:** Database operations, Redis operations, full handler flows.
- **E2E tests (optional):** Full Telegram update simulation with `MockedBot`.

### 13.B Test Conventions

- Use `pytest` with `pytest-asyncio`.
- All async tests use the `asyncio` marker or default mode.
- Use fixtures for common dependencies (fake repos, test config, mock bot).
- Test file names: `test_{module_name}.py`. Test function names: `test_{behavior}`.

### 13.C Fake Repositories for Testing

```python
class FakeUserRepository:
    def __init__(self) -> None:
        self._users: dict[int, User] = {}

    async def get_by_id(self, user_id: int) -> User | None:
        return self._users.get(user_id)

    async def add(self, user: User) -> User:
        self._users[user.id] = user
        return user
```

### 13.D Handler Testing with MockedBot

```python
from aiogram.testing import MockedBot
from aiogram.types import Update, Message

async def test_start_command() -> None:
    bot = MockedBot()
    message = Message(message_id=1, date=now(), chat=Chat(id=1, type="private"), from_user=User(id=1, is_bot=False)
    update = Update(update_id=1, message=message)

    result = await dp.feed_update(bot, update)
    assert result is not None
```

---

## 14. DOCKER RULES

### 14.A Dockerfile

- Use multi-stage builds. Build stage installs dependencies, runtime stage copies only necessary files.
- Base image: `python:3.12-slim` for runtime.
- Run as a non-root user.
- Use `uv` for fast dependency installation in the build stage.

### 14.B Docker Compose

Services must include:

```yaml
services:
  bot:
    build: .
    depends_on:
      db:
        condition: service_healthy
      redis:
        condition: service_healthy
    env_file: .env
    restart: unless-stopped

  db:
    image: postgres:16-alpine
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
    volumes:
      - pg_data:/var/lib/postgresql/data

  redis:
    image: redis:7-alpine
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
```

---

## 15. PERFORMANCE

### 15.A Async Patterns

- Never use `asyncio.sleep()` for intentional delays in production code (except retry backoff).
- Use `asyncio.gather()` for concurrent independent operations.
- Use `asyncio.TaskGroup` for structured concurrency.
- Never block the event loop. All I/O must be async.

### 15.B Rate Limiting

- Implement per-user rate limiting using Redis sliding window.
- Implement per-group rate limiting for group bots.
- Respect Telegram API rate limits (30 msg/sec to different users, 1 msg/sec in groups).
- Use `aiogram`'s built-in `ThrottlingMiddleware` for basic throttling.

### 15.C Caching

- Cache LLM responses for identical queries within a time window.
- Use Redis with TTL for cache entries.
- Cache key must include the full request hash (model, messages, temperature, tools).
- Invalidation: clear cache when relevant data changes.

---

## 16. CODE STYLE

### 16.A Mandatory Tools

- **Formatter:** `ruff format` (not Black).
- **Linter:** `ruff check` (not flake8, not pylint).
- **Type checker:** `mypy` with `strict` mode.
- **Import sorter:** `ruff` handles this (isort replacement).

### 16.B Naming Conventions

| Element | Convention | Example |
|---------|-----------|---------|
| Module/file | `snake_case` | `rate_limit.py` |
| Class | `PascalCase` | `UserRepository` |
| Function/method | `snake_case` | `get_user_by_id` |
| Constant | `UPPER_SNAKE_CASE` | `MAX_RETRIES` |
| Private | `_leading_underscore` | `_parse_callback` |
| FSM State | `snake_case` | `awaiting_name` |
| Callback Data | `PascalCase` | `ActionCB` |
| Router variable | `router` | `router = Router()` |
| Config field | `snake_case` | `bot_token` |

### 16.B Prohibited Patterns

- No `print()` statements. Use `logging`.
- No bare `except:`. Always specify exception types.
- No `type: ignore` comments without an associated `# noqa` explanation.
- No `import *`. Always import specific names.
- No mutable default arguments. Use `None` and initialize inside the function.
- No `os.environ.get()` in service code. Read config once via `BotConfig`.
- No `datetime.utcnow()`. Use `datetime.now(timezone.utc)`.
- No `requests` library. Use `httpx` for any HTTP calls.

---

## 17. ANTI-PATTERNS

### 17.A Architecture Anti-Patterns

- **God router:** One router file with hundreds of handlers. Fix: split by feature domain.
- **Handler with logic:** Business logic in handler functions. Fix: extract to services.
- **Direct DB in handler:** Importing `session` or `engine` in a router. Fix: use middleware + DI.
- **Global bot instance:** `bot = Bot(token=...)` at module level. Fix: create in `main()` and inject.
- **Sync in async:** Using `requests.get()` or `sqlite3` inside async handlers. Fix: use async equivalents.

### 17.B LLM Anti-Patterns

- **Hardcoded system prompt:** Prompt string inside a service. Fix: externalize to config/templates.
- **No conversation limit:** Infinite message history sent to LLM. Fix: sliding window.
- **No error handling for LLM:** Raw API call without try/except. Fix: retry with backoff + fallback.
- **Streaming without typing:** Long LLM response without "typing" indicator. Fix: send chat action.
- **No token tracking:** No logging of token usage. Fix: log tokens per request for cost monitoring.

### 17.C Security Anti-Patterns

- **Admin check by username:** Checking `message.from_user.username` for admin access. Fix: check `user.id` against allowlist.
- **Raw callback parsing:** Splitting `callback_data.data` by `:`. Fix: use `CallbackData` factory.
- **SQL in strings:** Raw SQL queries with string formatting. Fix: use SQLAlchemy ORM.
- **Secret in logs:** Logging `bot.token` or API keys. Fix: use `SecretStr`.

---

## 18. CHECKLIST — PRE-FLIGHT

Before delivering any code, verify every item:

### Structure
- [ ] All files follow the project structure convention
- [ ] No circular imports
- [ ] No unused imports
- [ ] All modules have `__init__.py`

### Code Quality
- [ ] `ruff check` passes with zero errors
- [ ] `ruff format` passes with zero diffs
- [ ] `mypy` passes in strict mode
- [ ] All functions have type hints
- [ ] All public functions have docstrings
- [ ] No mutable default arguments
- [ ] No bare `except:` clauses

### Architecture
- [ ] Handlers are thin (parsing + service call + response)
- [ ] Services contain business logic
- [ ] Domain models have zero framework imports
- [ ] Repository interfaces are in domain, implementations in infrastructure
- [ ] DI is wired correctly

### aiogram Specific
- [ ] Routers are used, not direct dispatcher handlers
- [ ] FSM states are defined in `fsm/states.py`
- [ ] Callback data uses `CallbackData` factory
- [ ] Magic filters are used for update matching
- [ ] FSM storage is Redis (not MemoryStorage) for production

### LLM Specific
- [ ] Provider abstraction is in place
- [ ] System prompts are externalized
- [ ] Conversation history has a sliding window
- [ ] Token usage is logged
- [ ] Error handling includes retry with backoff

### Security
- [ ] All secrets use `SecretStr`
- [ ] Admin commands check `user.id` against allowlist
- [ ] Rate limiting is configured
- [ ] Input is validated with Pydantic

### Infrastructure
- [ ] Database sessions are created per-request via middleware
- [ ] Migrations are reversible
- [ ] Docker Compose includes healthchecks
- [ ] CI pipeline runs lint, type check, and tests

---

## 19. CHECKLIST — PRODUCTION READINESS

Before deploying to production:

- [ ] All test suites pass
- [ ] Coverage is above 80%
- [ ] `.env.example` documents all required environment variables
- [ ] Docker image builds successfully
- [ ] Docker Compose starts all services and passes healthchecks
- [ ] Alembic migrations run successfully against a fresh database
- [ ] Redis connection is verified
- [ ] LLM provider responds to a test prompt
- [ ] FSM state is stored in Redis, not memory
- [ ] Rate limiting is active
- [ ] Error logging captures full context
- [ ] No secrets are committed to the repository
- [ ] README contains setup, configuration, and deployment instructions
- [ ] Graceful shutdown is handled (SIGTERM → stop polling → close connections)