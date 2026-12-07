from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message
from aiogram.client.default import DefaultBotProperties

from app.common.broadcast import run_broadcast
from app.common.config import Config, load_config
from app.common.db import Database
from app.common.polling_compat import TolerantPollingSession
from app.common.keyboards import (
    admin_root_keyboard,
    links_delete_keyboard,
    links_settings_keyboard,
    links_user_keyboard,
)
from app.common.texts import DEFAULT_LINKS_WELCOME
from app.common.utils import chat_id_to_api, chat_title, ensure_bot_admin_for_invites, h

BOT_KEY = "links"
router = Router(name="links")
DB: Database | None = None
OWNER_ID: int = 2223555


def set_deps(db: Database, owner_id: int) -> None:
    global DB, OWNER_ID
    DB = db
    OWNER_ID = owner_id


class LinkStates(StatesGroup):
    waiting_chat_id = State()


def deps(message_or_callback: Message | CallbackQuery) -> tuple[Database, int]:
    if DB is None:
        raise RuntimeError("Database is not initialized")
    return DB, OWNER_ID


async def is_admin_user(event: Message | CallbackQuery) -> bool:
    db, owner_id = deps(event)
    user = event.from_user
    return bool(user and await db.is_admin(user.id, owner_id))


async def admin_required(event: Message | CallbackQuery) -> bool:
    if await is_admin_user(event):
        return True
    if isinstance(event, Message):
        await event.answer("⛔️ Доступ только для админов.")
    else:
        await event.answer("Нет доступа", show_alert=True)
    return False


async def admin_panel_text(db: Database) -> str:
    chats = await db.list_link_chats()
    users = await db.user_count(BOT_KEY)
    settings = await db.get_settings(BOT_KEY)
    exp = "без срока" if settings.expire_seconds == 0 else f"{settings.expire_seconds // 3600} ч."
    request = "включены" if settings.creates_join_request else "выключены"
    limit = "без лимита" if settings.member_limit == 0 else str(settings.member_limit)
    return (
        "🧭 <b>Links Bot · Админка</b>\n\n"
        f"🔹 Чатов/каналов: <b>{len(chats)}</b>\n"
        f"👥 Пользователей: <b>{users}</b>\n"
        f"⏳ Срок ссылки: <b>{exp}</b>\n"
        f"📝 Заявки: <b>{request}</b>\n"
        f"👥 Лимит входов: <b>{limit}</b>\n\n"
        "Команды: /welcome реплаем на приветствие, /rass и /premrass реплаем для рассылки."
    )


@router.message(CommandStart())
async def start(message: Message) -> None:
    db, _ = deps(message)
    if not message.from_user:
        return
    await db.upsert_user(BOT_KEY, message.from_user)
    chats = await db.list_link_chats()
    kb = links_user_keyboard(chats)
    welcome = await db.get_welcome(BOT_KEY)
    if welcome:
        try:
            await message.bot.copy_message(
                chat_id=message.chat.id,
                from_chat_id=welcome["source_chat_id"],
                message_id=welcome["source_message_id"],
                reply_markup=kb,
            )
            return
        except Exception:
            pass
    await message.answer(DEFAULT_LINKS_WELCOME, reply_markup=kb)


@router.message(Command("admin"))
async def admin_command(message: Message) -> None:
    if not await admin_required(message):
        return
    db, _ = deps(message)
    await message.answer(await admin_panel_text(db), reply_markup=admin_root_keyboard("links"))


@router.callback_query(F.data == "links:admin")
async def admin_callback(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    await callback.message.edit_text(await admin_panel_text(db), reply_markup=admin_root_keyboard("links"))  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data == "links:add")
async def add_chat_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await admin_required(callback):
        return
    await state.set_state(LinkStates.waiting_chat_id)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "➕ <b>Добавление чата/канала</b>\n\n"
        "Пришлите ID или @username канала/чата.\n\n"
        "Важно: бот должен быть добавлен туда администратором и иметь право создавать ссылки приглашения.",
    )
    await callback.answer()


@router.message(LinkStates.waiting_chat_id)
async def add_chat_finish(message: Message, state: FSMContext) -> None:
    if not await admin_required(message):
        await state.clear()
        return
    db, _ = deps(message)
    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Пришлите ID или @username текстом.")
        return
    chat_id = chat_id_to_api(raw)
    ok, reason, chat = await ensure_bot_admin_for_invites(message.bot, chat_id)
    if not ok or not chat:
        await message.answer(f"❌ {h(reason)}")
        return
    await db.add_link_chat(str(chat.id), chat_title(chat), chat.type, message.from_user.id)  # type: ignore[union-attr]
    await state.clear()
    await message.answer(
        f"✅ <b>{h(chat_title(chat))}</b> добавлен в список.",
        reply_markup=admin_root_keyboard("links"),
    )


@router.callback_query(F.data == "links:delete_menu")
async def delete_menu(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    chats = await db.list_link_chats()
    if not chats:
        await callback.message.edit_text("Пока нет добавленных чатов/каналов.", reply_markup=admin_root_keyboard("links"))  # type: ignore[union-attr]
    else:
        await callback.message.edit_text("🗑 Выберите, что удалить:", reply_markup=links_delete_keyboard(chats))  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data.startswith("links:delete:"))
async def delete_chat(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    row_id = int(callback.data.rsplit(":", 1)[1])  # type: ignore[union-attr]
    row = await db.get_link_chat(row_id)
    await db.delete_link_chat(row_id)
    await callback.answer("Удалено")
    await callback.message.edit_text(  # type: ignore[union-attr]
        f"✅ Удалено: <b>{h(row.title if row else row_id)}</b>",
        reply_markup=admin_root_keyboard("links"),
    )


@router.callback_query(F.data == "links:settings")
async def link_settings(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    settings = await db.get_settings(BOT_KEY)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🔗 <b>Глобальные настройки ссылок</b>\n\n"
        "Эти параметры применяются ко всем новым ссылкам, которые выдаёт бот.",
        reply_markup=links_settings_keyboard(settings),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("links:set_exp:"))
async def set_expire(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    seconds = int(callback.data.rsplit(":", 1)[1])  # type: ignore[union-attr]
    await db.set_setting(BOT_KEY, "expire_seconds", seconds)
    await link_settings(callback)


@router.callback_query(F.data == "links:toggle_join")
async def toggle_join(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    settings = await db.get_settings(BOT_KEY)
    await db.set_setting(BOT_KEY, "creates_join_request", not settings.creates_join_request)
    await link_settings(callback)


@router.callback_query(F.data.startswith("links:set_limit:"))
async def set_limit(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    limit = int(callback.data.rsplit(":", 1)[1])  # type: ignore[union-attr]
    await db.set_setting(BOT_KEY, "member_limit", limit)
    await link_settings(callback)


@router.callback_query(F.data == "links:welcome_help")
async def welcome_help(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    await callback.message.edit_text(  # type: ignore[union-attr]
        "👋 <b>Настройка приветствия</b>\n\n"
        "1. Отправьте в этот чат красивое приветственное сообщение.\n"
        "2. Можно с фото, видео, документом, GIF, кнопки бота добавятся отдельно.\n"
        "3. Ответьте на него командой <code>/welcome</code>.\n\n"
        "После этого /start будет копировать это сообщение пользователю и подставлять кнопки чатов.",
        reply_markup=admin_root_keyboard("links"),
    )
    await callback.answer()


@router.message(Command("welcome"))
async def set_welcome(message: Message) -> None:
    if not await admin_required(message):
        return
    if not message.reply_to_message:
        await message.answer("Сделайте /welcome реплаем на сообщение-приветствие.")
        return
    db, _ = deps(message)
    src = message.reply_to_message
    preview = src.text or src.caption or f"media:{src.content_type}"
    await db.set_welcome(BOT_KEY, src.chat.id, src.message_id, preview[:250], message.from_user.id)  # type: ignore[union-attr]
    await message.answer("✅ Приветствие сохранено. Фото/видео/медиа тоже будут копироваться.")


@router.callback_query(F.data.startswith("links:get:"))
async def get_link(callback: CallbackQuery) -> None:
    db, _ = deps(callback)
    if callback.from_user:
        await db.upsert_user(BOT_KEY, callback.from_user)
    row_id = int(callback.data.rsplit(":", 1)[1])  # type: ignore[union-attr]
    row = await db.get_link_chat(row_id)
    if not row:
        await callback.answer("Этот чат уже удалён", show_alert=True)
        return
    settings = await db.get_settings(BOT_KEY)
    expire_date = None
    if settings.expire_seconds > 0:
        expire_date = datetime.now(timezone.utc) + timedelta(seconds=settings.expire_seconds)
    try:
        invite = await callback.bot.create_chat_invite_link(
            chat_id=chat_id_to_api(row.chat_id),
            name=f"linksbot:{callback.from_user.id}",
            expire_date=expire_date,
            member_limit=None if (settings.member_limit == 0 or settings.creates_join_request) else settings.member_limit,
            creates_join_request=settings.creates_join_request,
        )
    except TelegramBadRequest as exc:
        await callback.message.answer(  # type: ignore[union-attr]
            "❌ Не получилось создать ссылку. Проверьте, что бот всё ещё админ в этом чате и имеет право приглашать пользователей."
        )
        await callback.answer()
        return

    ttl = "без срока" if settings.expire_seconds == 0 else f"{settings.expire_seconds // 3600} ч."
    request_note = "\n📝 Вход будет через заявку на вступление." if settings.creates_join_request else ""
    await callback.message.answer(  # type: ignore[union-attr]
        f"🔗 <b>{h(row.title)}</b>\n\n"
        f"Ваша ссылка: {invite.invite_link}\n"
        f"⏳ Срок: <b>{ttl}</b>{request_note}"
    )
    await callback.answer("Ссылка создана")


@router.message(Command("addadmin"))
async def add_admin(message: Message, command: CommandObject) -> None:
    if not await admin_required(message):
        return
    db, owner_id = deps(message)
    raw = (command.args or "").strip()
    if not raw and message.reply_to_message and message.reply_to_message.from_user:
        raw = str(message.reply_to_message.from_user.id)
    try:
        new_id = int(raw)
    except ValueError:
        await message.answer("Использование: <code>/addadmin 123456</code> или реплаем на сообщение пользователя.")
        return
    if new_id == owner_id:
        await message.answer("Главный админ уже имеет полный доступ и не показывается в списке.")
        return
    await db.add_admin(new_id, message.from_user.id)  # type: ignore[union-attr]
    await message.answer(f"✅ Админ <code>{new_id}</code> добавлен.")


@router.message(Command("deladmin"))
async def del_admin(message: Message, command: CommandObject) -> None:
    if not await admin_required(message):
        return
    db, owner_id = deps(message)
    raw = (command.args or "").strip()
    if not raw:
        await message.answer("Использование: <code>/deladmin 123456</code>")
        return
    try:
        admin_id = int(raw)
    except ValueError:
        await message.answer("ID должен быть числом.")
        return
    if admin_id == owner_id:
        await message.answer("Главного админа удалить нельзя.")
        return
    await db.remove_admin(admin_id)
    await message.answer(f"✅ Админ <code>{admin_id}</code> удалён.")


@router.message(Command("admins"))
async def admins(message: Message) -> None:
    if not await admin_required(message):
        return
    db, _ = deps(message)
    ids = await db.list_admins()
    text = "👑 <b>Админы</b>\n\n" + ("\n".join(f"• <code>{x}</code>" for x in ids) if ids else "Пока список пуст. Главный админ скрыт.")
    await message.answer(text)


@router.callback_query(F.data == "links:admins_help")
async def admins_help(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    await callback.message.edit_text(  # type: ignore[union-attr]
        "👑 <b>Админы</b>\n\n"
        "<code>/addadmin 123456</code> — добавить\n"
        "<code>/deladmin 123456</code> — удалить\n"
        "<code>/admins</code> — список\n\n"
        "Главный админ из OWNER_ID скрыт и не удаляется.",
        reply_markup=admin_root_keyboard("links"),
    )
    await callback.answer()


@router.message(Command("profile"))
async def profile(message: Message, command: CommandObject) -> None:
    if not await admin_required(message):
        return
    db, _ = deps(message)
    raw = (command.args or "").strip()
    if not raw and message.reply_to_message and message.reply_to_message.from_user:
        raw = str(message.reply_to_message.from_user.id)
    try:
        user_id = int(raw)
    except ValueError:
        await message.answer("Использование: <code>/profile 123456</code> или реплаем на пользователя.")
        return
    data = await db.get_user_profile(BOT_KEY, user_id)
    if not data:
        await message.answer("Профиль не найден в базе этого бота.")
        return
    user = data["user"]
    usernames = ", ".join("@" + x["username"] if x["username"] else "—" for x in data["usernames"][:5]) or "—"
    names = ", ".join(x["display_name"] or "—" for x in data["names"][:5]) or "—"
    await message.answer(
        "🪪 <b>Профиль пользователя</b>\n\n"
        f"ID: <code>{user['user_id']}</code>\n"
        f"Имя: <b>{h(user['first_name'])} {h(user['last_name'])}</b>\n"
        f"Username: {('@' + h(user['username'])) if user['username'] else '—'}\n"
        f"Язык: <code>{h(user['language_code'])}</code>\n"
        f"Первый визит: <code>{h(user['first_seen'])}</code>\n"
        f"Последний визит: <code>{h(user['last_seen'])}</code>\n"
        f"Заблокировал: <b>{'да' if user['is_blocked'] else 'нет'}</b>\n\n"
        f"История username: {h(usernames)}\n"
        f"История имён: {h(names)}"
    )


@router.callback_query(F.data == "links:broadcast_help")
async def broadcast_help(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    await callback.message.edit_text(  # type: ignore[union-attr]
        "📣 <b>Рассылки</b>\n\n"
        "<code>/rass</code> реплаем — сообщение копируется пользователям без автора.\n"
        "<code>/premrass</code> реплаем — сообщение пересылается с автором.\n\n"
        "Поддерживаются фото, видео, документы и обычный текст.",
        reply_markup=admin_root_keyboard("links"),
    )
    await callback.answer()


@router.message(Command("rass"))
async def rass(message: Message) -> None:
    if not await admin_required(message):
        return
    if not message.reply_to_message:
        await message.answer("Сделайте /rass реплаем на сообщение для рассылки.")
        return
    db, _ = deps(message)
    status = await message.answer("📣 Подготовка рассылки...")
    total, ok, fail = await run_broadcast(
        bot=message.bot,
        db=db,
        bot_key=BOT_KEY,
        admin_id=message.from_user.id,  # type: ignore[union-attr]
        source_message=message.reply_to_message,
        mode="copy",
        status_message=status,
    )
    await status.edit_text(f"✅ Рассылка завершена.\nВсего: {total}\nДоставлено: {ok}\nОшибок: {fail}")


@router.message(Command("premrass"))
async def premrass(message: Message) -> None:
    if not await admin_required(message):
        return
    if not message.reply_to_message:
        await message.answer("Сделайте /premrass реплаем на сообщение для пересылки с автором.")
        return
    db, _ = deps(message)
    status = await message.answer("📣 Подготовка премиум-рассылки...")
    total, ok, fail = await run_broadcast(
        bot=message.bot,
        db=db,
        bot_key=BOT_KEY,
        admin_id=message.from_user.id,  # type: ignore[union-attr]
        source_message=message.reply_to_message,
        mode="forward",
        status_message=status,
    )
    await status.edit_text(f"✅ Пересылка завершена.\nВсего: {total}\nДоставлено: {ok}\nОшибок: {fail}")


async def main() -> None:
    cfg: Config = load_config(require_links=True)
    db = Database(cfg.db_path)
    await db.init()
    bot = Bot(
        cfg.links_bot_token,
        session=TolerantPollingSession(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    set_deps(db, cfg.owner_id)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
