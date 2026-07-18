# FSM Design Patterns: Building Robust Multi-Step Flows

> Production patterns for aiogram's Finite State Machine, from simple flows to complex recovery strategies.

---

## 1. FSM Storage Decision

| Storage | Persistence | Multi-Instance | Use Case |
|---------|------------|----------------|----------|
| `MemoryStorage` | No (lost on restart) | No | Development, single-instance demos |
| `RedisStorage` | Yes | Yes | Production, horizontal scaling |

```python
# Production setup
import redis.asyncio as redis
from aiogram.fsm.storage.redis import RedisStorage

redis_client = redis.Redis(host="localhost", port=6379, db=1)
storage = RedisStorage(redis=redis_client)
dp = Dispatcher(storage=storage)
```

---

## 2. Pattern: Simple Multi-Step Flow

Linear flow: each step transitions to the next.

```mermaid
stateDiagram-v2
    [*] --> name: /create
    name --> age: name received
    age --> bio: age received
    bio --> [*]: bio received (save)
```

```python
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext

class CreateProfile(StatesGroup):
    name = State()
    age = State()
    bio = State()

router = Router()

@router.message(Command("create"))
async def cmd_create(message: Message, state: FSMContext):
    await state.set_state(CreateProfile.name)
    await message.answer("What's your name?")

@router.message(CreateProfile.name)
async def process_name(message: Message, state: FSMContext):
    if len(message.text.strip()) < 2:
        await message.answer("Name too short. Try again.")
        return
    await state.update_data(name=message.text.strip())
    await state.set_state(CreateProfile.age)
    await message.answer("How old are you? Send a number.")

@router.message(CreateProfile.age)
async def process_age(message: Message, state: FSMContext):
    if not message.text.isdigit() or not (1 <= int(message.text) <= 150):
        await message.answer("Please send a valid age (1-150).")
        return
    await state.update_data(age=int(message.text))
    await state.set_state(CreateProfile.bio)
    await message.answer("Write a short bio about yourself.")

@router.message(CreateProfile.bio)
async def process_bio(message: Message, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    user = User(
        id=message.from_user.id,
        name=data["name"],
        age=data["age"],
        bio=message.text.strip(),
    )
    session.add(user)
    await state.clear()
    await message.answer("✅ Profile created!")
```

---

## 3. Pattern: Branching Flows (Conditional States)

Different paths based on user input at a decision point.

```mermaid
flowchart TD
    START[/start] --> CHOICE{Document type?}
    CHOICE -->|Passport| PASSPORT[passport_flow]
    CHOICE -->|ID Card| ID[id_card_flow]
    CHOICE -->|Driver License| DL[license_flow]
    PASSPORT --> UPLOAD[Upload photo]
    ID --> UPLOAD
    DL --> UPLOAD
    UPLOAD --> DONE[✅ Submitted]
```

```python
class DocumentUpload(StatesGroup):
    choosing_type = State()
    uploading_photo = State()
    confirming = State()

@router.message(DocumentUpload.choosing_type)
async def choose_type(message: Message, state: FSMContext):
    doc_type = message.text.strip().lower()
    valid = {"passport", "id card", "driver license"}

    if doc_type not in valid:
        await message.answer("Choose: Passport, ID Card, or Driver License.")
        return

    await state.update_data(doc_type=doc_type)
    await state.set_state(DocumentUpload.uploading_photo)
    await message.answer(f"Send a clear photo of your {doc_type}.")

@router.message(DocumentUpload.uploading_photo, F.photo)
async def process_photo(message: Message, state: FSMContext, session: AsyncSession):
    photo = message.photo[-1]  # Highest resolution
    file = await message.bot.get_file(photo.file_id)
    data = await state.get_data()

    # Process based on document type
    doc_type = data["doc_type"]
    if doc_type == "passport":
        validation_result = await validate_passport(file)
    elif doc_type == "id card":
        validation_result = await validate_id_card(file)
    else:
        validation_result = await validate_license(file)

    if not validation_result.valid:
        await message.answer(f"❌ {validation_result.error}. Send another photo.")
        return

    await state.update_data(file_id=photo.file_id)
    await state.set_state(DocumentUpload.confirming)
    await message.answer("Is this correct? Reply Yes or No.")

@router.message(DocumentUpload.confirming, F.text.lower() == "yes")
async def confirm_submission(message: Message, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    doc = Document(
        user_id=message.from_user.id,
        doc_type=data["doc_type"],
        file_id=data["file_id"],
        submitted_at=datetime.utcnow(),
    )
    session.add(doc)
    await state.clear()
    await message.answer("✅ Document submitted successfully!")
```

---

## 4. Pattern: Nested State Groups

Keep states isolated per feature to avoid collision.

```python
class OrderFlow(StatesGroup):
    selecting_category = State()
    selecting_item = State()
    entering_quantity = State()
    entering_address = State()
    confirming = State()

class FeedbackFlow(StatesGroup):
    selecting_rating = State()
    writing_comment = State()

# States are fully qualified:
# OrderFlow.selecting_category ≠ FeedbackFlow.selecting_rating
```

### Sharing Data Between State Groups

```python
# After completing an order, start a feedback flow
@router.message(OrderFlow.confirming, F.text.lower() == "done")
async def order_done(message: Message, state: FSMContext):
    order_data = await state.get_data()
    order_id = order_data["order_id"]

    await state.clear()
    await state.set_state(FeedbackFlow.selecting_rating)
    await state.update_data(order_id=order_id)  # Carry context forward
    await message.answer("Rate your order (1-5):")
```

---

## 5. Pattern: FSM with Data Validation

Centralize validation logic to avoid repetition.

```python
from pydantic import BaseModel, ValidationError, field_validator

class ProfileData(BaseModel):
    name: str
    age: int
    email: str

    @field_validator("name")
    @classmethod
    def name_must_be_valid(cls, v: str) -> str:
        if len(v.strip()) < 2:
            raise ValueError("Name must be at least 2 characters")
        return v.strip()

    @field_validator("age")
    @classmethod
    def age_must_be_valid(cls, v: int) -> int:
        if not 1 <= v <= 150:
            raise ValueError("Age must be between 1 and 150")
        return v

    @field_validator("email")
    @classmethod
    def email_must_be_valid(cls, v: str) -> str:
        if "@" not in v or "." not in v:
            raise ValueError("Invalid email format")
        return v.strip()

@router.message(ProfileStates.email)
async def process_email(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        profile = ProfileData(
            name=data["name"],
            age=data["age"],
            email=message.text,
        )
    except ValidationError as e:
        errors = "\n".join(err["msg"] for err in e.errors())
        await message.answer(f"❌ Validation error:\n{errors}\n\nTry again.")
        return

    # Valid — save
    await save_profile(message.from_user.id, profile)
    await state.clear()
    await message.answer("✅ Profile saved!")
```

---

## 6. Pattern: FSM in Group Chats

FSM in groups requires per-user state isolation. aiogram handles this when using `user` scope.

```python
# Default: FSMContext uses (chat_id, user_id) as key
# In groups, this means each user has independent state.

@router.message(Command("order"), F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def start_order_group(message: Message, state: FSMContext):
    # This only sets state for THIS user in THIS chat
    await state.set_state(OrderFlow.selecting_item)
    await message.reply(
        "📋 Order started! Send me the item name.\n"
        "Use /cancel to abort.",
        reply_to_message_id=message.message_id,
    )
```

### Group FSM Considerations

| Concern | Solution |
|---------|----------|
| Multiple users in same flow | Default FSM key includes user_id — no collision |
| Bot replies get mixed | Use `reply_to_message_id` for context |
| User can't find their flow | Store chat message IDs in state for editing |
| Non-flow messages arrive | State filter rejects them automatically |

---

## 7. Pattern: FSM Recovery Strategies

Users abandon flows. Handle it gracefully.

### 7.1 Timeout Cleanup (Background Task)

```python
import asyncio

FSM_TIMEOUT_SECONDS = 600  # 10 minutes

async def fsm_timeout_watcher(storage: RedisStorage):
    """Background task that clears stale FSM states."""
    while True:
        try:
            # In Redis storage, iterate keys with TTL
            async for key in storage.redis.scan_iter("fsm:*"):
                data = await storage.redis.get(key)
                if data:
                    state_data = json.loads(data)
                    last_update = state_data.get("last_update", 0)
                    if time.time() - last_update > FSM_TIMEOUT_SECONDS:
                        chat_id, user_id = parse_fsm_key(key)
                        await storage.set_state(chat=chat_id, user=user_id, state=None)
                        logger.info(f"Cleared stale FSM state for user={user_id} chat={chat_id}")
        except Exception as e:
            logger.error(f"FSM cleanup error: {e}")
        await asyncio.sleep(60)  # Check every minute
```

### 7.2 Resume After Abandon

```python
class SupportFlow(StatesGroup):
    awaiting_subject = State()
    awaiting_description = State()

@router.message(Command("support"))
async def cmd_support(message: Message, state: FSMContext):
    current_state = await state.get_state()

    if current_state in SupportFlow:
        data = await state.get_data()
        await message.answer(
            f"🔄 You have an incomplete support request.\n"
            f"Subject: {data.get('subject', 'not set')}\n\n"
            f"Reply:\n"
            f"• 'continue' — resume where you left off\n"
            f"• 'restart' — start over\n"
            f"• 'cancel' — discard"
        )
        return

    await state.set_state(SupportFlow.awaiting_subject)
    await message.answer("Describe your issue in one sentence:")
```

### 7.3 State-Resuming Callback

```python
@router.callback_query(F.data == "resume_order")
async def resume_order(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.set_state(data.get("_last_state"))
    await callback.message.answer("📋 Resuming your order. Where were we?")
    await callback.answer()
```

### 7.4 /cancel Handler (Global)

```python
@router.message(Command("cancel"))
async def cancel_flow(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is None:
        await message.answer("No active flow to cancel.")
        return

    state_group = current_state.split(":")[0]
    await state.clear()
    await message.answer(f"❌ {state_group} flow cancelled.")
```

---

## 8. Pattern: FSM with Editable Messages

Update the same message as the user progresses through steps.

```python
@router.message(OrderFlow.entering_quantity)
async def process_quantity(message: Message, state: FSMContext):
    if not message.text.isdigit() or int(message.text) < 1:
        await message.answer("Enter a valid quantity (1+).")
        return

    data = await state.get_data()
    quantity = int(message.text)

    # Edit the original order message instead of sending new ones
    await message.bot.edit_message_text(
        chat_id=message.chat.id,
        message_id=data["bot_message_id"],
        text=f"📋 Order Summary\n\n"
             f"Item: {data['item_name']}\n"
             f"Quantity: {quantity}\n"
             f"Total: ${data['price'] * quantity:.2f}\n\n"
             f"Send your delivery address:",
    )
    await state.update_data(quantity=quantity)
    await state.set_state(OrderFlow.entering_address)
```

---

## 9. FSM Debugging Tips

| Issue | Diagnostic | Fix |
|-------|-----------|-----|
| State not changing | Log `await state.get_state()` after each transition | Check `set_state()` is called |
| State cleared unexpectedly | Check middleware that calls `state.clear()` | Scope clear to specific handlers |
| Callback doesn't match FSM state | Log `callback_data` and current state | Ensure `StateFilter` is applied |
| Redis state stale after deploy | Storage key format changed | Flush FSM keys on deploy: `redis-cli --scan --pattern "fsm:*" \| xargs redis-cli del` |

---

## 10. FSM Pattern Decision Tree

```
Does the flow have > 3 steps?
├── No → Simple linear flow with StatesGroup
└── Yes → Does it branch based on input?
    ├── No → Linear with validation at each step
    └── Yes → Use conditional state transitions
        └── Does it run in groups?
            ├── No → Standard FSM
            └── Yes → Add reply_to_message_id for context
```