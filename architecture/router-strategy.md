# Router Strategy: Organizing aiogram Routers for Every Bot Type

> Concrete patterns for structuring the Router tree based on bot complexity and use case.

---

## 1. Router Tree Design Principles

| Principle | Rule |
|-----------|------|
| **One concern per router** | A router handles one feature or domain. |
| **Flat over deep** | Prefer 2-3 levels over 5+. Deep nesting hurts readability. |
| **Explicit include order** | Register routers from most-specific to least-specific. |
| **Filter at the edge** | Apply broad filters on parent routers, specific on leaves. |
| **Sub-routers for sub-flows** | Use sub-routers for FSM state groups, not standalone features. |

---

## 2. Single-Feature Bots

For bots that do one thing well (e.g., URL shortener, weather bot).

```python
# src/handlers/__init__.py
from aiogram import Router

router = Router()

# Everything lives in one router — no need for sub-routers.
```

```python
# src/handlers/commands.py
from aiogram import Router, F
from aiogram.filters import Command

router = Router()

@router.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer("Send me a URL to shorten it.")

@router.message(F.text & F.entity_type == "url")
async def shorten_url(message: Message, session: AsyncSession):
    # Shorten logic
    pass

@router.message()
async def fallback(message: Message):
    await message.answer("Please send a valid URL.")
```

**Structure**: Flat. One router, 3-10 handlers.

---

## 3. Multi-Feature Bots

For bots with 5+ distinct features (e.g., chatbot + admin panel + payments + settings).

```mermaid
flowchart TD
    DP[Dispatcher] --> CMD[commands/]
    DP --> CB[callbacks/]
    DP --> FSM[fsm_flows/]
    DP --> ADM[admin/]
    DP --> UPD[update_observers/]

    CMD --> CMD_S[start, help, menu]
    CB --> CB_PAG[pagination]
    CB --> CB_ACT[item actions]
    FSM --> FSM_ORDER[order_flow]
    FSM --> FSM_PROF[profile_flow]
    ADM --> ADM_CMD[admin commands]
    ADM --> ADM_BC[broadcast]
    UPD --> UPD_NEW[new member welcome]
    UPD --> UPD_LEFT[left member cleanup]
```

```python
# src/bot.py
from aiogram import Dispatcher, Router
from src.handlers import commands, callbacks, fsm_flows, admin, update_observers

dp = Dispatcher()

# Registration order matters: specific before generic
dp.include_router(admin.router)          # Admin checks first (auth filter)
dp.include_router(fsm_flows.router)      # FSM before general commands
dp.include_router(commands.router)        # /start, /help, /menu
dp.include_router(callbacks.router)       # Inline button handlers
dp.include_router(update_observers.router) # Catch-all observers
```

### Directory Layout

```
src/handlers/
├── __init__.py              # Exports all routers
├── commands/
│   ├── __init__.py          # Router + /start, /help, /menu
│   └── settings.py          # Settings sub-router
├── callbacks/
│   ├── __init__.py          # Callback router
│   ├── pagination.py        # Page navigation callbacks
│   └── item_actions.py      # View/edit/delete callbacks
├── fsm_flows/
│   ├── __init__.py          # FSM router (includes sub-routers)
│   ├── order_flow.py        # OrderStates + handlers
│   └── profile_flow.py      # ProfileStates + handlers
├── admin/
│   ├── __init__.py          # Admin router (with AdminFilter)
│   └── broadcast.py         # Broadcast sub-router
└── update_observers/
    └── __init__.py          # New member, left member handlers
```

---

## 4. Admin Panels

Admin routers need authentication middleware and should be registered early.

```python
# src/handlers/admin/__init__.py
from aiogram import Router, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext

router = Router()

# Auth guard: only admins pass through
from src.filters import AdminFilter
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

@router.message(Command("admin"))
async def admin_panel(message: Message):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Stats", callback_data="admin:stats")],
        [InlineKeyboardButton(text="📢 Broadcast", callback_data="admin:broadcast")],
        [InlineKeyboardButton(text="👥 Users", callback_data="admin:users")],
    ])
    await message.answer("Admin Panel", reply_markup=keyboard)
```

### Include Pattern: Nested Admin Sub-Routers

```python
# src/handlers/admin/__init__.py
from aiogram import Router
from .stats import router as stats_router
from .broadcast import router as broadcast_router
from .user_management import router as user_mgmt_router

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

router.include_router(stats_router)
router.include_router(broadcast_router)
router.include_router(user_mgmt_router)
```

```python
# src/handlers/admin/stats.py
from aiogram import Router
from aiogram.filters.callback_data import CallbackData

router = Router()

class AdminStatsCB(CallbackData, prefix="astat"):
    period: str  # "day", "week", "month"

@router.callback_query(AdminStatsCB.filter())
async def admin_stats(callback: CallbackQuery, callback_data: AdminStatsCB):
    period = callback_data.period
    # Fetch and display stats
```

---

## 5. Group Moderation Bots

Group bots receive a different set of updates and need careful filter design.

```python
# src/handlers/moderation/__init__.py
from aiogram import Router, F
from aiogram.enums import ChatType, ChatMemberStatus
from aiogram.filters import Command, ChatMemberUpdatedFilter

router = Router()

# Only groups and supergroups
router.message.filter(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
router.my_chat_member.filter(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
router.chat_member.filter(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))

# Bot added to a new group
@router.my_chat_member(ChatMemberUpdatedFilter(member_status_changed=ChatMemberStatus.MEMBER))
async def bot_added(event: ChatMemberUpdated, bot: Bot):
    await bot.send_message(
        event.chat.id,
        "👋 Hi! I'm the moderation bot. Use /rules to see group rules."
    )

# Anti-spam: filter messages with URLs from new members
@router.message(F.text & F.entities)
async def check_urls(message: Message, session: AsyncSession):
    has_url = any(e.type == "url" for e in message.entities)
    if has_url:
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        if member.joined_date and (datetime.now() - member.joined_date).days < 1:
            await message.delete()
            await message.answer("⚠️ New members cannot post links for 24 hours.")
```

### Group Router Tree

```
moderation_router/
├── __init__.py              # Group-only filter, includes sub-routers
├── commands.py              # /rules, /warn, /ban, /mute
├── spam_filter.py           # URL, forward, media spam detection
├── welcome.py               # New member greeting + captcha
└── reports.py               # /report command handling
```

---

## 6. SaaS Bots (Multi-Tenant)

SaaS bots handle multiple organizations/workspaces and need tenant isolation.

```mermaid
flowchart TD
    DP[Dispatcher] --> AUTH[auth_router]
    DP --> TENANT[tenant_router]
    DP --> BILLING[billing_router]
    DP --> ADMIN[global_admin_router]

    TENANT --> T1[tenant_settings]
    TENANT --> T2[tenant_members]
    TENANT --> T3[tenant_features]

    style AUTH fill:#f9f,stroke:#333
    style TENANT fill:#bbf,stroke:#333
    style BILLING fill:#bfb,stroke:#333
    style ADMIN fill:#fbb,stroke:#333
```

```python
# src/middleware/tenant.py
class TenantMiddleware(BaseMiddleware):
    """Resolve tenant from chat context and inject into data."""
    async def __call__(self, handler, event, data):
        chat_id = event.chat.id if hasattr(event, "chat") else None
        if not chat_id:
            raise SkipHandler

        session: AsyncSession = data["session"]
        workspace = await get_workspace_by_chat(session, chat_id)

        if not workspace:
            # Chat not bound to any workspace
            await event.message.answer(
                "This chat is not linked to a workspace. "
                "Use /connect in a private chat to set up."
            )
            return

        data["workspace"] = workspace
        data["tenant_id"] = workspace.tenant_id
        return await handler(event, data)

# Apply to tenant-scoped router
tenant_router.message.middleware(TenantMiddleware())
```

### Tenant Router Registration

```python
# src/handlers/__init__.py
from aiogram import Dispatcher, Router
from src.handlers import auth, tenant, billing, global_admin

dp = Dispatcher()

# Global routes (no tenant required)
dp.include_router(auth.router)
dp.include_router(billing.router)

# Tenant-scoped routes (TenantMiddleware resolves workspace)
dp.include_router(tenant.router)

# Super admin only (global, no tenant)
dp.include_router(global_admin.router)
```

---

## 7. Include Pattern Reference

### Flat Include (most common)

```python
dp.include_router(commands.router)
dp.include_router(callbacks.router)
dp.include_router(fsm.router)
```

### Filtered Include (router-level filter)

```python
private_router = Router()
private_router.message.filter(F.chat.type == ChatType.PRIVATE)
private_router.include_router(profile_flow.router)
private_router.include_router(settings.router)

dp.include_router(private_router)
```

### Sub-Router Nesting (FSM groups)

```python
# fsm_router includes state-group sub-routers
fsm_router = Router()
fsm_router.include_router(order_flow.router)   # OrderStates
fsm_router.include_router(profile_flow.router)  # ProfileStates
```

### Conditionally Include Routers

```python
# Enable debug router only in development
if settings.ENV == "development":
    from src.handlers import debug
    dp.include_router(debug.router)
```

---

## 8. Router Anti-Patterns

| Anti-Pattern | Problem | Fix |
|-------------|---------|-----|
| One router per handler | Router explosion, hard to navigate | Group related handlers in one router |
| Deep nesting (> 3 levels) | Update propagation hard to trace | Flatten the tree |
| No filters on parent routers | Every handler checks the same condition | Push common filters to parent |
| Registering generic before specific | Broad handler catches updates meant for specific ones | Specific first, generic last |
| Circular router includes | Import error at runtime | Use forward refs or restructure |
| FSM routers without state filter | Handlers fire outside FSM context | Add `StateFilter` to FSM router |

---

## 9. Quick Decision Guide

```
Is your bot single-purpose (≤ 10 handlers)?
├── Yes → One router, flat handlers.
└── No → Multiple feature routers.
    ├── Has admin panel? → Separate admin router with auth filter.
    ├── Has multi-step flows? → Separate FSM routers per state group.
    ├── Runs in groups? → Separate moderation router with group-type filter.
    └── Multi-tenant (SaaS)? → Tenant middleware on scoped routers.
```