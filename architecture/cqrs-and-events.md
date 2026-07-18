# CQRS and Event-Driven Patterns for Telegram Bots

> When CQRS makes sense for bots, command/query separation, event-driven patterns, and the transactional outbox.

---

## 1. Does CQRS Make Sense for Telegram Bots?

| Scenario | CQRS? | Reason |
|----------|-------|--------|
| Simple echo bot | ❌ No | Read and write models are identical |
| Chatbot with conversation history | ⚠️ Maybe | Writes (save messages) differ from reads (build context) |
| SaaS bot with analytics | ✅ Yes | Admin queries need aggregated views, user commands are writes |
| Bot with complex business rules | ✅ Yes | Commands validate + mutate, queries are optimized reads |
| High-read, low-write bots | ✅ Yes | Cache query side, keep command side simple |

### The Value Proposition

CQRS separates **command** (write) and **query** (read) paths so each can be optimized independently:

- Commands: Validate business rules, mutate state, publish events
- Queries: Read from optimized projections, no business logic

```mermaid
flowchart LR
    subgraph "Command Side"
        CMD[Command] --> CH[Command Handler]
        CH --> DOMAIN[Domain Logic]
        DOMAIN --> DB[(Write DB)]
        DOMAIN --> EB[Event Bus]
    end

    subgraph "Event Side"
        EB --> EH[Event Handlers]
        EH --> PROJ[Projections]
        PROJ --> RDB[(Read DB / Cache)]
    end

    subgraph "Query Side"
        QRY[Query] --> QH[Query Handler]
        QH --> RDB
        RDB --> RES[Result]
    end
```

---

## 2. Command Side: Writing Data

### Command Definition

```python
from dataclasses import dataclass
from datetime import datetime

@dataclass(frozen=True)
class SendMessageCommand:
    chat_id: int
    user_id: int
    text: str
    reply_to_message_id: int | None = None

@dataclass(frozen=True)
class CreateSubscriptionCommand:
    user_id: int
    plan: str  # "pro", "enterprise"
    duration_days: int = 30

@dataclass(frozen=True)
class RecordAnalyticsCommand:
    user_id: int
    event_type: str  # "message_sent", "command_used", "feature_accessed"
    metadata: dict | None = None
```

### Command Handler

```python
class CreateSubscriptionHandler:
    """Command handler: validates rules, mutates state, publishes event."""

    def __init__(self, user_repo: UserRepository, event_bus: EventBus):
        self.user_repo = user_repo
        self.event_bus = event_bus

    async def handle(self, cmd: CreateSubscriptionCommand) -> str:
        # 1. Load aggregate
        user = await self.user_repo.get_by_telegram_id(cmd.user_id)
        if not user:
            raise UserNotFoundError(cmd.user_id)

        # 2. Business validation
        if user.is_subscription_active:
            raise SubscriptionAlreadyActiveError(cmd.user_id)

        if cmd.plan not in ("pro", "enterprise"):
            raise InvalidPlanError(cmd.plan)

        # 3. Mutate state
        user.subscription_ends_at = datetime.utcnow() + timedelta(days=cmd.duration_days)
        user.plan = cmd.plan
        await self.user_repo.save(user)

        # 4. Publish domain event
        await self.event_bus.publish(SubscriptionCreatedEvent(
            user_id=user.telegram_id,
            plan=cmd.plan,
            ends_at=user.subscription_ends_at,
            timestamp=datetime.utcnow(),
        ))

        return user.telegram_id
```

---

## 3. Query Side: Reading Data

### Query Definition

```python
@dataclass(frozen=True)
class GetUserProfileQuery:
    telegram_id: int

@dataclass(frozen=True)
class GetChatAnalyticsQuery:
    chat_id: int | None = None
    period: str = "week"  # "day", "week", "month"

@dataclass(frozen=True)
class GetLeaderboardQuery:
    limit: int = 10
```

### Query Handler with Optimized Read Model

```python
@dataclass
class UserProfileView:
    telegram_id: int
    username: str | None
    display_name: str
    plan: str
    is_active: bool
    message_count: int
    joined_at: datetime

class GetUserProfileHandler:
    """Query handler: reads from optimized read model / cache."""

    def __init__(self, read_session: AsyncSession, cache: Redis):
        self.session = read_session
        self.cache = cache

    async def handle(self, query: GetUserProfileQuery) -> UserProfileView:
        # Try cache first
        cache_key = f"profile:{query.telegram_id}"
        cached = await self.cache.get(cache_key)
        if cached:
            return UserProfileView(**json.loads(cached))

        # Fall back to read DB (could be a materialized view)
        result = await self.session.execute(
            text("""
                SELECT u.telegram_id, u.username, u.first_name,
                       u.plan, u.subscription_ends_at > NOW() as is_active,
                       COUNT(m.id) as message_count, u.created_at as joined_at
                FROM users u
                LEFT JOIN messages m ON m.user_id = u.telegram_id
                WHERE u.telegram_id = :tid
                GROUP BY u.telegram_id
            """),
            {"tid": query.telegram_id},
        )
        row = result.mappings().first()
        if not row:
            raise UserNotFoundError(query.telegram_id)

        profile = UserProfileView(
            telegram_id=row["telegram_id"],
            username=row["username"],
            display_name=row["first_name"] or str(row["telegram_id"]),
            plan=row["plan"],
            is_active=row["is_active"],
            message_count=row["message_count"],
            joined_at=row["joined_at"],
        )

        # Cache for 5 minutes
        await self.cache.setex(cache_key, 300, profile.__dict__)

        return profile
```

---

## 4. Domain Events

### Event Definitions

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class DomainEvent:
    timestamp: datetime
    event_type: str

@dataclass(frozen=True)
class UserRegisteredEvent(DomainEvent):
    telegram_id: int
    username: str | None

@dataclass(frozen=True)
class MessageSentEvent(DomainEvent):
    user_id: int
    chat_id: int
    message_length: int
    is_command: bool

@dataclass(frozen=True)
class SubscriptionCreatedEvent(DomainEvent):
    user_id: int
    plan: str
    ends_at: datetime

@dataclass(frozen=True)
class SubscriptionExpiredEvent(DomainEvent):
    user_id: int
    plan: str
```

### Event Bus

```python
class EventBus:
    """In-process event bus with async handlers."""

    def __init__(self):
        self._handlers: dict[str, list[Callable]] = {}

    def subscribe(self, event_type: str, handler: Callable):
        self._handlers.setdefault(event_type, []).append(handler)

    async def publish(self, event: DomainEvent):
        handlers = self._handlers.get(event.event_type, [])
        tasks = [handler(event) for handler in handlers]
        # Fire and forget — don't block the command handler
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.error(f"Event handler failed: {result}", exc_info=result)
```

### Event Handlers (Projections)

```python
class AnalyticsProjection:
    """Updates analytics read model when events arrive."""

    def __init__(self, analytics_repo: AnalyticsRepository):
        self.repo = analytics_repo

    async def handle_message_sent(self, event: MessageSentEvent):
        await self.repo.increment_message_count(
            user_id=event.user_id,
            chat_id=event.chat_id,
            is_command=event.is_command,
        )

    async def handle_subscription_created(self, event: SubscriptionCreatedEvent):
        await self.repo.update_subscription_stats(
            user_id=event.user_id,
            plan=event.plan,
        )

# Wire it up
event_bus = EventBus()
analytics = AnalyticsProjection(analytics_repo)
event_bus.subscribe("message_sent", analytics.handle_message_sent)
event_bus.subscribe("subscription_created", analytics.handle_subscription_created)
```

---

## 5. Transactional Outbox Pattern

**Problem**: Publishing events and writing to DB in the same transaction is not reliable with separate systems. If the DB commit succeeds but event publishing fails, events are lost.

**Solution**: Write events to an `outbox` table in the same DB transaction, then a background worker publishes them.

```mermaid
sequenceDiagram
    participant CH as Command Handler
    participant DB as Database
    participant OB as Outbox Table
    participant W as Outbox Worker
    participant EB as Event Bus

    CH->>DB: BEGIN TRANSACTION
    CH->>DB: Write business data
    CH->>OB: INSERT event into outbox
    CH->>DB: COMMIT
    W->>OB: SELECT unpublished events
    W->>EB: Publish event
    W->>OB: Mark event as published
```

### Outbox Table Schema

```sql
CREATE TABLE outbox_events (
    id          BIGSERIAL PRIMARY KEY,
    event_type  VARCHAR(100) NOT NULL,
    payload     JSONB NOT NULL,
    created_at  TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    published   BOOLEAN DEFAULT FALSE,
    published_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX idx_outbox_unpublished ON outbox_events (published, created_at)
WHERE published = FALSE;
```

### Outbox Writer (in Command Handler)

```python
class OutboxEventWriter:
    """Writes events to the outbox table within the same DB transaction."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def write(self, event: DomainEvent):
        self.session.add(OutboxEvent(
            event_type=event.event_type,
            payload=json.dumps(asdict(event)),
        ))

# In command handler:
async def handle(self, cmd: CreateSubscriptionCommand):
    # ... business logic ...
    await self.user_repo.save(user)

    # Write event to outbox (same transaction, same session)
    event = SubscriptionCreatedEvent(
        timestamp=datetime.utcnow(),
        user_id=user.telegram_id,
        plan=cmd.plan,
        ends_at=user.subscription_ends_at,
    )
    await self.outbox_writer.write(event)
    # Event is committed with the business data
```

### Outbox Worker (Background Process)

```python
class OutboxWorker:
    """Polls the outbox table and publishes events to the event bus."""

    def __init__(self, session_factory, event_bus: EventBus, poll_interval: float = 1.0):
        self.session_factory = session_factory
        self.event_bus = event_bus
        self.poll_interval = poll_interval

    async def run(self):
        while True:
            try:
                await self._process_batch()
            except Exception as e:
                logger.error(f"Outbox worker error: {e}")
            await asyncio.sleep(self.poll_interval)

    async def _process_batch(self):
        async with self.session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT id, event_type, payload
                    FROM outbox_events
                    WHERE published = FALSE
                    ORDER BY created_at
                    LIMIT 100
                    FOR UPDATE SKIP LOCKED
                """)
            )
            events = result.mappings().all()

            for row in events:
                event = self._deserialize(row["event_type"], row["payload"])
                try:
                    await self.event_bus.publish(event)
                    await session.execute(
                        text("UPDATE outbox_events SET published = TRUE, published_at = NOW() WHERE id = :id"),
                        {"id": row["id"]},
                    )
                    await session.commit()
                except Exception:
                    await session.rollback()
                    raise

    def _deserialize(self, event_type: str, payload: str) -> DomainEvent:
        event_classes = {
            "user_registered": UserRegisteredEvent,
            "message_sent": MessageSentEvent,
            "subscription_created": SubscriptionCreatedEvent,
        }
        cls = event_classes.get(event_type)
        if not cls:
            raise ValueError(f"Unknown event type: {event_type}")
        return cls(**json.loads(payload))
```

---

## 6. Putting It Together: Chat Handler Example

```python
# The handler calls a command, which writes to DB + outbox atomically
@router.message(F.text)
async def handle_text(
    message: Message,
    command_bus: CommandBus,
    query_bus: QueryBus,
):
    # Command: Record the message
    await command_bus.dispatch(RecordMessageCommand(
        user_id=message.from_user.id,
        chat_id=message.chat.id,
        text=message.text,
        is_command=message.text.startswith("/"),
    ))

    # Query: Get user context (from read model)
    profile = await query_bus.dispatch(GetUserProfileQuery(
        telegram_id=message.from_user.id
    ))

    # Use profile data for AI response
    system_prompt = f"User: {profile.display_name}, Plan: {profile.plan}"
    # ... call LLM ...
```

### Command Bus Implementation

```python
class CommandBus:
    def __init__(self):
        self._handlers: dict[type, Callable] = {}

    def register(self, command_type: type, handler: Callable):
        self._handlers[command_type] = handler

    async def dispatch(self, command):
        handler = self._handlers.get(type(command))
        if not handler:
            raise UnregisteredCommandError(type(command).__name__)
        return await handler.handle(command)

class QueryBus:
    def __init__(self):
        self._handlers: dict[type, Callable] = {}

    def register(self, query_type: type, handler: Callable):
        self._handlers[query_type] = handler

    async def dispatch(self, query):
        handler = self._handlers.get(type(query))
        if not handler:
            raise UnregisteredQueryError(type(query).__name__)
        return await handler.handle(query)
```

---

## 7. When NOT to Use CQRS

| Situation | Better Approach |
|-----------|----------------|
| Simple CRUD bot (< 5 entity types) | Direct repository pattern |
| Low traffic (< 100 messages/day) | Single read/write model |
| No analytics or reporting | Commands and queries use same repo |
| Solo developer, tight deadline | Start simple, refactor later |
| Bot has no complex business rules | Use case pattern without CQRS |

### Migration Path

```
Start: Handler → Repository → DB
         ↓ (complexity grows)
Add: Handler → UseCase → Repository → DB
         ↓ (read patterns diverge from writes)
Add: Handler → CommandBus → CommandHandler → WriteDB
      Handler → QueryBus → QueryHandler → ReadDB
         ↓ (need reliable event publishing)
Add: Transactional Outbox + Event Handlers
```

---

## 8. CQRS Checklist

- [ ] Separate command and query models (different classes/DTOs)
- [ ] Command handlers validate business rules before mutating state
- [ ] Domain events published after state changes
- [ ] Event handlers update read models/projections
- [ ] Outbox table for atomic event publishing
- [ ] Outbox worker runs as background task (not blocking handlers)
- [ ] Read models optimized for query patterns (materialized views, cached aggregates)
- [ ] Query handlers never mutate state
- [ ] Command handlers never return query data
- [ ] Event handlers are idempotent (can replay events safely)