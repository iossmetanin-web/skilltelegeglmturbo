# Production Deployment for Telegram Bots

> Docker, Docker Compose, graceful shutdown, scaling, monitoring, and zero-downtime updates.

---

## 1. Docker Multi-Stage Build

```dockerfile
# ---- Build Stage ----
FROM python:3.12-slim AS builder

WORKDIR /build
COPY pyproject.toml bun.lockb ./
RUN pip install --no-cache-dir bun && \
    bun install --frozen-lockfile --production

# ---- Runtime Stage ----
FROM python:3.12-slim AS runtime

RUN groupadd -r botuser && useradd -r -g botuser -d /app botuser

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /build/node_modules/.cache/bun/install/global/node_modules /usr/local/lib/python3.12/site-packages

# Copy application code
COPY --chown=botuser:botuser src/ ./src/
COPY --chown=botuser:botuser prompts/ ./prompts/
COPY --chown=botuser:botuser alembic/ ./alembic/
COPY --chown=botuser:botuser alembic.ini ./

USER botuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

CMD ["python", "-m", "src.bot"]
```

### Build & Run

```bash
docker build -t telegram-bot:latest .
docker run -d --name bot --env-file .env telegram-bot:latest
```

---

## 2. Docker Compose (Full Stack)

```yaml
# docker-compose.yml
version: "3.9"

services:
  bot:
    build: .
    restart: unless-stopped
    env_file: .env
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    ports:
      - "8000:8000"
    deploy:
      replicas: 1  # Increase for horizontal scaling
      resources:
        limits:
          memory: 512M
          cpus: "1.0"
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 15s

  postgres:
    image: postgres:16-alpine
    restart: unless-stopped
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-botdb}
      POSTGRES_USER: ${POSTGRES_USER:-bot}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-bot}"]
      interval: 10s
      timeout: 5s
      retries: 5

  redis:
    image: redis:7-alpine
    restart: unless-stopped
    command: redis-server --maxmemory 256mb --maxmemory-policy allkeys-lru
    volumes:
      - redis_data:/data
    ports:
      - "6379:6379"
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5

volumes:
  postgres_data:
  redis_data:
```

---

## 3. Environment Variable Management

```bash
# .env (never commit to git)
# --- Bot ---
BOT_TOKEN=123456:ABC-DEF...
BOT_ALLOWED_UPDATES=["message","callback_query","my_chat_member"]
BOT_WEBHOOK_URL=https://bot.example.com/webhook
BOT_WEBHOOK_PORT=8000

# --- PostgreSQL ---
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
POSTGRES_DB=botdb
POSTGRES_USER=bot
POSTGRES_PASSWORD=<generated-password>

# --- Redis ---
REDIS_HOST=redis
REDIS_PORT=6379
REDIS_DB=0

# --- LLM Providers ---
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...

# --- App ---
ENVIRONMENT=production
LOG_LEVEL=INFO
ADMIN_TELEGRAM_IDS=[111,222,333]
```

### Loading in Python

```python
# src/config.py
from pydantic_settings import BaseSettings
from pydantic import field_validator

class Settings(BaseSettings):
    BOT_TOKEN: str
    ENVIRONMENT: str = "production"
    LOG_LEVEL: str = "INFO"
    ADMIN_TELEGRAM_IDS: list[int] = []

    # PostgreSQL
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "botdb"
    POSTGRES_USER: str = "bot"
    POSTGRES_PASSWORD: str = ""

    # Redis
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0

    # LLM
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    @field_validator("ADMIN_TELEGRAM_IDS", mode="before")
    @classmethod
    def parse_admin_ids(cls, v):
        if isinstance(v, str):
            return json.loads(v)
        return v

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

settings = Settings()
```

---

## 4. Graceful Shutdown

```python
import signal
import asyncio

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app):
    """Manage startup and shutdown lifecycle."""
    # Startup
    logger.info("Starting bot...")
    db_engine = create_async_engine(settings.database_url, pool_size=10, max_overflow=20)
    redis_pool = redis.Redis(host=settings.REDIS_HOST, port=settings.REDIS_PORT)

    yield {
        "db_engine": db_engine,
        "redis_pool": redis_pool,
    }

    # Shutdown
    logger.info("Shutting down...")
    await redis_pool.close()
    await db_engine.dispose()

# In bot.py — register signal handlers
import aiohttp

async def main():
    dp = await create_dispatcher()
    bot = Bot(token=settings.BOT_TOKEN)

    # Allow 10 seconds for in-flight updates to complete
    stop_event = asyncio.Event()

    def signal_handler(sig, frame):
        logger.info(f"Received signal {sig}, initiating shutdown...")
        stop_event.set()

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    # Start polling in a task
    polling_task = asyncio.create_task(dp.start_polling(bot))

    # Wait for shutdown signal
    await stop_event.wait()

    # Stop accepting new updates
    await dp.stop_polling()
    await polling_task

    # Close bot session
    await bot.session.close()
    logger.info("Shutdown complete.")
```

### Shutdown Sequence

```mermaid
sequenceDiagram
    participant SIG as SIGTERM
    participant BOT as Bot Process
    participant DP as Dispatcher
    participant HAND as In-flight Handlers
    participant DB as Database
    participant TG as Telegram API

    SIG->>BOT: Terminate signal
    BOT->>DP: stop_polling()
    DP->>TG: getUpdates(offset=current, timeout=1)
    TG-->>DP: (no more updates)
    BOT->>HAND: Wait for completion
    HAND-->>BOT: All done
    BOT->>DB: Close connections
    BOT->>BOT: Exit 0
```

---

## 5. Zero-Downtime Updates

### Strategy: Rolling Update with Webhook

```bash
#!/bin/bash
# deploy.sh — Zero-downtime deployment

set -euo pipefail

IMAGE="telegram-bot:$(git rev-parse --short HEAD)"

echo "Building new image..."
docker build -t "$IMAGE" .

echo "Starting new container..."
docker compose up -d --no-deps --build bot

echo "Waiting for health check..."
for i in $(seq 1 30); do
    if docker compose exec -T bot python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" 2>/dev/null; then
        echo "New instance healthy!"
        break
    fi
    sleep 2
done

echo "Stopping old container..."
docker compose stop bot-old 2>/dev/null || true

echo "Cleaning up old images..."
docker image prune -f
```

### Health Check Endpoint

```python
# src/presentation/health.py
from aiohttp import web

async def health_handler(request: web.Request) -> web.Response:
    """Lightweight health check — no DB/Redis queries."""
    return web.json_response({"status": "ok"})

async def ready_handler(request: web.Request) -> web.Response:
    """Readiness check — verifies dependencies."""
    checks = {}

    # DB check
    try:
        async with request.app["db_engine"].connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:
        checks["database"] = f"error: {e}"

    # Redis check
    try:
        await request.app["redis"].ping()
        checks["redis"] = "ok"
    except Exception as e:
        checks["redis"] = f"error: {e}"

    all_ok = all(v == "ok" for v in checks.values())
    return web.json_response({"status": "ready" if all_ok else "degraded", "checks": checks})
```

---

## 6. Horizontal Scaling

### The Challenge

Long polling only supports **one instance** per bot token. For scaling, you must use **webhooks**.

```mermaid
flowchart LR
    TG[Telegram] --> LB[Load Balancer<br/>nginx/Caddy]
    LB --> I1[Bot Instance 1<br/>:8000]
    LB --> I2[Bot Instance 2<br/>:8001]
    LB --> I3[Bot Instance N<br/>:800N]
    I1 --> PG[(PostgreSQL)]
    I2 --> PG
    I3 --> PG
    I1 --> RD[(Redis)]
    I2 --> RD
    I3 --> RD
```

### Key Requirements for Scaling

| Concern | Solution |
|---------|----------|
| FSM state sharing | Redis storage (not MemoryStorage) |
| Rate limiting | Redis-backed (not in-memory) |
| DB connections | Connection pool per instance, limit total |
| In-flight update isolation | No shared mutable state |
| Leader election for tasks | Redis lock for cron-like tasks |
| Message ordering | Not guaranteed across instances (Telegram limitation) |

### Leader Election for Background Tasks

```python
import asyncio

async def run_with_lock(redis: Redis, lock_key: str, task: Coroutine, ttl: int = 60):
    """Only one instance runs the task at a time."""
    lock = redis.lock(lock_key, timeout=ttl)
    acquired = await lock.acquire(blocking=False)

    if not acquired:
        logger.info(f"Lock {lock_key} held by another instance, skipping.")
        return

    try:
        await task
    finally:
        await lock.release()
```

---

## 7. Monitoring Setup

### Structured Logging

```python
import structlog

def setup_logging(log_level: str = "INFO"):
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, log_level)),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
```

### Metrics with Prometheus

```python
from prometheus_client import Counter, Histogram, generate_latest

UPDATE_COUNTER = Counter(
    "bot_updates_total", "Total updates received", ["update_type"]
)
HANDLER_DURATION = Histogram(
    "bot_handler_duration_seconds", "Handler execution time",
    ["handler", "status"]
)
LLM_TOKENS = Counter(
    "bot_llm_tokens_total", "LLM tokens used", ["model", "type"]
)
ACTIVE_FSM_STATES = Gauge(
    "bot_active_fsm_states", "Users currently in FSM flows", ["state_group"]
)

# In middleware:
@router.message.middleware()
async def metrics_middleware(handler, event, data):
    handler_name = data.get("handler_name", "unknown")
    with HANDLER_DURATION.labels(handler=handler_name, status="success").time():
        try:
            return await handler(event, data)
        except Exception:
            HANDLER_DURATION.labels(handler=handler_name, status="error").observe(0)
            raise
```

### Monitoring Checklist

| Metric | Tool | Alert Threshold |
|--------|------|----------------|
| Update processing latency | Prometheus | p99 > 5s |
| Error rate | Prometheus | > 5% of updates |
| DB connection pool usage | Prometheus | > 80% |
| Redis latency | Prometheus | p99 > 100ms |
| Memory usage | Docker stats | > 80% limit |
| Bot API 429 errors | Logs | Any occurrence |
| Pending updates count | Telegram getWebhookInfo | > 100 |
| Container restarts | Docker | > 0 in 1 hour |

---

## 8. Deployment Checklist

- [ ] Multi-stage Dockerfile with non-root user
- [ ] Docker Compose with Postgres + Redis + health checks
- [ ] `.env` file with all secrets (not in git)
- [ ] Graceful shutdown (SIGTERM handler)
- [ ] Health check endpoint (`/health` + `/ready`)
- [ ] Structured JSON logging
- [ ] Redis-backed FSM storage
- [ ] Connection pool limits on DB
- [ ] `drop_pending_updates=True` on first deploy
- [ ] Webhook URL with valid TLS certificate
- [ ] Database migrations run before app starts
- [ ] Prometheus metrics exposed
- [ ] Log aggregation (Loki/ELK) configured
- [ ] Automated backup for PostgreSQL
- [ ] Secret rotation plan for API keys