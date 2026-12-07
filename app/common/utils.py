from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import Chat, User


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def h(value: Any) -> str:
    return escape(str(value or ""), quote=False)


def user_card(user: User | None, user_id: int | None = None) -> str:
    if user:
        name = " ".join(part for part in [user.first_name, user.last_name] if part).strip() or "Без имени"
        username = f"@{user.username}" if user.username else "—"
        uid = user.id
    else:
        name = "—"
        username = "—"
        uid = user_id or 0
    return (
        f"👤 <b>Пользователь</b>\n"
        f"• ID: <code>{uid}</code>\n"
        f"• Имя: <b>{h(name)}</b>\n"
        f"• Username: {h(username)}"
    )


def chat_id_to_api(value: str) -> int | str:
    value = str(value).strip()
    if value.startswith("@"):
        return value
    try:
        return int(value)
    except ValueError:
        return value


def chat_title(chat: Chat) -> str:
    return chat.title or chat.full_name or str(chat.id)


def member_status_value(status: Any) -> str:
    return getattr(status, "value", str(status))


async def ensure_bot_admin_for_invites(bot: Bot, chat_id: int | str) -> tuple[bool, str, Chat | None]:
    """Checks that bot is in chat and can create invite links."""
    try:
        chat = await bot.get_chat(chat_id)
        me = await bot.get_me()
        member = await bot.get_chat_member(chat_id=chat_id, user_id=me.id)
    except (TelegramBadRequest, TelegramForbiddenError) as exc:
        return False, "Бота нет в этом чате/канале или ID указан неверно.", None

    status = member_status_value(member.status)
    if status not in {"administrator", "creator"}:
        return False, "Бот есть в чате, но ему не выдали права администратора.", chat

    if status != "creator" and not bool(getattr(member, "can_invite_users", False)):
        return False, "Бот админ, но без права приглашать пользователей / создавать ссылки.", chat

    return True, "ok", chat


async def ensure_bot_can_send(bot: Bot, chat_id: int | str) -> tuple[bool, str, Chat | None]:
    try:
        chat = await bot.get_chat(chat_id)
        me = await bot.get_me()
        member = await bot.get_chat_member(chat_id=chat_id, user_id=me.id)
    except (TelegramBadRequest, TelegramForbiddenError):
        return False, "Бота нет в чате или ID указан неверно.", None

    status = member_status_value(member.status)
    if status in {"left", "kicked"}:
        return False, "Бот не состоит в этом чате.", chat
    return True, "ok", chat
