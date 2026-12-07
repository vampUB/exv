from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.common.db import ChannelRow, Settings


def admin_root_keyboard(prefix: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if prefix == "links":
        kb.button(text="➕ Добавить чат/канал", callback_data="links:add")
        kb.button(text="🗑 Удалить", callback_data="links:delete_menu")
        kb.button(text="🔗 Настройки ссылок", callback_data="links:settings")
        kb.button(text="👋 Welcome", callback_data="links:welcome_help")
    else:
        kb.button(text="💬 Выбрать чат Express", callback_data="express:set_chat")
        kb.button(text="🥇 Первые сообщения", callback_data="express:first_menu")
        kb.button(text="🔒 Режим оператора", callback_data="express:operator_mode")
    kb.button(text="👑 Админы", callback_data=f"{prefix}:admins_help")
    kb.button(text="📣 Рассылка", callback_data=f"{prefix}:broadcast_help")
    kb.adjust(1)
    return kb.as_markup()


def back_keyboard(callback_data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=callback_data)]])


def links_user_keyboard(chats: list[ChannelRow]) -> InlineKeyboardMarkup | None:
    if not chats:
        return None
    kb = InlineKeyboardBuilder()
    for ch in chats:
        kb.button(text=f"🔹 {ch.title}", callback_data=f"links:get:{ch.id}")
    kb.adjust(1)
    return kb.as_markup()


def links_delete_keyboard(chats: list[ChannelRow]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for ch in chats:
        kb.button(text=f"🗑 {ch.title}", callback_data=f"links:delete:{ch.id}")
    kb.button(text="⬅️ Назад", callback_data="links:admin")
    kb.adjust(1)
    return kb.as_markup()


def links_settings_keyboard(settings: Settings) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    expires = [
        ("1 час", 3600),
        ("6 часов", 21600),
        ("24 часа", 86400),
        ("7 дней", 604800),
        ("∞ без срока", 0),
    ]
    for label, seconds in expires:
        mark = "✅ " if settings.expire_seconds == seconds else ""
        kb.button(text=f"{mark}⏳ {label}", callback_data=f"links:set_exp:{seconds}")
    join_mark = "✅" if settings.creates_join_request else "❌"
    kb.button(text=f"{join_mark} Заявка на вступление", callback_data="links:toggle_join")
    for limit in [0, 1, 10, 100]:
        label = "без лимита" if limit == 0 else f"лимит {limit}"
        mark = "✅ " if settings.member_limit == limit else ""
        kb.button(text=f"{mark}👥 {label}", callback_data=f"links:set_limit:{limit}")
    kb.button(text="⬅️ Назад", callback_data="links:admin")
    kb.adjust(1)
    return kb.as_markup()


def express_first_keyboard(settings: Settings) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    enabled = "✅" if settings.first_messages_enabled else "❌"
    locked = "✅" if settings.lock_first_operator else "❌"
    kb.button(text=f"{enabled} Авто-первые сообщения", callback_data="express:toggle_first")
    kb.button(text=f"{locked} Первый оператор закрепляет диалог", callback_data="express:toggle_lock")
    kb.button(text="⬅️ Назад", callback_data="express:admin")
    kb.adjust(1)
    return kb.as_markup()
