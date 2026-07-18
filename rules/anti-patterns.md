# Anti-Patterns Catalog — telegram-ai-master

Every anti-pattern below was found in production bot codebases. Flag immediately in review.

## Architecture

### 1. God Router
Single file with hundreds of handlers → merge conflicts, untestable, slow startup.

```python
# ❌ 800-line bot.py with 200+ handlers
# ✅ Feature-based: dp.include_router(onboarding_router), dp.include_router(payment_router)
```

### 2. Business Logic in Handlers
DB queries, payments, LLM calls in handler functions → no reuse, no unit testing.

```python
# ❌ Handler does everything
@router.message(Command("upgrade"))
async def on_upgrade(message: types.Message, session: AsyncSession):
    user = (await session.execute(select(User).where(User.id == message.from_user.id))).scalar_one()
    if user.balance < 100:
        await message.answer("Insufficient funds")
        return
    await session.commit()

# ✅ Handler delegates to service
@router.message(Command("upgrade"))
async def on_upgrade(message: types.Message, plan_service: FromDishka[PlanService]) -> None:
    view = await plan_service.upgrade_to_pro(message.from_user.id)
    await message.answer(text=view.text, reply_markup=view.markup)
```

### 3. Circular Dependencies
Feature A imports Feature B which imports Feature A → `ImportError` at runtime.

**Fix:** Extract shared types to `src/domain/` layer. Features depend on domain, not each other.

## Async

### 4. Blocking the Event Loop
Sync I/O (`requests`, `time.sleep`, file I/O) in async handlers → freezes entire bot.

```python
# ❌ requests.get() blocks 2-5s
# ✅ Async HTTP client via Dishka
@router.message(Command("weather"))
async def on_weather(message: types.Message, client: FromDishka[httpx.AsyncClient]) -> None:
    resp = await client.get("https://api.weather.com/v1", params={"q": message.text})
    await message.answer(f"🌡 {resp.json()['temperature']}°C")
```

### 5. Fire-and-Forget Without Error Handling
`asyncio.create_task()` with no exception handler → silent failures, resource leaks.

```python
# ❌ asyncio.create_task(process(message))
# ✅ Bot.create_task() (aiogram logs exceptions) or wrapper:
async def _safe_task(coro):  # type: ignore[no-untyped-def]
    try: await coro
    except Exception: logger.exception("Background task failed")
```


## Database

### 6. N+1 Query Problem
Load list, then loop-query related data → 101 DB round-trips for 100 items.

```python
# ❌ Loop queries
for chat in chats:
    msg = await session.execute(select(Message).where(Message.chat_id == chat.id))

# ✅ Eager loading
stmt = select(Chat).options(selectinload(Chat.messages).limit(1))
```

### 7. Session Leak
Session opened but never committed/rolled back → connection pool exhaustion, unbounded WAL.

```python
# ❌ session.add(user)  # no commit
# ✅ Unit of Work guarantees commit/rollback
async with uow:
    user = await uow.users.create(telegram_id=telegram_id)
    await uow.commit()
```

### 8. Missing Indexes
Queried columns without indexes → O(N) scans, catastrophic at 10K+ rows.

```python
# ✅ Index every queried column
telegram_id: Mapped[int] = mapped_column(unique=True, index=True)
is_banned: Mapped[bool] = mapped_column(default=False, index=True)
```


## LLM

### 9. No Retry on LLM Failure
Single API call, transient error crashes handler → ~2-5% of requests fail silently.

```python
# ❌ Single attempt
# ✅ Exponential backoff
@retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=1, max=10))
async def ask_llm(messages: list[dict]) -> str:
    return (await openai.chat.completions.create(model="gpt-4", messages=messages)).choices[0].message.content
```

### 10. Infinite Conversation History
Full history to LLM every turn → token cost grows linearly, exceeds context window.

```python
# ✅ Sliding window
MAX_CONTEXT_MESSAGES: int = 20
recent = await history_repo.get_recent(user_id, limit=MAX_CONTEXT_MESSAGES)
messages = [{"role": "system", "content": prompt}, *[m.to_dict() for m in recent], {"role": "user", "content": new}]
```


## Security

### 11. Admin by Username
`username == "admin"` → usernames are transferable, no audit trail.

```python
# ❌ message.from_user.username == "admin"
# ✅ Numeric ID from config
ADMIN_IDS: frozenset[int] = frozenset(settings.admin_telegram_ids)
def is_admin(user: types.User) -> bool: return user.id in ADMIN_IDS
```

### 12. Raw Callback Data Parsing
`callback.data.split(":")` → no validation, no type safety, 64-byte limit violations.

```python
# ❌ _, page = callback.data.split(":"); int(page)  # ValueError
# ✅ Typed CallbackData
class PageCallback(CallbackData, prefix="page"):
    number: int

@router.callback_query(PageCallback.filter())
async def on_page(callback: types.CallbackQuery, callback_data: PageCallback) -> None:
    await callback.answer()  # callback_data.number is validated int
```

### 13. SQL Injection via f-strings
`text(f"...{user_input}...")` → complete database compromise.

```python
# ❌ text(f"SELECT * FROM users WHERE username = '{message.text}'")
# ✅ Parameterized (SQLAlchemy ORM does this automatically)
stmt = select(User).where(User.username == message.text)
```

## Severity Reference

| # | Anti-Pattern | Severity | Detection |
|---|-------------|----------|-----------|
| 1 | God Router | Medium | File > 300 lines |
| 2 | Logic in handlers | High | Handler body > 15 lines |
| 3 | Circular deps | Critical | Import error at startup |
| 4 | Blocking event loop | Critical | `ruff` + review |
| 5 | Fire-and-forget | High | `create_task` without wrapper |
| 6 | N+1 queries | Medium | DB query count in logs |
| 7 | Session leak | Critical | Pool exhaustion |
| 8 | Missing indexes | Medium | Slow query logs |
| 9 | No LLM retry | Medium | Missing `@retry` |
| 10 | Infinite history | Medium | Token count monitoring |
| 11 | Admin by username | Critical | Security review |
| 12 | Raw callback parse | High | `callback.data.split` |
| 13 | SQL injection | Critical | `text(f"...")` |