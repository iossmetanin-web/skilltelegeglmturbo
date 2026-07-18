# Telegram Bot Architecture: Internal Mechanics & aiogram 3.x Mapping

> How Telegram bots actually work under the hood, and how aiogram 3.x maps to each concept.

---

## 1. The Update Loop

Every Telegram bot is a consumer of **Updates** — JSON payloads pushed by Telegram or pulled via polling.

```mermaid
sequenceDiagram
    participant U as User (Telegram App)
    participant TS as Telegram Servers
    participant B as Your Bot Process

    U->>TS: Send message / interact
    TS->>TS: Build Update object
    TS-->>B: Deliver Update (webhook/polling)
    B->>B: Route Update → Handler
    B->>TS: Bot API call (sendMessage, etc.)
    TS->>U: Deliver response
```

### Update Object Structure

| Field | Type | Description |
|-------|------|-------------|
| `update_id` | int | Sequential ID. Monotonically increasing per bot. Used as polling offset. |
| `message` | Message? | Incoming message (text, photo, sticker, etc.) |
| `callback_query` | CallbackQuery? | Inline button press |
| `inline_query` | InlineQuery? | Inline mode query |
| `my_chat_member` | ChatMemberUpdated? | Bot added/removed from chat |
| `chat_member` | ChatMemberUpdated? | Member status change in groups |
| `chat_join_request` | ChatJoinRequest? | User requested to join group |

**Key rule**: Exactly one of the payload fields is non-null per Update.

### Update Delivery: Long Polling vs Webhooks

```mermaid
graph TD
    subgraph "Long Polling"
        LP1[Bot calls getUpdates] --> LP2[Telegram holds connection open]
        LP2 --> LP3{Updates available?}
        LP3 -->|Yes| LP4[Return updates array]
        LP3 -->|No, timeout| LP5[Return empty array]
        LP4 --> LP6[Process updates]
        LP5 --> LP6
        LP6 --> LP1
    end

    subgraph "Webhooks"
        WH1[Telegram POSTs to your URL] --> WH2[Your server receives HTTPS request]
        WH2 --> WH3[Parse Update from body]
        WH3 --> WH4[Process update]
        WH4 --> WH5[Return 200 OK]
    end
```

### Comparison Table

| Aspect | Long Polling | Webhooks |
|--------|-------------|----------|
| **Infrastructure** | None needed | HTTPS server required |
| **Scaling** | Single instance only | Multiple instances behind LB |
| **Latency** | 1-2s polling interval | Near-instant |
| **Reliability** | Self-healing | Requires retry logic |
| **TLS** | Not needed | Certificate required |
| **Best for** | Development, single-instance bots | Production, high-traffic bots |
| **aiogram impl** | `Dispatcher.start_polling()` | `Dispatcher.start_webhook()` |

### aiogram 3.x: Starting the Bot

```python
# Long polling (default for development)
async def main():
    dp = Dispatcher()
    bot = Bot(token=TOKEN)
    await dp.start_polling(bot)

# Webhook mode (production)
async def main():
    dp = Dispatcher()
    bot = Bot(token=TOKEN)
    webhook_url = "https://example.com/webhook"
    await bot.set_webhook(webhook_url, drop_pending_updates=True)
    # Then serve with aiohttp/web:
    # app = web.Application()
    # SimpleBotView(
    #     dispatcher=dp,
    #     path="/webhook",
    # ).register(app, bot)
```

---

## 2. Rate Limits

Telegram enforces rate limits per bot token. Exceeding them results in `429 Too Many Requests`.

### Rate Limit Tiers

| Limit Type | Threshold | Retry-After |
|------------|-----------|-------------|
| sendMessage (same chat) | ~30 msg/sec | Varies (2-60s) |
| sendMessage (different chats) | ~20 groups/sec, ~30 DMs/sec | Varies |
| getUpdates | ~1 req/sec | N/A |
| Other API methods | ~30/sec aggregate | Varies |
| General | 30 API calls/sec total | Proportional |

### aiogram Throttling Built-in

```python
from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.utils.throttling import ThrottlingMiddleware

router = Router()
router.message.middleware(ThrottlingMiddleware(rate=2))  # 2 per second per user
```

### Production Pattern: Token Rotation

```python
import asyncio
import itertools

class TokenPool:
    """Rotate bot tokens to multiply rate limits."""
    def __init__(self, tokens: list[str]):
        self.tokens = tokens
        self._cycle = itertools.cycle(tokens)
        self._current = next(self._cycle)

    def next(self) -> str:
        self._current = next(self._cycle)
        return self._current
```

---

## 3. Message Types

aiogram maps each Telegram message type to a Python object. All share the `Message` base class.

| Telegram Type | aiogram Object | Key Fields |
|--------------|----------------|------------|
| Text | `Message(text=...)` | `text`, `entities` |
| Photo | `Message(photo=[...])` | `photo[-1]` (largest), `caption` |
| Document | `Message(document=...)` | `document.file_id`, `document.file_name` |
| Video | `Message(video=...)` | `video.file_id`, `video.duration` |
| Voice | `Message(voice=...)` | `voice.file_id`, `voice.duration` |
| Audio | `Message(audio=...)` | `audio.file_id`, `audio.duration` |
| Sticker | `Message(sticker=...)` | `sticker.file_id`, `sticker.emoji` |
| Animation | `Message(animation=...)` | `animation.file_id`, `animation.duration` |
| Location | `Message(location=...)` | `location.latitude`, `location.longitude` |
| Contact | `Message(contact=...)` | `contact.phone_number`, `contact.user_id` |
| Poll | `Message(poll=...)` | `poll.question`, `poll.options` |
| Dice | `Message(dice=...)` | `dice.emoji`, `dice.value` |

### Filtering by Message Type in aiogram

```python
from aiogram import F

# Text messages only
router.message.filter(F.text)

# Photo messages with optional caption
router.message.filter(F.photo)

# Voice or video notes
router.message.filter(F.voice | F.video_note)

# Combine: photo with caption containing "meme"
router.message.filter(F.photo & F.caption.contains("meme"))
```

---

## 4. Chat Types

Every message belongs to a chat. The chat type determines available features.

| Chat Type | ID Sign | Key Constraints | Typical Use |
|-----------|---------|-----------------|-------------|
| `private` | Positive | No restrictions | 1:1 bot interaction |
| `group` | Negative | Bot needs privacy mode awareness | Community bots |
| `supergroup` | Negative (large) | Up to 200K members | Large communities |
| `channel` | Negative | Bot must be admin | Broadcasting |

```python
from aiogram.enums import ChatType

# Restrict router to private chats only
router.message.filter(F.chat.type == ChatType.PRIVATE)

# Group-only router
admin_router.message.filter(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
```

### Privacy Mode (Groups)

In groups, bots by default only receive:
- Commands (`/start`, `/help`, etc.)
- Replies to the bot's own messages
- Service messages (member join/leave)

To receive all messages, the bot admin must **disable Privacy Mode** via `@BotFather`.

---

## 5. Bot API Limitations You Must Know

### File Size Limits

| Type | Max Size | Note |
|------|----------|------|
| Download (getFile) | 20 MB | Use local Telegram API server for larger |
| Upload (sendDocument) | 50 MB | Bot API server |
| Upload (sendDocument, local API) | 2000 MB | Self-hosted Telegram API |

### Message Limits

| Constraint | Limit |
|-----------|-------|
| Text message length | 1-4096 characters |
| Caption length | 0-1024 characters |
| Callback data | 1-64 bytes |
| Inline query results | 50 per response |
| Messages per group | ~20/second (group-wide) |

### Callback Data: The 64-Byte Problem

Callback data must be `≤ 64 bytes`. For complex payloads, use aiogram's `CallbackData` factories.

```python
from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

class ItemCB(CallbackData, prefix="item"):
    action: str   # "view", "buy", "delete"
    item_id: int

# Produces: "item:view:42" (well under 64 bytes)
cb = ItemCB(action="view", item_id=42)
keyboard = InlineKeyboardMarkup(
    inline_keyboard=[[InlineKeyboardButton(
        text="View Item",
        callback_data=cb.pack()
    )]]
)

# Parsing (in handler):
@router.callback_query(ItemCB.filter(F.action == "view"))
async def view_item(callback: CallbackQuery, callback_data: ItemCB):
    item_id = callback_data.item_id
```

---

## 6. Update Processing Pipeline in aiogram

```mermaid
flowchart TD
    A[Raw Update JSON] --> B[Telegram API deserialization]
    B --> C[aiogram Update object]
    C --> D{Update type?}
    D -->|message| E[Router: message handlers]
    D -->|callback_query| F[Router: callback_query handlers]
    D -->|inline_query| G[Router: inline_query handlers]
    D -->|other| H[Router: update-level observer]
    E --> I[Outer Middleware Chain]
    F --> I
    G --> I
    H --> I
    I --> J[Filter Evaluation]
    J -->|Pass| K[Handler Execution]
    J -->|Fail| L[Next router/handler]
    K --> M[Send API response]
```

### Event Types in aiogram 3.x

| Event Type | Router Decorator | When Dispatched |
|-----------|-----------------|-----------------|
| Message | `@router.message()` | Any incoming message |
| Callback Query | `@router.callback_query()` | Inline keyboard button press |
| Inline Query | `@router.inline_query()` | Inline mode query from any chat |
| Chosen Inline Result | `@router.chosen_inline_result()` | User selects inline result |
| Chat Member Update | `@router.chat_member()` | Member status change (bot is admin) |
| My Chat Member | `@router.my_chat_member()` | Bot's own status change |
| Chat Join Request | `@router.chat_join_request()` | Join request to restricted group |
| Poll Answer | `@router.poll_answer()` | User votes in a poll |
| Error | `@router.errors()` | Unhandled exception in any handler |
| Startup | `@router.startup()` | Bot begins polling/webhook serving |
| Shutdown | `@router.shutdown()` | Bot stops polling/webhook serving |

---

## 7. Practical Checklist: Bot Setup

- [ ] Create bot via `@BotFather`, save token
- [ ] Set bot description and short description
- [ ] Configure commands list via `setMyCommands`
- [ ] Set privacy mode based on group requirements
- [ ] Set `allowed_updates` to only receive needed update types
- [ ] Implement `drop_pending_updates=True` on first deploy
- [ ] Set up webhook URL with TLS in production
- [ ] Configure rate limiting middleware
- [ ] Handle `429 Too Many Requests` with exponential backoff
- [ ] Implement graceful shutdown (process SIGTERM)
- [ ] Set up health check endpoint for orchestration