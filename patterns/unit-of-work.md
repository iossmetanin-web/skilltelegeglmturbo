# Unit of Work Pattern — telegram-ai-master

Manages transaction boundaries. `async with uow:` ensures atomic commits or clean rollbacks across all repositories sharing one session.

## Core Guarantee

```
async with uow:
    user = await uow.users.get_or_create()  # shared session
    await uow.subscriptions.create()        # shared session
    await uow.commit()  # all or nothing
# ← rollback if exception before commit
```

| Guarantee | Implementation |
|-----------|---------------|
| Atomicity | All repos share one `AsyncSession` |
| Commit on success | `uow.commit()` only |
| Rollback on failure | `__aexit__` rolls back if not committed |
| Session cleanup | `__aexit__` always closes |

## 1. Abstract Unit of Work

```python
# src/domain/unit_of_work.py
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.domain.repositories.user_repository import AbstractUserRepository
    from src.domain.repositories.subscription_repository import AbstractSubscriptionRepository


class AbstractUnitOfWork(ABC):
    users: AbstractUserRepository
    subscriptions: AbstractSubscriptionRepository

    async def __aenter__(self) -> Self: return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        if exc_type is not None:
            await self.rollback()
        await self.close()

    @abstractmethod
    async def commit(self) -> None: ...

    @abstractmethod
    async def rollback(self) -> None: ...

    @abstractmethod
    async def close(self) -> None: ...
```

## 2. SQLAlchemy Implementation

```python
# src/infrastructure/db/unit_of_work.py
import logging
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from src.domain.unit_of_work import AbstractUnitOfWork
from src.infrastructure.db.repositories.sqlalchemy_user_repository import SQLAlchemyUserRepository
from src.infrastructure.db.repositories.sqlalchemy_subscription_repository import SQLAlchemySubscriptionRepository

logger = logging.getLogger(__name__)

class SqlAlchemyUnitOfWork(AbstractUnitOfWork):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> Self:
        self._session = self._session_factory()
        self.users = SQLAlchemyUserRepository(self._session)
        self.subscriptions = SQLAlchemySubscriptionRepository(self._session)
        return self

    async def commit(self) -> None:
        assert self._session is not None, "UoW must be entered via async with"
        try:
            await self._session.commit()
            logger.debug("Transaction committed")
        except Exception:
            await self.rollback()
            logger.exception("Commit failed, rolled back")
            raise

    async def rollback(self) -> None:
        if self._session is not None:
            await self._session.rollback()

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
```

## 3. Fake UoW for Testing

```python
# src/tests/fakes/fake_unit_of_work.py
from src.domain.unit_of_work import AbstractUnitOfWork
from src.tests.fakes.fake_user_repository import FakeUserRepository
from src.tests.fakes.fake_subscription_repository import FakeSubscriptionRepository

class FakeUnitOfWork(AbstractUnitOfWork):
    def __init__(self) -> None:
        self.users = FakeUserRepository()
        self.subscriptions = FakeSubscriptionRepository()
        self._committed = False
        self._rolled_back = False

    async def commit(self) -> None: self._committed = True
    async def rollback(self) -> None: self._rolled_back = True
    async def close(self) -> None: pass

    @property
    def committed(self) -> bool: return self._committed

    def reset(self) -> None:
        self._committed = self._rolled_back = False
```

## 4. Service Usage

```python
# src/features/user/user_service.py
class UserService:
    async def register(self, telegram_id: int, username: str | None,
                       first_name: str | None, uow: AbstractUnitOfWork) -> tuple[User, bool]:
        async with uow:
            user, created = await uow.users.get_or_create(
                telegram_id=telegram_id, username=username, first_name=first_name)
            if created:
                await uow.subscriptions.create(user_id=user.id, plan_id=1)
            await uow.commit()
        return user, created
```

## 5. Dishka Provider

```python
# src/dishka/providers.py
from dishka import Provider, Scope, provide

class DatabaseProvider(Provider):
    @provide(scope=Scope.REQUEST)
    async def get_uow(self, factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AbstractUnitOfWork]:
        uow = SqlAlchemyUnitOfWork(factory)
        async with uow:
            yield uow
```

## Behavior Table

| Scenario | Commit? | Rollback? | Close? |
|----------|---------|-----------|--------|
| `async with uow:` + `commit()` + clean exit | ✅ | ❌ | ✅ |
| `async with uow:` + no commit + clean exit | ❌ | ✅ | ✅ |
| `async with uow:` + exception raised | ❌ | ✅ | ✅ |
| Exception inside `commit()` | ❌ | ✅ | ✅ |