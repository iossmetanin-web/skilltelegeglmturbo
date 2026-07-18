# Repository Pattern — telegram-ai-master

Encapsulates data access behind abstract interfaces. Services depend on abstractions; tests swap in fakes.

## Architecture

```
Handler → Service → AbstractRepository (interface)
                         ↑
              ┌──────────┼──────────┐
     SQLAlchemyRepo   FakeRepo
```

**Rules:** Repositories return domain models (never ORM). Never commit — that's Unit of Work's job.

## 1. Abstract Repository

```python
# src/domain/repositories/base.py
from abc import ABC, abstractmethod
from typing import Generic, TypeVar

ModelT = TypeVar("ModelT")

class AbstractRepository(ABC, Generic[ModelT]):
    @abstractmethod
    async def get_by_id(self, id: int) -> ModelT | None: ...

    @abstractmethod
    async def get_all(self, *, limit: int = 100, offset: int = 0) -> list[ModelT]: ...

    @abstractmethod
    async def exists(self, id: int) -> bool: ...

class AbstractCRUDRepository(AbstractRepository[ModelT], Generic[ModelT]):
    @abstractmethod
    async def create(self, **kwargs: object) -> ModelT: ...

    @abstractmethod
    async def update(self, id: int, **kwargs: object) -> ModelT | None: ...

    @abstractmethod
    async def delete(self, id: int) -> bool: ...
```

## 2. Domain-Specific Interface

```python
# src/domain/repositories/user_repository.py
class AbstractUserRepository(AbstractCRUDRepository[User]):
    @abstractmethod
    async def get_by_telegram_id(self, telegram_id: int) -> User | None: ...

    @abstractmethod
    async def get_or_create(self, telegram_id: int, username: str | None,
                            first_name: str | None) -> tuple[User, bool]: ...

    @abstractmethod
    async def count_active(self) -> int: ...
```

## 3. SQLAlchemy Implementation

```python
# src/infrastructure/db/repositories/sqlalchemy_user_repository.py
class SQLAlchemyUserRepository(AbstractUserRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, id: int) -> User | None:
        result = await self._session.execute(select(UserModel).where(UserModel.id == id))
        row = result.scalar_one_or_none()
        return row.to_domain() if row else None

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        result = await self._session.execute(
            select(UserModel).where(UserModel.telegram_id == telegram_id)
        )
        row = result.scalar_one_or_none()
        return row.to_domain() if row else None

    async def get_or_create(self, telegram_id: int, username: str | None,
                            first_name: str | None) -> tuple[User, bool]:
        existing = await self.get_by_telegram_id(telegram_id)
        if existing:
            return existing, False
        orm = UserModel(telegram_id=telegram_id, username=username, first_name=first_name)
        self._session.add(orm)
        await self._session.flush()  # Get generated ID, no commit
        return orm.to_domain(), True

    async def get_all(self, *, limit: int = 100, offset: int = 0) -> list[User]:
        result = await self._session.execute(select(UserModel).order_by(UserModel.id).limit(limit).offset(offset))
        return [r.to_domain() for r in result.scalars().all()]

    async def count_active(self) -> int:
        stmt = select(func.count()).select_from(UserModel).where(UserModel.is_banned.is_(False))
        return (await self._session.execute(stmt)).scalar_one()

    async def exists(self, id: int) -> bool:
        return (await self._session.execute(select(UserModel.id).where(UserModel.id == id).exists().select())).scalar_one()

    async def create(self, **kwargs: object) -> User:
        orm = UserModel(**kwargs)
        self._session.add(orm)
        await self._session.flush()
        return orm.to_domain()

    async def update(self, id: int, **kwargs: object) -> User | None:
        orm = await self._session.get(UserModel, id)
        if not orm: return None
        for k, v in kwargs.items(): setattr(orm, k, v)
        await self._session.flush()
        return orm.to_domain()

    async def delete(self, id: int) -> bool:
        orm = await self._session.get(UserModel, id)
        if not orm: return False
        await self._session.delete(orm)
        await self._session.flush()
        return True
```

## 4. ORM-to-Domain
```python
class UserModel(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64))
    is_banned: Mapped[bool] = mapped_column(default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default="NOW()")

    def to_domain(self) -> User:
        return User(id=self.id, telegram_id=self.telegram_id,
                    username=self.username, is_banned=self.is_banned,
                    created_at=self.created_at)
```

## 5. Fake Repository for Testing
```python
class FakeUserRepository(AbstractUserRepository):
    def __init__(self) -> None:
        self._store: dict[int, User] = {}
        self._tg_index: dict[int, int] = {}
        self._next_id = 1

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        return self._store.get(self._tg_index.get(telegram_id, -1))

    async def get_or_create(self, telegram_id: int, username: str | None,
                            first_name: str | None) -> tuple[User, bool]:
        existing = await self.get_by_telegram_id(telegram_id)
        if existing: return existing, False
        user = User(id=self._next_id, telegram_id=telegram_id,
                    username=username, is_banned=False,
                    created_at=datetime.now(timezone.utc))
        self._store[self._next_id] = user
        self._tg_index[telegram_id] = self._next_id
        self._next_id += 1
        return user, True

    async def get_by_id(self, id: int) -> User | None: return self._store.get(id)
    async def get_all(self, *, limit=100, offset=0) -> list[User]:
        return sorted(self._store.values(), key=lambda u: u.id)[offset:offset+limit]
    async def exists(self, id: int) -> bool: return id in self._store
    async def count_active(self) -> int:
        return sum(1 for u in self._store.values() if not u.is_banned)
    async def create(self, **kw) -> User: ...
    async def update(self, id: int, **kw) -> User | None: ...
    async def delete(self, id: int) -> bool: ...

    def add_user(self, user: User) -> None:
        self._store[user.id] = user
        self._tg_index[user.telegram_id] = user.id
```
| Question | Answer |
|----------|--------|
| Who creates the session? | Unit of Work |
| Who flushes? | Repository (to get generated IDs) |
| Who commits/rolls back? | Unit of Work |
| Services depend on? | `AbstractUnitOfWork` |
| Tests inject? | `FakeUnitOfWork` with `FakeUserRepository` |