# Security Checklist — telegram-ai-master

Every item must be verified before merging to `main` and before any production deploy.

## 1. Input Validation

| Rule | Implementation | ☐ |
|------|---------------|---|
| User text sanitized before use in prompts | Strip control chars, limit length | |
| Callback data uses typed `CallbackData` classes | `class X(CallbackData, prefix="..."):` | |
| DB queries use parameterized queries only | SQLAlchemy ORM or `text()` with bound params | |
| File uploads validated for type and size | Check `file.file_size` and MIME before download | |
| Deep link payload regex-validated | `re.match(r"^[a-zA-Z0-9_-]{1,64}$", payload)` | |
| User-supplied URLs never opened by bot | Never `httpx.get(user_url)` | |

```python
# Deep link validation
@router.message(CommandStart(deep_link=True))
async def on_deep_link(message: types.Message, command: CommandObject) -> None:
    payload = command.args
    if not payload or not re.match(r"^[a-zA-Z0-9_-]{1,64}$", payload):
        await message.answer("Invalid invitation link.")
        return
```

## 2. Callback Data Security

| Rule | Implementation | ☐ |
|------|---------------|---|
| Every callback has `CallbackData` with prefix | Prevents collision, enables `filter()` | |
| Callback includes ownership check (user_id) | Prevents clicking others' buttons | |
| Sensitive data never in callback_data | No tokens, emails, internal IDs | |
| `callback.answer()` always called | Even on error paths | |

```python
class ManageCallback(CallbackData, prefix="sub"):
    user_id: int
    action: str

@router.callback_query(ManageCallback.filter())
async def on_manage(callback: types.CallbackQuery, callback_data: ManageCallback) -> None:
    if callback_data.user_id != callback.from_user.id:
        await callback.answer("Access denied.", show_alert=True)
        return
    await callback.answer()
```

## 3. Deep Link Verification

| Check | Detail | ☐ |
|-------|--------|---|
| Payload format | Regex-validated, max 64 chars | |
| Single-use tokens | Stored in Redis with TTL, consumed on use | |
| Per-IP rate limit | Max 5 registrations per IP per hour | |

```python
async def validate_deep_link(payload: str, redis: Redis) -> str | None:
    key = f"invite:{payload}"
    inviter_id = await redis.get(key)
    if not inviter_id:
        return None
    await redis.delete(key)  # Single-use
    return int(inviter_id)
```

## 4. Rate Limiting

| Layer | Strategy | ☐ |
|-------|----------|---|
| Global per-user | Redis sliding window, 30 req/min | |
| Expensive commands | `/generate` → 10/min | |
| Per-group | 60 req/min per `chat_id` | |
| Callback flood | 5 callbacks/sec, reject with alert | |
| LLM endpoint | DB-backed quota system | |

## 5. Admin Authorization

| Rule | Implementation | ☐ |
|------|---------------|---|
| Admins by numeric `user_id` from config | `settings.admin_telegram_ids: frozenset[int]` | |
| Reusable `AdminFilter` class | Not inline checks | |
| Destructive actions require confirmation | `/confirm` with TTL | |
| Admin actions audit-logged | user_id, timestamp, target | |

## 6. PII in Logs

| Rule | ☐ |
|------|---|
| User messages never logged in full (first 20 chars max) | |
| User IDs logged, usernames are not | |
| Phone numbers/emails redacted via logging filter | |
| LLM prompts/responses at DEBUG only | |

## 7. Secret Management

| Secret | Storage | ☐ |
|--------|---------|---|
| `BOT_TOKEN`, `DATABASE_URL`, `REDIS_URL` | Environment variables only | |
| LLM API keys | Environment variables | |
| No fallback defaults for secrets in code | | |
| `.env.example` has keys only, no values | |

## 8. Telegram Attack Vectors

| Attack | Mitigation |
|--------|-----------|
| Callback query flooding | Redis 5/sec per user, early `answer()`, temp ban after 3x |
| Group add spam | Whitelist group IDs, auto-leave unknown groups |
| Inline query abuse | 20 queries/min, cache results, disable if unneeded |
| `/start` spam | Per-IP rate limit on registration, CAPTCHA for patterns |

## Pre-Deployment Checklist

| # | Check | Command |
|---|-------|---------|
| 1 | No secrets in git history | `git log -p \| rg 'BOT_TOKEN\|API_KEY\|PASSWORD'` → empty |
| 2 | All env vars present | `python -c "from src.core.config import Settings; Settings()"` |
| 3 | Migrations applied | `alembic upgrade head` exits 0 |
| 4 | No SQL injection | `rg 'text\(f"' src/` → empty |
| 5 | No raw callback parsing | `rg 'callback.data.split' src/` → empty |
| 6 | No admin-by-username | `rg 'username.*admin' src/` — review manually |
| 7 | No blocking calls | `rg 'import requests\b' src/` → empty |
| 8 | Rate limiting active | Redis connection verified |
| 9 | Error handler hides traces | No stack traces sent to users |