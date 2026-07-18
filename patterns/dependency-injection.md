# Dependency Injection with Dishka — telegram-ai-master

Dishka manages object creation and lifecycle. Handlers declare dependencies; Dishka provides them.

| Concern | Manual | Dishka |
|---------|--------|--------|
| Object creation | Scattered `__init__` calls | Centralized providers |
| Lifecycle | Manual `close()` | Scope-based auto-cleanup |
| Testing | Monkey-patch constructors | Swap provider, zero code changes |

## 1. Scope Map

| Scope | Lifetime | Use For |
|-------|----------|---------|
| `APP` | Entire bot lifetime | Settings, DB engine, Redis pool, LLM client |
| `REQUEST` | One aiogram update | Unit of Work, per-request services |

## 2. Provider Setup

```python
# src/dishka/providers.py
from dishka import Provider, Scope, provide
from redis.asyncio import Redis
from src.core.config import Settings
from src.domain.unit_of_work import AbstractUnitOfWork
from src.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from src.infrastructure.llm.base import LLMProvider
from src.infrastructure.llm.openai_provider import OpenAILLMProvider


class CoreProvider(Provider):
    @provide(scope=Scope.APP)
    def get_settings(self) -> Settings:
        return Settings()

    @provide(scope=Scope.APP)
    def get_redis(self, settings: Settings) -> Redis:
        return Redis.from_url(settings.redis_url, decode_responses=True)


class DatabaseProvider(Provider):
    @provide(scope=Scope.APP)
    async def get_engine(self, settings: Settings) -> AsyncEngine:
        return create_async_engine(settings.database_url, pool_size=10, max_overflow=20)

    @provide(scope=Scope.APP)
    def get_session_factory(self, engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
        return async_sessionmaker(engine, expire_on_commit=False)

    @provide(scope=Scope.REQUEST)
    async def get_uow(self, factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AbstractUnitOfWork]:
        uow = SqlAlchemyUnitOfWork(factory)
        async with uow:
            yield uow


class LLMProviderDishka(Provider):
    @provide(scope=Scope.APP)
    def get_llm(self, settings: Settings) -> LLMProvider:
        return OpenAILLMProvider(api_key=settings.openai_api_key, model=settings.default_model)


class ServiceProvider(Provider):
    @provide(scope=Scope.REQUEST)
    def get_user_service(self) -> UserService: return UserService()

    @provide(scope=Scope.REQUEST)
    def get_chat_service(self) -> ChatService: return ChatService()
```

## 3. Wiring aiogram Routers

```python
# src/bot/setup.py
from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from dishka import make_async_container
from dishka.integrations.aiogram import setup_dishka

def create_bot() -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    container = make_async_container(
        CoreProvider(), DatabaseProvider(), LLMProviderDishka(), ServiceProvider())
    setup_dishka(container=container, router=dp)

    from src.features.onboarding.onboarding_router import router as onboarding_router
    from src.features.chat.chat_router import router as chat_router
    dp.include_router(onboarding_router)
    dp.include_router(chat_router)
    return dp
```

## 4. Handler Injection

```python
# src/features/chat/chat_router.py
from dishka import FromDishka

router = Router()

@router.message(Command("history"))
async def on_history(message: types.Message, chat_service: FromDishka[ChatService]) -> None:
    view = await chat_service.get_history_view(message.from_user.id)
    await message.answer(text=view.text, reply_markup=view.markup)

@router.callback_query(PageCallback.filter())
async def on_page(callback: types.CallbackQuery, callback_data: PageCallback,
                  chat_service: FromDishka[ChatService]) -> None:
    await callback.answer()
    view = await chat_service.get_history_page(callback.from_user.id, callback_data.page)
    if view is None:
        await callback.answer("Not found", show_alert=True)
        return
    await callback.message.edit_text(text=view.text, reply_markup=view.markup)
```

## 5. Test Overrides

```python
# src/tests/conftest.py
import pytest
from dishka import make_async_container, Provider, Scope, provide

class FakeDBProvider(Provider):
    @provide(scope=Scope.REQUEST)
    async def get_uow(self) -> AsyncIterator[AbstractUnitOfWork]:
        uow = FakeUnitOfWork()
        async with uow:
            yield uow

@pytest.fixture
def container() -> AsyncGenerator:
    c = make_async_container(FakeDBProvider(), ServiceProvider())
    yield c
    await c.close()

async def test_register_new_user(container) -> None:
    async with container() as req:
        uow = await req.get(AbstractUnitOfWork)
        user, created = await UserService().register(12345, "test", "Test", uow)
        assert created is True
        assert uow.committed is True
```

## Dependency Graph

```
Handler → Service → AbstractUoW → repos (shared session)
                     ↕ LLMProvider, Redis
Configuration (Settings) → APP scope singletons
```

| Dependency | Scope | Tested With |
|-----------|-------|-------------|
| `Settings` | APP | Real config with `.env.test` |
| `Redis` | APP | `FakeRedis` or `redislite` |
| `LLMProvider` | APP | Mock returning canned responses |
| `AbstractUnitOfWork` | REQUEST | `FakeUnitOfWork` |
| `UserService` | REQUEST | Real service, fake UoW |