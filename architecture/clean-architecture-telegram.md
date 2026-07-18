# Clean Architecture for Telegram Bots

> Adapting Clean Architecture principles to the unique constraints of Telegram bot development.

---

## 1. The Problem with Typical Bot Code

Most Telegram bots start as a single file and grow into an unmaintainable mess:

```python
# ❌ Anti-pattern: Everything in one handler
@router.message(Command("order"))
async def order_handler(message: Message, state: FSMContext, session: AsyncSession):
    user = await session.execute(select(User).where(User.id == message.from_user.id))
    # Business logic mixed with framework code
    # DB queries mixed with Telegram API calls
    # No testability
    # No reuse across platforms
```

Clean Architecture separates concerns while respecting the realities of the Telegram platform.

---

## 2. Layer Architecture

```mermaid
flowchart TB
    subgraph "Frameworks & Drivers"
        TG[aiogram Handlers]
        DB[SQLAlchemy / Prisma]
        LLM[LLM Provider]
        REDIS[Redis]
    end

    subgraph "Interface Adapters"
        REPO[Repositories]
        SVC[Services]
        GATE[Gateways]
    end

    subgraph "Application / Use Cases"
        UC1[CreateOrderUseCase]
        UC2[GetUserProfileUseCase]
        UC3[ChatWithAIUseCase]
    end

    subgraph "Domain"
        ENT[Entities / Models]
        VO[Value Objects]
        ERR[Domain Exceptions]
    end

    TG --> UC1
    TG --> UC2
    TG --> UC3
    UC1 --> ENT
    UC2 --> ENT
    UC3 --> ENT
    UC1 --> REPO
    UC1 --> SVC
    UC3 --> GATE
    REPO --> DB
    GATE --> LLM
    SVC --> REDIS
```

### Dependency Rule

**Dependencies point inward.** Inner layers know nothing about outer layers.

| Layer | Knows About | Uses |
|-------|------------|------|
| Domain | Nothing external | Python builtins only |
| Use Cases | Domain entities | Entity methods, domain exceptions |
| Services/Repositories | Use cases + Domain | Session, provider protocols |
| Handlers (aiogram) | Use cases + Services | `Bot`, `Message`, `FSMContext` |

---

## 3. Project Structure

```
src/
├── domain/                  # Pure Python, no framework imports
│   ├── models/
│   │   ├── user.py
│   │   ├── conversation.py
│   │   └── order.py
│   ├── value_objects/
│   │   └── telegram_id.py
│   ├── exceptions.py
│   └── interfaces.py        # Abstract protocols (ports)
├── application/             # Use cases + service interfaces
│   ├── use_cases/
│   │   ├── create_order.py
│   │   ├── chat_with_ai.py
│   │   └── get_user_profile.py
│   └── dto.py               # Request/Response data transfer objects
├── infrastructure/          # Concrete implementations
│   ├── persistence/
│   │   ├── models.py        # SQLAlchemy ORM models
│   │   ├── repositories.py  # Repository implementations
│   │   └── session.py
│   ├── llm/
│   │   ├── providers.py
│   │   └── prompt_manager.py
│   └── cache/
│       └── redis_cache.py
├── presentation/            # aiogram handlers (framework layer)
│   ├── handlers/
│   │   ├── commands.py
│   │   ├── callbacks.py
│   │   └── fsm_flows/
│   ├── middleware/
│   │   ├── db_session.py
│   │   └── user_resolver.py
│   ├── filters.py
│   └── keyboards.py
└── bot.py                   # Dispatcher assembly + startup
```

---

## 4. Domain Layer

### Entities (Rich Domain Models)

```python
# src/domain/models/user.py
from dataclasses import dataclass, field
from datetime import datetime

@dataclass
class User:
    telegram_id: int
    username: str | None = None
    first_name: str = ""
    last_name: str | None = None
    language: str = "en"
    is_premium: bool = False
    subscription_ends_at: datetime | None = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_active_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def is_subscription_active(self) -> bool:
        if not self.subscription_ends_at:
            return False
        return datetime.utcnow() < self.subscription_ends_at

    @property
    def display_name(self) -> str:
        if self.username:
            return f"@{self.username}"
        return self.first_name or str(self.telegram_id)

    def can_use_feature(self, feature_tier: str) -> bool:
        tier_access = {"free": True, "pro": self.is_subscription_active, "admin": self.is_premium}
        return tier_access.get(feature_tier, False)
```

### Domain Exceptions

```python
# src/domain/exceptions.py
class DomainError(Exception):
    """Base for all domain errors."""
    def __init__(self, message: str, code: str):
        self.message = message
        self.code = code
        super().__init__(message)

class UserNotFoundError(DomainError):
    def __init__(self, telegram_id: int):
        super().__init__(f"User {telegram_id} not found", "USER_NOT_FOUND")

class SubscriptionExpiredError(DomainError):
    def __init__(self, user_id: int):
        super().__init__(f"Subscription expired for user {user_id}", "SUBSCRIPTION_EXPIRED")

class RateLimitExceededError(DomainError):
    def __init__(self, retry_after: int):
        super().__init__(f"Rate limit exceeded. Retry after {retry_after}s", "RATE_LIMITED")
        self.retry_after = retry_after

class InsufficientTokensError(DomainError):
    def __init__(self, required: int, available: int):
        super().__init__(
            f"Need {required} tokens, have {available}", "INSUFFICIENT_TOKENS"
        )
```

### Interface Protocols (Ports)

```python
# src/domain/interfaces.py
from typing import Protocol, AsyncIterator

class UserRepository(Protocol):
    async def get_by_telegram_id(self, telegram_id: int) -> User | None: ...
    async def save(self, user: User) -> None: ...
    async def get_active_subscribers(self) -> list[User]: ...

class ConversationRepository(Protocol):
    async def get_history(self, user_id: int, limit: int = 50) -> list[dict]: ...
    async def add_message(self, user_id: int, role: str, content: str) -> None: ...
    async def get_summary(self, user_id: int) -> str | None: ...
    async def save_summary(self, user_id: int, summary: str) -> None: ...

class LLMGateway(Protocol):
    async def complete(self, messages: list, **kwargs) -> str: ...
    async def stream(self, messages: list, **kwargs) -> AsyncIterator[str]: ...
```

---

## 5. Application Layer (Use Cases)

```python
# src/application/use_cases/chat_with_ai.py
from src.domain.interfaces import LLMGateway, ConversationRepository, UserRepository
from src.domain.models import User
from src.domain.exceptions import SubscriptionExpiredError, InsufficientTokensError

class ChatWithAIUseCase:
    def __init__(
        self,
        user_repo: UserRepository,
        conversation_repo: ConversationRepository,
        llm_gateway: LLMGateway,
        memory_strategy: MemoryStrategy,
    ):
        self.user_repo = user_repo
        self.conversation_repo = conversation_repo
        self.llm_gateway = llm_gateway
        self.memory = memory_strategy

    async def execute(self, telegram_id: int, user_message: str) -> str:
        # 1. Load user (domain concern)
        user = await self.user_repo.get_by_telegram_id(telegram_id)
        if not user:
            user = User(telegram_id=telegram_id)
            await self.user_repo.save(user)

        # 2. Business rule: subscription check
        if not user.can_use_feature("pro"):
            raise SubscriptionExpiredError(telegram_id)

        # 3. Load conversation memory
        history = await self.conversation_repo.get_history(telegram_id)
        summary = await self.conversation_repo.get_summary(telegram_id)

        # 4. Build prompt with memory strategy
        messages = self.memory.build_messages(
            system_prompt="You are a helpful AI assistant.",
            history=history,
            user_message=user_message,
            summary=summary,
        )

        # 5. Call LLM (via gateway)
        response = await self.llm_gateway.complete(messages)

        # 6. Persist conversation
        await self.conversation_repo.add_message(telegram_id, "user", user_message)
        await self.conversation_repo.add_message(telegram_id, "assistant", response)

        return response
```

---

## 6. Handler Layer (aiogram)

Handlers are thin. They delegate to use cases.

```python
# src/presentation/handlers/commands.py
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message

router = Router()

@router.message(CommandStart())
async def cmd_start(message: Message, user_repo: UserRepository):
    """Handler only deals with Telegram presentation."""
    user = await user_repo.get_by_telegram_id(message.from_user.id)
    if not user:
        user = User(telegram_id=message.from_user.id, first_name=message.from_user.first_name)
        await user_repo.save(user)

    keyboard = get_main_menu_keyboard(user)
    await message.answer(
        f"Welcome, {user.display_name}! 👋",
        reply_markup=keyboard,
    )

@router.message(F.text)
async def handle_text(
    message: Message,
    chat_use_case: ChatWithAIUseCase,
    streaming_client: TelegramStreamingClient,
):
    """Thin handler: delegate to use case, present result."""
    try:
        stream = await chat_use_case.execute_stream(
            telegram_id=message.from_user.id,
            user_message=message.text,
        )
        await streaming_client.stream_to_chat(
            chat_id=message.chat.id,
            message_stream=stream,
        )
    except SubscriptionExpiredError:
        await message.answer("⏰ Your subscription has expired. Use /premium to renew.")
    except RateLimitExceededError as e:
        await message.answer(f"⏳ Please wait {e.retry_after} seconds before your next message.")
```

---

## 7. Dependency Injection

Wire dependencies at the composition root (bot startup).

```python
# src/bot.py
from aiogram import Dispatcher, Bot
from src.infrastructure.persistence.session import async_session_factory
from src.infrastructure.persistence.repositories import SqlAlchemyUserRepo, SqlAlchemyConversationRepo
from src.infrastructure.llm.providers import OpenAIProvider
from src.infrastructure.cache.redis_cache import RedisCache
from src.application.use_cases.chat_with_ai import ChatWithAIUseCase
from src.presentation.middleware.db_session import DbSessionMiddleware

async def create_dispatcher() -> Dispatcher:
    dp = Dispatcher()

    # Infrastructure (concrete implementations)
    llm_provider = OpenAIProvider(api_key=settings.OPENAI_API_KEY)
    redis_cache = RedisCache(redis_url=settings.REDIS_URL)

    # Repositories (bound to session in middleware)
    def make_user_repo(session) -> UserRepository:
        return SqlAlchemyUserRepo(session)

    def make_conversation_repo(session) -> ConversationRepository:
        return SqlAlchemyConversationRepo(session)

    # Use cases
    chat_use_case = ChatWithAIUseCase(
        user_repo=None,  # Resolved per-request via middleware
        conversation_repo=None,
        llm_gateway=llm_provider,
        memory_strategy=SlidingWindowMemory(max_messages=20),
    )

    # Middleware provides session → use case gets repos
    async def use_case_middleware(handler, event, data):
        session = data["session"]
        chat_use_case.user_repo = SqlAlchemyUserRepo(session)
        chat_use_case.conversation_repo = SqlAlchemyConversationRepo(session)
        data["chat_use_case"] = chat_use_case
        return await handler(event, data)

    dp.message.middleware(DbSessionMiddleware(async_session_factory))
    dp.message.middleware(use_case_middleware)

    # Register handlers
    from src.presentation.handlers import commands, callbacks
    dp.include_router(commands.router)
    dp.include_router(callbacks.router)

    return dp
```

---

## 8. Practical Tradeoffs

| Tradeoff | Benefit | Cost |
|----------|---------|------|
| Full Clean Architecture | Maximum testability, platform-agnostic | More files, more boilerplate |
| Use cases for every command | Clear business logic | Overkill for `/help` |
| Domain models vs dataclass | Rich behavior, invariants | More code than simple dicts |
| Repository pattern | Swappable persistence | Extra abstraction layer |
| Dependency injection | Testable, configurable | More complex startup |

### Recommended Approach: Pragmatic Clean Architecture

```
Use full layers for:
  ✅ AI chat features (complex business logic, LLM + memory + DB)
  ✅ Payment flows (critical, needs testing)
  ✅ Multi-tenant operations

Skip layers for:
  ⏭️ Static commands (/help, /start, /about)
  ⏭️ Simple callback data handlers
  ⏭️ Admin utility commands
```

---

## 9. Testing the Layers

| Layer | Test With | Mock? |
|-------|-----------|-------|
| Domain models | `pytest`, plain assertions | No mocks needed |
| Use cases | `pytest`, `pytest-asyncio` | Mock repositories + gateways |
| Repositories | `pytest`, test DB or SQLite | Mock DB session |
| Handlers | `pytest-aiogram` or unit test use case calls | Mock use cases |
| End-to-end | `aiogram-tests` (MockedBot) | Mock Telegram API |

```python
# Test a use case with fakes (no mocks)
class FakeUserRepo:
    def __init__(self):
        self._users: dict[int, User] = {}

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        return self._users.get(telegram_id)

    async def save(self, user: User) -> None:
        self._users[user.telegram_id] = user

class FakeLLMGateway:
    async def complete(self, messages, **kwargs) -> str:
        return "This is a fake AI response."

async def test_chat_use_case():
    user_repo = FakeUserRepo()
    await user_repo.save(User(telegram_id=123, is_premium=True, subscription_ends_at=datetime.max))

    use_case = ChatWithAIUseCase(
        user_repo=user_repo,
        conversation_repo=FakeConversationRepo(),
        llm_gateway=FakeLLMGateway(),
        memory_strategy=SlidingWindowMemory(),
    )

    result = await use_case.execute(telegram_id=123, user_message="Hello!")
    assert result == "This is a fake AI response."
```