# Code Review Checklist

> Use this checklist for every PR. Reviewers: reject if any critical item fails.

---

## Architecture & Design

- [ ] Handler functions are thin — orchestration only, no business logic
- [ ] Business logic lives in service layer (`services/`), not in handlers
- [ ] Dependency injection (dishka) is used for all external dependencies
- [ ] New modules follow the existing project structure (`handlers/`, `services/`, `models/`)
- [ ] No circular imports between modules
- [ ] Single Responsibility Principle: each module/class has one clear purpose

## aiogram Patterns

- [ ] Routers are used for handler grouping — no global handler registration
- [ ] Routers are properly included in the dispatcher chain
- [ ] Magic Filters (`F.`) are used for conditional routing, not `if` blocks inside handlers
- [ ] `CallbackData` factory is used for all callback button data
- [ ] `CallbackQuery.answer()` is called in every callback handler
- [ ] FSM states are used for multi-step flows, not ad-hoc session storage
- [ ] Middleware is used for cross-cutting concerns (logging, auth), not duplicated in handlers

## Async Correctness

- [ ] No blocking calls in async context (`time.sleep`, `requests.get`, `open()`)
- [ ] All `await`able calls are properly awaited — no missing `await`
- [ ] `asyncio.gather()` is used for independent concurrent operations
- [ ] Database sessions are acquired and released properly (context manager)
- [ ] No fire-and-forget coroutines without error handling (use `asyncio.create_task` with shield or `TaskGroup`)
- [ ] Cancellation is handled gracefully in long-running operations

## Database

- [ ] All new tables have corresponding Alembic migration files
- [ ] Migration has a working `downgrade()` function
- [ ] New queries use parameterized inputs — no raw f-string SQL
- [ ] No N+1 query patterns (eager loading or `selectinload` where needed)
- [ ] Database sessions are scoped correctly (request-level, not module-level)
- [ ] Transactions are committed/rolled back explicitly or via context manager
- [ ] Indexes exist for all queried columns used in `WHERE`/`JOIN`/`ORDER BY`

## Security

- [ ] No hardcoded secrets, tokens, or API keys in the codebase
- [ ] Admin-only endpoints verify `user.id` against the config allowlist
- [ ] User input is validated and sanitized before use in prompts or SQL
- [ ] Callback data cannot be forged (signed via `CallbackData` factory)
- [ ] Error messages shown to users do not expose internal details (stack traces, DB schema)
- [ ] Rate limiting is applied where applicable (commands, LLM requests)

## Testing

- [ ] New features include corresponding tests (unit or integration)
- [ ] Tests use fakes/mocks for external services (Telegram API, LLM, DB) — no real calls
- [ ] Test names describe expected behavior, not implementation
- [ ] Edge cases are covered: empty input, malformed input, timeout, API errors
- [ ] Tests are independent — no shared mutable state between tests
- [ ] Async tests use `pytest-asyncio` with proper `@pytest.mark.asyncio` or auto mode

## Code Style & Quality

- [ ] `ruff check` passes with zero errors
- [ ] `ruff format` passes — no formatting changes needed
- [ ] `mypy` passes in strict mode (no `type: ignore` without justification)
- [ ] All public functions have type hints for parameters and return values
- [ ] Public modules, classes, and functions have docstrings
- [ ] Import ordering follows isort conventions (handled by ruff)
- [ ] No commented-out code in production paths
- [ ] No `print()` statements — use `structlog` for all logging