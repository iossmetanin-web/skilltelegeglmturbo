# View Model Pattern — telegram-ai-master

Services return **view models** (text + markup). Handlers only render. Business logic never touches Telegram API.

## The Problem

```python
# ❌ Handler mixes logic and rendering
@router.message(Command("profile"))
async def on_profile(message, session):
    user = (await session.execute(select(User).where(User.id == message.from_user.id))).scalar_one()
    sub = (await session.execute(select(Sub).where(Sub.user_id == user.id))).scalar_one_or_none()
    plan = "Free" if not sub else sub.plan.name
    text = f"👤 {user.first_name}\n📊 Plan: {plan}\n📅 {user.created_at:%Y-%m-%d}"
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Upgrade", callback_data=f"up:{user.id}")]])
    await message.answer(text, reply_markup=markup)
```

## The Solution

```python
# ✅ Handler only renders
@router.message(Command("profile"))
async def on_profile(message: types.Message, svc: FromDishka[ProfileService]) -> None:
    view = await svc.get_profile_view(message.from_user.id)
    await message.answer(text=view.text, reply_markup=view.markup, parse_mode=view.parse_mode)
```

## 1. Base View Model

```python
# src/domain/view_models/base.py
from dataclasses import dataclass
from enum import Enum
from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup

class ParseMode(str, Enum):
    HTML = "HTML"
    MARKDOWN_V2 = "MarkdownV2"

@dataclass(frozen=True, slots=True)
class BaseViewModel:
    text: str
    parse_mode: ParseMode = ParseMode.HTML
    markup: InlineKeyboardMarkup | ReplyKeyboardMarkup | None = None
    disable_web_page_preview: bool = False
```

## 2. Concrete View Model + Builder

```python
# src/features/profile/profile_vm.py
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from src.domain.view_models.base import BaseViewModel
from src.features.profile.profile_callback import UpgradeCallback

@dataclass(frozen=True, slots=True)
class UserProfileVM(BaseViewModel):
    pass

def build_user_profile_vm(first_name: str, plan_name: str,
                           created_at: str, expires_at: str | None, user_id: int) -> UserProfileVM:
    lines = [f"👤 <b>{first_name}</b>", f"📊 Plan: {plan_name}", f"📅 Since: {created_at}"]
    if expires_at:
        lines.append(f"⏰ Expires: {expires_at}")
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬆️ Upgrade", callback_data=UpgradeCallback(user_id=user_id, action="show").pack())]])
    return UserProfileVM(text="\n".join(lines), markup=markup)
```

## 3. Service Returns View Model

```python
# src/features/profile/profile_service.py
class ProfileService:
    async def get_profile_view(self, user_id: int, uow: AbstractUnitOfWork) -> UserProfileVM:
        async with uow:
            user = await uow.users.get_by_id(user_id)
            if not user: raise UserNotFoundError(user_id)
            sub = await uow.subscriptions.get_active(user.id)
            plan_name = "Free" if not sub else sub.plan_name
            expires = sub.expires_at.strftime("%Y-%m-%d") if sub else None
            return build_user_profile_vm(user.first_name or "Unknown", plan_name,
                                         user.created_at.strftime("%Y-%m-%d"), expires, user.id)
```

## 4. Paginated List View Model

```python
# src/features/chat/chat_vm.py
def build_history_page_vm(messages: list[str], page: int, total: int, uid: int) -> HistoryPageVM:
    buttons = []
    if total > 1:
        row = []
        if page > 1:
            row.append(InlineKeyboardButton(text="◀️", callback_data=PageCallback(user_id=uid, page=page-1).pack()))
        if page < total:
            row.append(InlineKeyboardButton(text="Next ▶️", callback_data=PageCallback(user_id=uid, page=page+1).pack()))
        if row: buttons.append(row)
    text = "\n\n".join(messages) if messages else "No messages yet."
    return HistoryPageVM(text=f"📜 History ({page}/{total})\n\n{text}",
                         markup=InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None)
```

## Benefits

| Concern | Without VM | With VM |
|---------|-----------|---------|
| Test rendering | Mock `message.answer`, assert call args | Assert VM fields directly |
| Change button text | Edit handler | Edit VM builder, handler untouched |
| Reuse in callback | Copy-paste rendering | Same `view.text` + `view.markup` |
| i18n | Strings scattered in handlers | Centralized in VM builders |