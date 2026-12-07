"""Мост Express-бот <-> сайт для покупателей.

* outbox_loop: забирает запросы с сайта (status=pending) и отправляет их в чат продажников;
* handle_web_reply: реплай продажника на такой запрос сохраняется в базу и появляется на сайте;
* web_router: админ-команды /web, /webreset, /webban, /webunban.
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.common.db import Database
from app.common.utils import chat_id_to_api, h
from app.common.web_store import WebStore

log = logging.getLogger("express.web")

web_router = Router(name="express-web")

STORE: WebStore | None = None
DB: Database | None = None
OWNER_ID: int = 2223555
MEDIA_DIR: Path = Path("web_media")


def set_web_deps(store: WebStore, db: Database, owner_id: int, media_dir: str | Path) -> None:
    global STORE, DB, OWNER_ID, MEDIA_DIR
    STORE, DB, OWNER_ID = store, db, owner_id
    MEDIA_DIR = Path(media_dir)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)


def _deps() -> tuple[WebStore, Database]:
    if STORE is None or DB is None:
        raise RuntimeError("web bridge is not initialized")
    return STORE, DB


# ---------------------------------------------------------------- outbox
def format_request_for_chat(text: str) -> str:
    return f"🌐 <b>С сайта</b>\n\n{h(text)}"


async def outbox_tick(bot: Bot) -> int:
    store, db = _deps()
    chat_id = await db.get_operator_chat_id()
    if not chat_id:
        return 0  # чат не настроен — запросы ждут в очереди
    sent = 0
    for req in await store.pending_requests():
        try:
            msg = await bot.send_message(chat_id=chat_id_to_api(chat_id), text=format_request_for_chat(req["text"]))
        except Exception as exc:  # noqa: BLE001
            log.warning("web request %s not sent: %s", req["id"], exc)
            await store.mark_attempt_failed(req["id"])
            continue
        await store.mark_sent(req["id"], str(msg.chat.id), msg.message_id)
        sent += 1
        await asyncio.sleep(0.2)
    return sent


async def outbox_loop(bot: Bot, interval: float = 1.5) -> None:
    while True:
        try:
            await outbox_tick(bot)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("outbox tick failed")
        await asyncio.sleep(interval)


# ---------------------------------------------------------------- replies
def _extract(message: Message) -> tuple[str, str]:
    text = message.text or message.caption or ""
    entities = message.entities or message.caption_entities or []
    links = []
    for ent in entities:
        if ent.type == "text_link" and ent.url:
            links.append({"text": ent.extract_from(text), "url": ent.url})
    return text, json.dumps(links, ensure_ascii=False)


async def _save_photo(message: Message) -> str | None:
    if not message.photo:
        return None
    # самый большой размер, но не гигантский
    photo = next((p for p in reversed(message.photo) if max(p.width, p.height) <= 1600), message.photo[-1])
    name = f"{secrets.token_hex(12)}.jpg"
    try:
        await message.bot.download(photo.file_id, destination=MEDIA_DIR / name)
    except Exception:  # noqa: BLE001
        log.exception("photo download failed")
        return None
    return name


async def handle_web_reply(message: Message) -> bool:
    """True — если реплай был на запрос с сайта (обработан тут)."""
    if not message.reply_to_message or not message.from_user:
        return False
    store, _ = _deps()
    req = await store.request_by_group_message(str(message.chat.id), message.reply_to_message.message_id)
    if not req:
        return False
    if req["status"] == "closed":
        await message.reply("🔒 Покупатель уже закрыл этот запрос — ответ не доставлен.")
        return True
    text, links = _extract(message)
    media = await _save_photo(message)
    if not text and not media:
        await message.reply("⚠️ На сайт уходят только текст и фото.")
        return True
    user = message.from_user
    await store.save_reply(
        request_id=req["id"],
        chat_id=str(message.chat.id),
        message_id=message.message_id,
        operator_id=user.id,
        operator_username=user.username,
        operator_name=" ".join(x for x in [user.first_name, user.last_name] if x).strip() or None,
        text=text,
        links=links,
        media=media,
    )
    try:
        await message.react([{"type": "emoji", "emoji": "✅"}])
    except Exception:  # noqa: BLE001
        pass
    return True


@web_router.edited_message(F.chat.type.in_({"group", "supergroup"}))
async def edited_reply(message: Message) -> None:
    """Продажник поправил цену/контакты — на сайте тоже обновится."""
    store, _ = _deps()
    text, links = _extract(message)
    await store.update_reply_text(str(message.chat.id), message.message_id, text, links)


# ---------------------------------------------------------------- admin
async def _is_admin(message: Message) -> bool:
    _, db = _deps()
    return bool(message.from_user and await db.is_admin(message.from_user.id, OWNER_ID))


@web_router.message(Command("web"))
async def web_stats(message: Message) -> None:
    if not await _is_admin(message):
        return
    store, _ = _deps()
    s = await store.user_stats()
    users = await store.latest_users(10)
    lines = [
        f"• <code>{h(u['login'])}</code> · {u['requests']} запр. · {h(u['reg_ip'])}" + (" · 🚫" if u["is_banned"] else "")
        for u in users
    ]
    await message.answer(
        "🌐 <b>Сайт</b>\n\n"
        f"👥 Пользователей: <b>{s['users']}</b> (+{s['users_24h']} за сутки)\n"
        f"📝 Запросов: <b>{s['requests']}</b> (+{s['requests_24h']} за сутки)\n"
        f"💬 Ответов продавцов: <b>{s['replies']}</b>\n\n"
        "<b>Последние регистрации</b>\n" + ("\n".join(lines) or "—") + "\n\n"
        "<code>/webreset логин</code> — код сброса пароля\n"
        "<code>/webban логин</code> · <code>/webunban логин</code>"
    )


@web_router.message(Command("webreset"))
async def web_reset(message: Message, command: CommandObject) -> None:
    if not await _is_admin(message):
        return
    login = (command.args or "").strip()
    if not login:
        await message.answer("Использование: <code>/webreset логин</code>")
        return
    store, _ = _deps()
    res = await store.create_reset_code(login, message.from_user.id)  # type: ignore[union-attr]
    if not res:
        await message.answer("❌ Пользователь с таким логином не найден.")
        return
    user, code = res
    await message.answer(
        f"🔑 Код сброса для <code>{h(user['login'])}</code>:\n\n<code>{code}</code>\n\n"
        "Действует 30 минут, одноразовый. Перешлите его пользователю — "
        "он вводит логин, код и новый пароль на сайте («Забыли пароль?»)."
    )


async def _ban(message: Message, command: CommandObject, banned: bool) -> None:
    if not await _is_admin(message):
        return
    login = (command.args or "").strip()
    if not login:
        await message.answer(f"Использование: <code>/{'webban' if banned else 'webunban'} логин</code>")
        return
    store, _ = _deps()
    user = await store.set_banned(login, banned)
    if not user:
        await message.answer("❌ Пользователь не найден.")
        return
    await message.answer(f"{'🚫 Заблокирован' if banned else '✅ Разблокирован'}: <code>{h(user['login'])}</code>")


@web_router.message(Command("webban"))
async def web_ban(message: Message, command: CommandObject) -> None:
    await _ban(message, command, True)


@web_router.message(Command("webunban"))
async def web_unban(message: Message, command: CommandObject) -> None:
    await _ban(message, command, False)
