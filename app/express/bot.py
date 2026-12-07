from __future__ import annotations

import asyncio

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message

from app.common.broadcast import run_broadcast
from app.common.config import Config, load_config
from app.common.db import Database
from app.common.keyboards import admin_root_keyboard, express_first_keyboard
from app.common.texts import EXPRESS_ACK, EXPRESS_NO_CHAT
from app.common.utils import chat_id_to_api, chat_title, ensure_bot_can_send, h
from app.common.web_store import WebStore
from app.express.web_bridge import handle_web_reply, outbox_loop, set_web_deps, web_router

BOT_KEY = "express"
router = Router(name="express")
DB: Database | None = None
OWNER_ID: int = 2223555


def set_deps(db: Database, owner_id: int) -> None:
    global DB, OWNER_ID
    DB = db
    OWNER_ID = owner_id


class ExpressStates(StatesGroup):
    waiting_operator_chat = State()


def deps(event: Message | CallbackQuery) -> tuple[Database, int]:
    if DB is None:
        raise RuntimeError("Database is not initialized")
    return DB, OWNER_ID


async def admin_required(event: Message | CallbackQuery) -> bool:
    db, owner_id = deps(event)
    user = event.from_user
    if user and await db.is_admin(user.id, owner_id):
        return True
    if isinstance(event, Message):
        await event.answer("⛔️ Доступ только для админов.")
    else:
        await event.answer("Нет доступа", show_alert=True)
    return False


async def admin_panel_text(db: Database) -> str:
    chat_id = await db.get_operator_chat_id()
    users = await db.user_count(BOT_KEY)
    settings = await db.get_settings(BOT_KEY)
    first_count = len(await db.list_first_messages())
    return (
        "⚡️ <b>Express Bot · Админка</b>\n\n"
        f"💬 Чат Express: <code>{h(chat_id or 'не выбран')}</code>\n"
        f"👥 Пользователей: <b>{users}</b>\n"
        f"🥇 Первых сообщений: <b>{first_count}</b>\n"
        f"🤖 Авто-первые: <b>{'вкл' if settings.first_messages_enabled else 'выкл'}</b>\n"
        f"🔒 Закреплять первого оператора: <b>{'да' if settings.lock_first_operator else 'нет'}</b>\n\n"
        "Команды: /firstadd, /firstclear, /rass, /premrass, /addadmin."
    )


async def _relay_user_message_to_express_chat(message: Message, db: Database) -> bool:
    """Пересылает в чат Express оригинальное сообщение пользователя без карточек и служебных заголовков."""
    if not message.from_user:
        return False
    operator_chat_id = await db.get_operator_chat_id()
    if not operator_chat_id:
        return False

    ticket = await db.get_or_create_ticket(message.from_user.id)
    try:
        forwarded = await message.bot.forward_message(
            chat_id=chat_id_to_api(operator_chat_id),
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
    except Exception:
        return False

    await db.map_express_message(forwarded.message_id, message.from_user.id, ticket["id"], message.message_id)
    return True


def _operator_signature_html(message: Message) -> str:
    user = message.from_user
    if not user:
        return "@operator"
    if user.username:
        return f"@{h(user.username)}"
    display_name = " ".join(x for x in [user.first_name, user.last_name] if x).strip()
    if display_name:
        return h(display_name)
    return f"ID {user.id}"


async def _send_operator_reply_to_user(message: Message, user_id: int) -> None:
    """Отправляет ответ оператора пользователю и добавляет подпись отвечающего снизу."""
    signature = _operator_signature_html(message)

    if message.text:
        html_text = getattr(message, "html_text", None) or h(message.text)
        await message.bot.send_message(chat_id=user_id, text=f"{html_text}\n\n{signature}")
        return

    html_caption = getattr(message, "html_caption", None) or h(message.caption or "")
    signed_caption = f"{html_caption}\n\n{signature}" if html_caption else signature

    try:
        await message.bot.copy_message(
            chat_id=user_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
            caption=signed_caption,
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        await message.bot.copy_message(
            chat_id=user_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        await message.bot.send_message(chat_id=user_id, text=signature)


@router.message(CommandStart())
async def start(message: Message) -> None:
    db, _ = deps(message)
    if not message.from_user:
        return
    await db.upsert_user(BOT_KEY, message.from_user)
    await message.answer(
        "⚡️ <b>Официальный бот связи с операторами.</b>\n\n"
        "Напишите сюда ваш вопрос одним или несколькими сообщениями. Я передам его доверенным операторам, а ответ придёт прямо в этот диалог."
    )
    await _relay_user_message_to_express_chat(message, db)


@router.message(Command("admin"))
async def admin_command(message: Message) -> None:
    if not await admin_required(message):
        return
    db, _ = deps(message)
    await message.answer(await admin_panel_text(db), reply_markup=admin_root_keyboard("express"))


@router.callback_query(F.data == "express:admin")
async def admin_callback(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    await callback.message.edit_text(await admin_panel_text(db), reply_markup=admin_root_keyboard("express"))  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data == "express:set_chat")
async def set_chat_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await admin_required(callback):
        return
    await state.set_state(ExpressStates.waiting_operator_chat)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "💬 <b>Чат Express</b>\n\n"
        "Пришлите ID группы/супергруппы или @username, куда бот будет отправлять сообщения пользователей.\n\n"
        "Операторы отвечают пользователю реплаем на сообщение, которое бот прислал в этот чат.",
    )
    await callback.answer()


@router.message(ExpressStates.waiting_operator_chat)
async def set_chat_finish(message: Message, state: FSMContext) -> None:
    if not await admin_required(message):
        await state.clear()
        return
    db, _ = deps(message)
    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Пришлите ID или @username текстом.")
        return
    chat_id = chat_id_to_api(raw)
    ok, reason, chat = await ensure_bot_can_send(message.bot, chat_id)
    if not ok or not chat:
        await message.answer(f"❌ {h(reason)}")
        return
    await db.set_operator_chat_id(str(chat.id))
    await state.clear()
    await message.answer(
        f"✅ Чат Express установлен: <b>{h(chat_title(chat))}</b>\n\n"
        "Совет: добавьте бота админом в чат Express, чтобы ответы и сервисные уведомления работали стабильнее.",
        reply_markup=admin_root_keyboard("express"),
    )


@router.callback_query(F.data == "express:first_menu")
async def first_menu(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    settings = await db.get_settings(BOT_KEY)
    first_count = len(await db.list_first_messages())
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🥇 <b>Первые сообщения владельца</b>\n\n"
        "Это красивый автопакет, который бот отправит пользователю перед первым ответом оператора. "
        "Пока операторы борются за первый ответ, пользователь сначала получает подготовленные сообщения владельца.\n\n"
        f"Сейчас сохранено: <b>{first_count}</b>\n\n"
        "Команды:\n"
        "<code>/firstadd</code> реплаем — добавить сообщение в автопакет\n"
        "<code>/firstclear</code> — очистить автопакет\n"
        "<code>/firstlist</code> — показать количество",
        reply_markup=express_first_keyboard(settings),
    )
    await callback.answer()


@router.callback_query(F.data == "express:operator_mode")
async def operator_mode(callback: CallbackQuery) -> None:
    await first_menu(callback)


@router.callback_query(F.data == "express:toggle_first")
async def toggle_first(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    settings = await db.get_settings(BOT_KEY)
    await db.set_setting(BOT_KEY, "first_messages_enabled", not settings.first_messages_enabled)
    await first_menu(callback)


@router.callback_query(F.data == "express:toggle_lock")
async def toggle_lock(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    db, _ = deps(callback)
    settings = await db.get_settings(BOT_KEY)
    await db.set_setting(BOT_KEY, "lock_first_operator", not settings.lock_first_operator)
    await first_menu(callback)


@router.message(Command("firstadd"))
async def first_add(message: Message) -> None:
    if not await admin_required(message):
        return
    if not message.reply_to_message:
        await message.answer("Сделайте /firstadd реплаем на сообщение, которое нужно отправлять пользователю перед первым ответом оператора.")
        return
    db, _ = deps(message)
    src = message.reply_to_message
    await db.add_first_message(src.chat.id, src.message_id, message.from_user.id)  # type: ignore[union-attr]
    await message.answer("✅ Сообщение добавлено в автопакет первых сообщений.")


@router.message(Command("firstclear"))
async def first_clear(message: Message) -> None:
    if not await admin_required(message):
        return
    db, _ = deps(message)
    await db.clear_first_messages()
    await message.answer("✅ Автопакет первых сообщений очищен.")


@router.message(Command("firstlist"))
async def first_list(message: Message) -> None:
    if not await admin_required(message):
        return
    db, _ = deps(message)
    rows = await db.list_first_messages()
    await message.answer(f"🥇 В автопакете первых сообщений: <b>{len(rows)}</b>")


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


@router.callback_query(F.data == "express:admins_help")
async def admins_help(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    await callback.message.edit_text(  # type: ignore[union-attr]
        "👑 <b>Админы</b>\n\n"
        "<code>/addadmin 123456</code> — добавить\n"
        "<code>/deladmin 123456</code> — удалить\n"
        "<code>/admins</code> — список\n\n"
        "Главный админ из OWNER_ID скрыт.",
        reply_markup=admin_root_keyboard("express"),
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


@router.callback_query(F.data == "express:broadcast_help")
async def broadcast_help(callback: CallbackQuery) -> None:
    if not await admin_required(callback):
        return
    await callback.message.edit_text(  # type: ignore[union-attr]
        "📣 <b>Рассылки</b>\n\n"
        "<code>/rass</code> реплаем — копировать всем пользователям бота без автора.\n"
        "<code>/premrass</code> реплаем — переслать всем с автором.\n\n"
        "Можно запускать из отдельного маленького админ-чата, куда добавлен бот.",
        reply_markup=admin_root_keyboard("express"),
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


async def _send_first_messages_if_needed(message: Message, ticket: dict, db: Database) -> None:
    settings = await db.get_settings(BOT_KEY)
    if ticket.get("first_response_sent") or not settings.first_messages_enabled:
        return
    rows = await db.list_first_messages()
    for row in rows:
        try:
            await message.bot.copy_message(
                chat_id=ticket["user_id"],
                from_chat_id=row["source_chat_id"],
                message_id=row["source_message_id"],
            )
            await asyncio.sleep(0.15)
        except Exception:
            continue


@router.message(F.chat.type.in_({"group", "supergroup"}))
async def operator_reply(message: Message) -> None:
    db, _ = deps(message)
    operator_chat_id = await db.get_operator_chat_id()
    if not operator_chat_id or str(message.chat.id) != str(operator_chat_id):
        return
    if not message.reply_to_message or not message.from_user or message.from_user.is_bot:
        return
    # Реплай на запрос с сайта: ответ сохраняется в базу и показывается покупателю на сайте.
    if await handle_web_reply(message):
        return
    mapping = await db.get_express_mapping(message.reply_to_message.message_id)
    if not mapping:
        return
    ticket = await db.get_ticket(mapping["ticket_id"])
    if not ticket:
        return
    settings = await db.get_settings(BOT_KEY)
    assigned = ticket.get("assigned_operator_id")
    if settings.lock_first_operator and assigned and int(assigned) != message.from_user.id:
        await message.reply(
            f"🔒 Диалог уже закреплён за оператором <code>{assigned}</code>. "
            "Админ может выключить закрепление в /admin."
        )
        return
    await _send_first_messages_if_needed(message, ticket, db)
    try:
        await _send_operator_reply_to_user(message, mapping["user_id"])
    except Exception:
        await message.reply("⚠️ Не удалось доставить ответ пользователю. Возможно, он заблокировал бота.")
        await db.mark_user_blocked(BOT_KEY, mapping["user_id"])
        return
    if not ticket.get("first_response_sent"):
        await db.mark_first_response(ticket["id"], message.from_user.id)
    else:
        await db.assign_ticket(ticket["id"], message.from_user.id)
    if hasattr(message, "react"):
        try:
            await message.react([{ "type": "emoji", "emoji": "✅" }])
        except Exception:
            pass


@router.message(F.chat.type == "private")
async def user_message(message: Message) -> None:
    if message.text and message.text.startswith("/"):
        return
    db, _ = deps(message)
    if not message.from_user:
        return
    await db.upsert_user(BOT_KEY, message.from_user)
    operator_chat_id = await db.get_operator_chat_id()
    if not operator_chat_id:
        await message.answer(EXPRESS_NO_CHAT)
        return
    sent = await _relay_user_message_to_express_chat(message, db)
    if not sent:
        await message.answer("⚠️ Не получилось отправить сообщение в чат Express. Админу нужно проверить настройки чата.")
        return
    await message.answer(EXPRESS_ACK)


async def main() -> None:
    cfg: Config = load_config(require_express=True)
    db = Database(cfg.db_path)
    await db.init()
    bot = Bot(cfg.express_bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    set_deps(db, cfg.owner_id)
    store = WebStore(cfg.db_path)
    await store.init()
    set_web_deps(store, db, cfg.owner_id, cfg.web_media_dir)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(web_router)  # раньше основного: иначе /web* в группе съест operator_reply
    dp.include_router(router)
    outbox = asyncio.create_task(outbox_loop(bot))
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        outbox.cancel()


if __name__ == "__main__":
    asyncio.run(main())
