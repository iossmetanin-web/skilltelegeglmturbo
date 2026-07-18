# Alembic Async Setup Guide

Complete guide for using Alembic with SQLAlchemy async engines in aiogram bots.

---

## 1. Install dependencies

```bash
pip install alembic asyncpg aiosqlite
```

- `asyncpg` for PostgreSQL (production)
- `aiosqlite` for SQLite (development/testing)

---

## 2. alembic.ini configuration

Place `alembic.ini` in your project root. The key change is pointing `sqlalchemy.url` to an async-compatible driver — **but note that Alembic's `env.py` will override this at runtime**, so the value here can be a placeholder:

```ini
[alembic]
script_location = alembic
# This is overridden by env.py — use env variable instead
sqlalchemy.url = placeholder

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console

[logger_sqlalchemy]
level = WARN
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers =
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
```

---

## 3. env.py with async engine

Replace the default `alembic/env.py` with this async-compatible version:

```python
import asyncio
import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config, create_async_engine

# Import your Base so Alembic can auto-generate migrations
from app.db.models import Base  # Adjust import path to your project

# Alembic Config object
config = context.config

# Set up logging from alembic.ini
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Target metadata for autogenerate support
target_metadata = Base.metadata


def get_url() -> str:
    """Read the database URL from environment variables.

    Supports both sync and async drivers. Alembic's offline mode
    and migration rendering require a sync URL, so we strip
    the async driver prefix when running offline.
    """
    url = os.environ.get("DATABASE_URL", "sqlite+aiosqlite:///./bot.db")

    # Alembic rendering requires a sync-compatible URL
    if context.is_offline_mode():
        url = url.replace("+aiosqlite", "+sqlite3")
        url = url.replace("+asyncpg", "+psycopg2")

    return url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (generates SQL script only)."""
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    """Execute migrations against a live connection."""
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and run migrations in online mode."""
    configuration = config.get_section(config.config_ini_section)
    configuration["sqlalchemy.url"] = get_url()

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Entry point for online (live database) migrations."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

---

## 4. Sample auto-generated migration

After creating models and running `alembic revision --autogenerate -m "add users table"`, you'll get:

```python
"""add users table

Revision ID: a1b2c3d4e5f6
Revises: None
Create Date: 2025-01-15 10:30:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("telegram_id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(64), nullable=True),
        sa.Column("full_name", sa.String(128), nullable=False),
        sa.Column("email", sa.String(256), nullable=True),
        sa.Column("language", sa.String(10), server_default="en", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("telegram_id"),
    )
    op.create_index("ix_users_telegram_id", "users", ["telegram_id"])


def downgrade() -> None:
    op.drop_index("ix_users_telegram_id", table_name="users")
    op.drop_table("users")
```

---

## 5. Running migrations in Docker

Add a migration step to your Dockerfile or use an entrypoint script:

```dockerfile
# In Dockerfile, after copying source:
RUN alembic upgrade head

# Or in docker-compose, use an init command:
```

```yaml
# docker-compose.yml — bot service
bot:
  build: .
  command: >
    sh -c "alembic upgrade head && python -m app.main"
  env_file:
    - .env
  depends_on:
    postgres:
      condition: service_healthy
```

### Common commands

```bash
# Generate a new migration (run from host or container)
alembic revision --autogenerate -m "description of changes"

# Apply all pending migrations
alembic upgrade head

# Rollback one migration
alembic downgrade -1

# Rollback to a specific revision
alembic downgrade a1b2c3d4e5f6

# Show current version
alembic current

# Show migration history
alembic history --verbose
```

---

## 6. Environment variable reference

| Variable | Example | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://bot:pass@postgres:5432/bot_db` | Async DB connection string |
| `DATABASE_URL` | `sqlite+aiosqlite:///./bot.db` | SQLite for local development |