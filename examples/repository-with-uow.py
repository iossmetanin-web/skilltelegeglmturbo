"""
Repository with Unit of Work — Clean data access pattern for aiogram bots.

This file demonstrates:
  - Generic abstract base repository with full CRUD operations
  - Concrete SQLAlchemy async repository for a User entity
  - Unit of Work as an async context manager that coordinates repositories
  - Example service showing how to use the UoW in business logic

The Unit of Work pattern ensures that multiple repository operations
share a single database transaction and are committed or rolled back together.
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any, Generic, Optional, TypeVar

from sqlalchemy import Column, Integer, String, select, update, delete
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

logging.basicConfig(level=logging.INFO, format="%(name)s | %(message)s")
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SQLAlchemy base and entity
# ---------------------------------------------------------------------------


class Base(AsyncAttrs, DeclarativeBase):
    """Async-compatible SQLAlchemy declarative base."""

    pass


class UserModel(Base):
    """User database entity mapped to the 'users' table."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="en")

    def __repr__(self) -> str:
        return f"<User id={self.id} telegram_id={self.telegram_id} name={self.full_name}>"


# ---------------------------------------------------------------------------
# Generic abstract repository
# ---------------------------------------------------------------------------

T = TypeVar("T", bound=Base)
ID_TYPE = TypeVar("ID_TYPE")


class AbstractRepository(ABC, Generic[T, ID_TYPE]):
    """Type-safe async repository with full CRUD operations.

    Concrete implementations provide the actual SQLAlchemy queries.
    """

    @abstractmethod
    async def add(self, entity: T) -> T:
        """Persist a new entity. Returns the entity with populated ID."""
        ...

    @abstractmethod
    async def get_by_id(self, entity_id: ID_TYPE) -> Optional[T]:
        """Fetch a single entity by its primary key. Returns None if not found."""
        ...

    @abstractmethod
    async def get_all(self, limit: int = 100, offset: int = 0) -> list[T]:
        """Return a paginated list of entities."""
        ...

    @abstractmethod
    async def update(self, entity_id: ID_TYPE, **kwargs: Any) -> Optional[T]:
        """Update specific fields on an entity. Returns updated entity or None."""
        ...

    @abstractmethod
    async def delete(self, entity_id: ID_TYPE) -> bool:
        """Delete an entity by ID. Returns True if it was found and deleted."""
        ...


# ---------------------------------------------------------------------------
# Concrete user repository
# ---------------------------------------------------------------------------


class UserRepository(AbstractRepository[UserModel, int]):
    """SQLAlchemy-backed async repository for User entities."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entity: UserModel) -> UserModel:
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity

    async def get_by_id(self, entity_id: int) -> Optional[UserModel]:
        stmt = select(UserModel).where(UserModel.id == entity_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_all(self, limit: int = 100, offset: int = 0) -> list[UserModel]:
        stmt = select(UserModel).limit(limit).offset(offset)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_telegram_id(self, telegram_id: int) -> Optional[UserModel]:
        """Custom query: find a user by their Telegram user ID."""
        stmt = select(UserModel).where(UserModel.telegram_id == telegram_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def update(self, entity_id: int, **kwargs: Any) -> Optional[UserModel]:
        stmt = (
            update(UserModel)
            .where(UserModel.id == entity_id)
            .values(**kwargs)
            .returning(UserModel)
        )
        result = await self._session.execute(stmt)
        await self._session.flush()
        return result.scalar_one_or_none()

    async def delete(self, entity_id: int) -> bool:
        stmt = delete(UserModel).where(UserModel.id == entity_id).returning(UserModel.id)
        result = await self._session.execute(stmt)
        await self._session.flush()
        return result.scalar_one_or_none() is not None


# ---------------------------------------------------------------------------
# Unit of Work
# ---------------------------------------------------------------------------


class UnitOfWork:
    """Async context manager that coordinates repositories within a single transaction.

    Usage::

        async with uow_factory() as uow:
            user = await uow.users.get_by_telegram_id(telegram_id)
            if user:
                await uow.users.update(user.id, full_name="New Name")
            else:
                await uow.users.add(UserModel(...))
            # Commit is automatic on successful exit
            # Rollback is automatic on exception
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: Optional[AsyncSession] = None

    @property
    def users(self) -> UserRepository:
        """Access the user repository."""
        if self._session is None:
            raise RuntimeError("UnitOfWork must be used as an async context manager.")
        return UserRepository(self._session)

    async def __aenter__(self) -> "UnitOfWork":
        self._session = self._session_factory()
        await self._session.begin()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type is not None:
            await self._session.rollback()
            logger.debug("UnitOfWork rolled back due to exception")
        else:
            await self._session.commit()
            logger.debug("UnitOfWork committed successfully")
        await self._session.close()
        self._session = None

    async def commit(self) -> None:
        """Manually commit the current transaction (for multi-step flows)."""
        if self._session:
            await self._session.commit()

    async def rollback(self) -> None:
        """Manually roll back the current transaction."""
        if self._session:
            await self._session.rollback()


# ---------------------------------------------------------------------------
# Example: Service using Unit of Work
# ---------------------------------------------------------------------------


class UserService:
    """Business logic service that uses Unit of Work for data access."""

    def __init__(self, uow_factory: type[UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def register_user(
        self,
        telegram_id: int,
        username: Optional[str],
        full_name: str,
        language: str = "en",
    ) -> UserModel:
        """Register a new user or return the existing one."""
        async with self._uow_factory() as uow:
            existing = await uow.users.get_by_telegram_id(telegram_id)
            if existing:
                logger.info("User %d already exists (DB id=%d)", telegram_id, existing.id)
                return existing

            user = UserModel(
                telegram_id=telegram_id,
                username=username,
                full_name=full_name,
                language=language,
            )
            created = await uow.users.add(user)
            logger.info("Created user %d with DB id=%d", telegram_id, created.id)
            return created

    async def update_language(self, telegram_id: int, language: str) -> bool:
        """Update a user's language preference. Returns True if user was found."""
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_telegram_id(telegram_id)
            if not user:
                return False
            await uow.users.update(user.id, language=language)
            return True

    async def list_users(self, limit: int = 20) -> list[UserModel]:
        """List registered users with pagination."""
        async with self._uow_factory() as uow:
            return await uow.users.get_all(limit=limit)


# ---------------------------------------------------------------------------
# Bootstrap and demonstration
# ---------------------------------------------------------------------------


def create_uow_factory(database_url: str = "sqlite+aiosqlite:///./bot.db") -> type[UnitOfWork]:
    """Create a UnitOfWork class bound to the given database URL."""
    engine = create_async_engine(database_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    # Run this once at startup to create tables:
    # async with engine.begin() as conn:
    #     await conn.run_sync(Base.metadata.create_all)

    class AppUnitOfWork(UnitOfWork):
        def __init__(self) -> None:
            super().__init__(session_factory)

    return AppUnitOfWork


async def main() -> None:
    """Demonstrate the repository + UoW pattern end-to-end."""
    engine = create_async_engine("sqlite+aiosqlite:///./example.db", echo=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    # Create tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    class AppUnitOfWork(UnitOfWork):
        def __init__(self) -> None:
            super().__init__(session_factory)

    service = UserService(AppUnitOfWork)

    # Register a user
    user = await service.register_user(
        telegram_id=987654321,
        username="alice",
        full_name="Alice Smith",
    )
    logger.info("Registered: %r", user)

    # List all users
    users = await service.list_users()
    for u in users:
        logger.info("Found: %r", u)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())