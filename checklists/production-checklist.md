# Production Deployment Checklist

> Run through every item before going live. Each item is verifiable — no guesses.

---

## Configuration

- [ ] All required environment variables are set (BOT_TOKEN, BOT_*_API_KEY)
- [ ] No default/placeholder values remain for secrets (tokens, API keys, DSNs)
- [ ] `.env` file is excluded from version control (verify in `.gitignore`)
- [ ] BOT_LOG_LEVEL set to `INFO` or `WARNING` (not `DEBUG` in production)
- [ ] BOT_ADMIN_IDS contains correct Telegram user IDs
- [ ] BOT_ADMIN_ONLY_MODE is intentionally set (off for public bots, on for internal)
- [ ] LLM provider selection matches the configured API key
- [ ] BOT_LLM_MAX_TOKENS is within budget for expected traffic volume

## Database

- [ ] `alembic upgrade head` runs cleanly against the production database
- [ ] All migration files have a working `downgrade()` function
- [ ] `downgrade -1` followed by `upgrade head` completes without error
- [ ] Database indexes exist for all primary query patterns
- [ ] Connection pool size (`BOT_DB_POOL_SIZE`) matches database limits
- [ ] SSL/TLS is enforced in the database connection URL if required
- [ ] Database backups are scheduled and verified restorable
- [ ] No N+1 queries in hot paths (check with query logging enabled)

## Redis

- [ ] Redis instance is reachable from the bot container/host
- [ ] `BOT_REDIS_URL` includes authentication if Redis requires it
- [ ] FSM storage key TTL (`BOT_REDIS_FSM_TTL`) is set appropriately
- [ ] Redis maxmemory policy is configured (e.g., `allkeys-lru`)
- [ ] Connection pooling is configured for the Redis client
- [ ] Redis persistence (RDB/AOF) is enabled if FSM state must survive restarts

## Bot Core

- [ ] Bot token is valid and the bot is responsive to `/start`
- [ ] Webhook URL is set correctly (or long-polling is confirmed as the transport)
- [ ] Webhook TLS certificate is valid and not expired (if using self-hosted webhook)
- [ ] Rate limiting is configured for outgoing Telegram API calls
- [ ] Error handler catches all exceptions and logs them (no silent failures)
- [ ] Bot gracefully handles `TelegramForbiddenError` for blocked users
- [ ] Message size limits are respected (4096 chars for responses)
- [ ] Long-running operations use `ChatAction` to show typing status

## LLM Integration

- [ ] API key for the active LLM provider is valid and has sufficient quota
- [ ] Fallback provider is configured (or graceful degradation on API failure)
- [ ] System prompt templates are loaded from config, not hardcoded
- [ ] Token budget per request is enforced (input + output ≤ max_tokens)
- [ ] LLM request timeout is set (`BOT_LLM_TIMEOUT`) and retry logic is in place
- [ ] PII is not leaked into prompt context or system logs
- [ ] LLM response parsing handles malformed output gracefully
- [ ] Rate limits for the LLM provider API are respected

## Security

- [ ] Admin-only commands verify user ID against `BOT_ADMIN_IDS`
- [ ] User input is sanitized before being inserted into prompts or DB queries
- [ ] No secrets, tokens, or API keys appear in log output
- [ ] Structured logging does not include full message text by default
- [ ] Input validation rejects messages exceeding maximum allowed length
- [ ] Callback data uses `CallbackData` factory — never raw string parsing
- [ ] Inline keyboard buttons with external links are prefixed with warning text

## Monitoring & Observability

- [ ] Structured logging (structlog) outputs JSON in production mode
- [ ] Error tracking (Sentry or equivalent) is configured and receiving events
- [ ] Health check endpoint (`/health`) is reachable and returns 200
- [ ] Key metrics are instrumented: messages processed, LLM calls, error rate
- [ ] Log aggregation is configured (stdout → collector or file rotation)
- [ ] Alerting rules exist for: bot down, error rate spike, LLM quota exhaustion

## Docker

- [ ] Docker image builds without warnings: `docker build -t bot .`
- [ ] Container runs as non-root user (verify with `docker exec whoami`)
- [ ] HEALTHCHECK instruction passes within `start_period`
- [ ] Volumes are mounted for persistent data (database, Redis if local)
- [ ] Docker Compose health checks for all dependent services pass
- [ ] Container restart policy is set (`unless-stopped` or `on-failure`)
- [ ] No build artifacts or `.env` files are baked into the image

## CI/CD

- [ ] All CI checks pass on the deployment commit (lint, typecheck, tests)
- [ ] Test coverage meets the minimum threshold (≥70%)
- [ ] Deployment pipeline is triggered and completes successfully
- [ ] Rollback procedure is documented and tested (previous image tag works)
- [ ] Staging environment mirrors production configuration
- [ ] Smoke tests pass post-deploy: `/start`, one LLM query, admin command