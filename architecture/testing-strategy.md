# Testing Strategy for Telegram Bots

> A practical testing pyramid: unit, integration, and E2E tests with aiogram.

---

## 1. The Testing Pyramid

```mermaid
pyramid
    title Testing Pyramid for Telegram Bots
    section "E2E Tests (10%)"
        MockedBot, full handler chains
    section "Integration Tests (30%)"
        DB, Redis, middleware chains, FSM
    section "Unit Tests (60%)"
        Domain models, use cases, services, filters
```

| Level | Count | Speed | What It Tests | Tools |
|-------|-------|-------|---------------|-------|
| Unit | Many | < 10ms | Domain logic, use cases with fakes | `pytest`, fakes |
| Integration | Moderate | 100ms-1s | DB, Redis, middleware, FSM | `pytest`, test DB, `pytest-asyncio` |
| E2E | Few | 1-5s | Full handler chain with Telegram API | `aiogram-tests`, `MockedBot` |

---

## 2. Project Test Structure

```
tests/
├── conftest.py              # Shared fixtures
├── unit/
│   ├── domain/
│   │   ├── test_user.py
│   │   └── test_order.py
│   ├── application/
│   │   ├── test_chat_use_case.py
│   │   └── test_create_order.py
│   └── presentation/
│       ├── test_filters.py
│       └── test_keyboards.py
├── integration/
│   ├── test_repositories.py
│   ├── test_middleware.py
│   ├── test_fsm_flows.py
│   └── test_llm_gateway.py
└── e2e/
    ├── test_command_handlers.py
    ├── test_callback_handlers.py
    └── test_fsm_e2e.py
```

---

## 3. Unit Tests: Domain Models

Domain models have no dependencies. Test them directly.

```python
# tests/unit/domain/test_user.py
import pytest
from datetime import datetime, timedelta
from src.domain.models import User

def test_user_subscription_active():
    user = User(
        telegram_id=123,
        subscription_ends_at=datetime.utcnow() + timedelta(days=30),
    )
    assert user.is_subscription_active is True

def test_user_subscription_expired():
    user = User(
        telegram_id=123,
        subscription_ends_at=datetime.utcnow() - timedelta(days=1),
    )
    assert user.is_subscription_active is False

def test_user_no_subscription():
    user = User(telegram_id=123)
    assert user.is_subscription_active is False

def test_display_name_with_username():
    user = User(telegram_id=123, username="john_doe")
    assert user.display_name == "@john_doe"

def test_display_name_without_username():
    user = User(telegram_id=123, first_name="John")
    assert user.display_name == "John"

def test_display_name_fallback():
    user = User(telegram_id=123)
    assert user.display_name == "123"

@pytest.mark.parametrize("tier,is_premium,sub_active,expected", [
    ("free", False, False, True),
    ("pro", False, True, True),
    ("pro", False, False, False),
    ("admin", True, False, True),
    ("admin", False, True, False),
])
def test_feature_access(tier, is_premium, sub_active, expected):
    user = User(
        telegram_id=123,
        is_premium=is_premium,
        subscription_ends_at=datetime.max if sub_active else None,
    )
    assert user.can_use_feature(tier) is expected
```

---

## 4. Unit Tests: Use Cases with Fakes

Use fakes (in-memory implementations) instead of mocks where possible.

```python
# tests/unit/application/test_chat_use_case.py
import pytest
from src.domain.models import User
from src.domain.exceptions import SubscriptionExpiredError

class FakeUserRepo:
    def __init__(self):
        self._users: dict[int, User] = {}

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        return self._users.get(telegram_id)

    async def save(self, user: User) -> None:
        self._users[user.telegram_id] = user

class FakeConversationRepo:
    def __init__(self):
        self.messages: list[dict] = []

    async def get_history(self, user_id: int, limit: int = 50) -> list[dict]:
        return self.messages[-limit:]

    async def add_message(self, user_id: int, role: str, content: str) -> None:
        self.messages.append({"role": role, "content": content})

class FakeLLMGateway:
    def __init__(self, response: str = "Hello!"):
        self.response = response
        self.call_count = 0
        self.last_messages: list = []

    async def complete(self, messages, **kwargs) -> str:
        self.call_count += 1
        self.last_messages = messages
        return self.response

@pytest.fixture
def chat_use_case():
    return ChatWithAIUseCase(
        user_repo=FakeUserRepo(),
        conversation_repo=FakeConversationRepo(),
        llm_gateway=FakeLLMGateway("Test response"),
        memory_strategy=SlidingWindowMemory(max_messages=10),
    )

@pytest.mark.asyncio
async def test_successful_chat(chat_use_case: ChatWithAIUseCase):
    # Setup: user with active subscription
    await chat_use_case.user_repo.save(
        User(telegram_id=999, subscription_ends_at=datetime.max)
    )

    result = await chat_use_case.execute(telegram_id=999, user_message="Hi!")

    assert result == "Test response"
    assert chat_use_case.llm_gateway.call_count == 1

@pytest.mark.asyncio
async def test_chat_without_subscription_raises(chat_use_case: ChatWithAIUseCase):
    # Setup: user without subscription
    await chat_use_case.user_repo.save(User(telegram_id=888))

    with pytest.raises(SubscriptionExpiredError):
        await chat_use_case.execute(telegram_id=888, user_message="Hi!")

@pytest.mark.asyncio
async def test_new_user_auto_created(chat_use_case: ChatWithAIUseCase):
    # No prior user
    result = await chat_use_case.execute(telegram_id=777, user_message="Hi!")

    # Should raise because new users don't have subscriptions
    # Unless business logic creates premium users by default
    with pytest.raises(SubscriptionExpiredError):
        await chat_use_case.execute(telegram_id=777, user_message="Hi!")
```

---

## 5. Integration Tests: Database

Test real DB operations against a test database.

```python
# tests/conftest.py
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

@pytest.fixture(scope="session")
def test_db_url():
    return "sqlite+aiosqlite:///test.db"

@pytest.fixture(scope="session")
async def engine(test_db_url):
    engine = create_async_engine(test_db_url, echo=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest.fixture
async def session(engine):
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        yield session
        await session.rollback()

# tests/integration/test_repositories.py
@pytest.mark.asyncio
async def test_create_and_retrieve_user(session: AsyncSession):
    repo = SqlAlchemyUserRepo(session)
    user = User(telegram_id=12345, username="test_user", first_name="Test")

    await repo.save(user)
    found = await repo.get_by_telegram_id(12345)

    assert found is not None
    assert found.username == "test_user"
    assert found.first_name == "Test"

@pytest.mark.asyncio
async def test_update_user(session: AsyncSession):
    repo = SqlAlchemyUserRepo(session)
    user = User(telegram_id=12345, username="old_name")
    await repo.save(user)

    user.username = "new_name"
    await repo.save(user)

    found = await repo.get_by_telegram_id(12345)
    assert found.username == "new_name"
```

---

## 6. Integration Tests: Middleware Chains

Test that middleware correctly modifies the `data` dict and handles errors.

```python
# tests/integration/test_middleware.py
from aiogram import BaseMiddleware, Router
from aiogram.types import Message

class SpyMiddleware(BaseMiddleware):
    def __init__(self):
        self.calls: list[str] = []

    async def __call__(self, handler, event, data):
        self.calls.append(f"before:{type(event).__name__}")
        result = await handler(event, data)
        self.calls.append(f"after:{type(event).__name__}")
        return result

@pytest.mark.asyncio
async def test_middleware_chain_execution():
    router = Router()
    spy = SpyMiddleware()
    router.message.middleware(spy)

    handler_calls = []

    @router.message(F.text == "test")
    async def test_handler(message: Message):
        handler_calls.append("handled")

    # Create a fake message and run through the router
    message = Message(
        message_id=1,
        date=datetime.utcnow(),
        chat=Chat(id=1, type="private"),
        from_user=User(id=1, is_bot=False, first_name="Test"),
        text="test",
    )

    await router.propagate_event("message", message, {})
    assert "handled" in handler_calls
    assert spy.calls == ["before:Message", "after:Message"]
```

---

## 7. E2E Tests: MockedBot

Test full handler chains with aiogram's testing utilities.

```python
# tests/e2e/test_command_handlers.py
from aiogram_tests import MockedBot
from aiogram_tests.handler import HandlerContext
from aiogram_tests.utils.dispatcher import get_dispatcher

@pytest.mark.asyncio
async def test_start_command_creates_user():
    # Setup dispatcher with real handlers
    dp = get_dispatcher()

    # Register the actual start handler
    dp.include_router(commands_router)

    # Mock dependencies
    fake_user_repo = FakeUserRepo()
    # ... inject via middleware or patch

    bot = MockedBot(message=Message(
        message_id=1,
        date=datetime.utcnow(),
        chat=Chat(id=1, type="private"),
        from_user=User(id=999, is_bot=False, first_name="John", username="john"),
        text="/start",
        entities=[MessageEntity(type="bot_command", offset=0, length=6)],
    ))

    handler_context = HandlerContext(bot=bot)

    # Run through dispatcher
    results = await handler_context.run_handler(dp, message=bot.message)

    # Assert bot sent a welcome message
    assert results[0].text == "Welcome, @john!"
    assert results[0].reply_markup is not None
```

### E2E Test: FSM Flow

```python
@pytest.mark.asyncio
async def test_order_fsm_flow():
    dp = Dispatcher()
    dp.include_router(order_router)

    # Step 1: /order command
    msg_start = make_message("/order", command=True)
    results = await run_handler(dp, msg_start)
    assert "What would you like to order?" in results[0].text

    # Step 2: Item name
    msg_item = make_message("Pizza")
    results = await run_handler(dp, msg_item, state={"order": "selecting_item"})
    assert "quantity" in results[0].text.lower()

    # Step 3: Quantity
    msg_qty = make_message("2")
    results = await run_handler(dp, msg_qty, state={"order": "entering_quantity"})
    assert "address" in results[0].text.lower()

    # Step 4: Cancel
    msg_cancel = make_message("/cancel", command=True)
    results = await run_handler(dp, msg_cancel, state={"order": "entering_address"})
    assert "cancelled" in results[0].text.lower()
```

---

## 8. Test Fixtures

```python
# tests/conftest.py
import pytest
from datetime import datetime

def make_message(
    text: str,
    user_id: int = 1,
    chat_id: int = 1,
    command: bool = False,
    **kwargs,
) -> Message:
    """Factory fixture for creating test messages."""
    entities = []
    if command:
        entities.append(MessageEntity(
            type="bot_command", offset=0, length=len(text)
        ))
    return Message(
        message_id=1,
        date=datetime.utcnow(),
        chat=Chat(id=chat_id, type="private"),
        from_user=User(id=user_id, is_bot=False, first_name="Test"),
        text=text,
        entities=entities,
        **kwargs,
    )

def make_callback_query(
    callback_data: str,
    user_id: int = 1,
    message_text: str = "original",
) -> CallbackQuery:
    """Factory fixture for creating test callback queries."""
    return CallbackQuery(
        id="test_cb_1",
        from_user=User(id=user_id, is_bot=False, first_name="Test"),
        message=Message(
            message_id=1,
            date=datetime.utcnow(),
            chat=Chat(id=1, type="private"),
            from_user=User(id=0, is_bot=True, first_name="Bot"),
            text=message_text,
        ),
        data=callback_data,
    )

@pytest.fixture
def active_user() -> User:
    return User(
        telegram_id=123,
        username="active_user",
        first_name="Active",
        subscription_ends_at=datetime.max,
    )
```

---

## 9. Coverage Targets

| Layer | Target | Rationale |
|-------|--------|-----------|
| Domain models | 95%+ | Pure logic, easy to test, critical for correctness |
| Use cases | 90%+ | Core business logic, tested with fakes |
| Repositories | 80%+ | SQL correctness, tested with real DB |
| Middleware | 80%+ | Cross-cutting concerns, tested in isolation |
| Handlers | 70%+ | Thin delegation, E2E tests cover the chain |
| Filters | 90%+ | Small, pure logic, easy to test |

### Running Tests

```bash
# All tests
pytest

# By level
pytest tests/unit/
pytest tests/integration/
pytest tests/e2e/

# With coverage
pytest --cov=src --cov-report=html --cov-fail-under=80

# Specific test file
pytest tests/unit/domain/test_user.py -v
```

### pytest.ini

```ini
[pytest]
asyncio_mode = auto
testpaths = tests
addopts = -v --tb=short
markers =
    slow: marks tests as slow (deselect with '-m "not slow"')
    integration: marks integration tests
    e2e: marks end-to-end tests
filterwarnings =
    ignore::DeprecationWarning
```

---

## 10. CI Integration

```yaml
# .github/workflows/test.yml
name: Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16
        env:
          POSTGRES_DB: testdb
          POSTGRES_USER: test
          POSTGRES_PASSWORD: test
        ports: ["5432:5432"]
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
      redis:
        image: redis:7
        ports: ["6379:6379"]

    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install dependencies
        run: pip install -e ".[dev,test]"

      - name: Run unit tests
        run: pytest tests/unit/ --cov=src/domain --cov=src/application --cov-report=term-missing
        env:
          POSTGRES_HOST: localhost
          REDIS_HOST: localhost

      - name: Run integration tests
        run: pytest tests/integration/ --cov=src/infrastructure --cov-report=term-missing
        env:
          POSTGRES_HOST: localhost
          POSTGRES_DB: testdb
          POSTGRES_USER: test
          POSTGRES_PASSWORD: test
          REDIS_HOST: localhost

      - name: Run E2E tests
        run: pytest tests/e2e/

      - name: Check coverage threshold
        run: pytest --cov=src --cov-fail-under=80 --cov-report=xml
```