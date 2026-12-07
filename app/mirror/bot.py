from __future__ import annotations

import asyncio
import secrets
import string
from dataclasses import asdict

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message

from app.common.config import Config, load_config
from app.common.utils import h
from app.mirror.db import MirrorDatabase, UserBots
from app.mirror.keyboards import (
    admin_keyboard,
    back_admin_keyboard,
    back_user_keyboard,
    locked_keyboard,
    tokens_keyboard,
    user_keyboard,
    users_keyboard,
)
from app.mirror.processes import ProcessManager

router = Router(name="mirror")
DB: MirrorDatabase | None = None
PM: ProcessManager | None = None
OWNER_ID = 2223555


class MirrorStates(StatesGroup):
    activation_key = State()
    link_token = State()
    express_token = State()
    both_tokens = State()
    revoke_user = State()
    restore_user = State()
    grant_user = State()
    revoke_key = State()


def deps() -> tuple[MirrorDatabase, ProcessManager, int]:
    if DB is None or PM is None:
        raise RuntimeError("Mirror deps are not initialized")
    return DB, PM, OWNER_ID


def clean_token(value: str) -> str:
    return value.strip().replace("<code>", "").replace("</code>", "").strip(" `\n\t\r\"'")


def mask_token(token: str | None) -> str:
    if not token:
        return "не задан"
    if len(token) <= 12:
        return "••••"
    return f"{token[:8]}…{token[-6:]}"


def make_key() -> str:
    alphabet = string.ascii_uppercase + string.digits
    chunks = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)]
    return "VMP-" + "-".join(chunks)


async def validate_bot_token(token: str) -> tuple[bool, int | None, str | None, str]:
    bot = Bot(token)
    try:
        me = await bot.get_me()
        if not me.is_bot:
            return False, None, None, "Токен принадлежит не боту."
        return True, me.id, me.username, me.first_name or me.username or str(me.id)
    except TelegramAPIError as exc:
        return False, None, None, f"Telegram не принял токен: {exc.__class__.__name__}"
    except Exception as exc:
        return False, None, None, f"Не удалось проверить токен: {exc}"
    finally:
        try:
            await bot.session.close()
        except Exception:
            pass


async def is_owner(message_or_callback: Message | CallbackQuery) -> bool:
    return bool(message_or_callback.from_user and message_or_callback.from_user.id == OWNER_ID)


async def is_active_access(user_id: int) -> bool:
    db, _, owner_id = deps()
    return await db.is_active_user(user_id, owner_id)


async def access_required(event: Message | CallbackQuery) -> bool:
    db, _, owner_id = deps()
    user = event.from_user
    if user and await db.is_active_user(user.id, owner_id):
        return True
    if isinstance(event, Message):
        await event.answer(
            "🔐 <b>Доступ закрыт</b>\n\n"
            "Этот бот работает только по ключу. Нажмите кнопку ниже и введите ключ доступа.",
            reply_markup=locked_keyboard(),
        )
    else:
        await event.answer("Нужен ключ доступа", show_alert=True)
    return False


async def owner_required(event: Message | CallbackQuery) -> bool:
    if await is_owner(event):
        return True
    if isinstance(event, Message):
        await event.answer("⛔️ Это меню только для главного админа.")
    else:
        await event.answer("Только главный админ", show_alert=True)
    return False


def bots_have_any_token(bots: UserBots | None) -> bool:
    return bool(bots and (bots.links_token or bots.express_token))


def bot_line(title: str, token: str | None, username: str | None, alive: bool | None = None) -> str:
    state = "🟢 запущен" if alive else "⚪️ остановлен"
    if alive is None:
        state = "—"
    uname = f"@{h(username)}" if username else "не задан"
    return f"{title}: <b>{uname}</b> · <code>{h(mask_token(token))}</code> · {state}"


async def user_panel_text(user_id: int) -> str:
    db, pm, _ = deps()
    user = await db.get_user(user_id)
    bots = await db.get_bots(user_id)
    states = {x.kind: x for x in pm.states(user_id)}
    access = "🟢 активен" if user and user.status == "active" else "🔴 отключён"
    links_alive = states["links"].alive
    express_alive = states["express"].alive
    text = (
        "🪞 <b>Mirror Hub</b>\n\n"
        f"Доступ: <b>{access}</b>\n"
        f"Ваш ID: <code>{user_id}</code>\n\n"
    )
    if bots:
        text += bot_line("🔗 Link", bots.links_token, bots.links_username, links_alive) + "\n"
        text += bot_line("⚡️ Express", bots.express_token, bots.express_username, express_alive) + "\n"
        if bots.last_error:
            text += f"\n⚠️ Последняя ошибка: <code>{h(bots.last_error[:300])}</code>\n"
    else:
        text += "Токены ещё не заданы.\n"
    text += "\nАдминами в ваших копиях будут вы и <code>2223555</code>."
    return text


async def send_or_edit_panel(target: Message | CallbackQuery) -> None:
    db, pm, _ = deps()
    user_id = target.from_user.id
    bots = await db.get_bots(user_id)
    markup = user_keyboard(has_any_token=bots_have_any_token(bots), is_running=pm.any_alive(user_id))
    text = await user_panel_text(user_id)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=markup)  # type: ignore[union-attr]
        await target.answer()
    else:
        await target.answer(text, reply_markup=markup)


async def admin_panel_text() -> str:
    db, pm, _ = deps()
    stats = await db.stats()
    startable = await db.list_startable_users()
    running = sum(1 for row in startable if pm.any_alive(row.user_id))
    return (
        "👑 <b>Mirror Hub · Главная админка</b>\n\n"
        f"🔑 Ключей всего: <b>{stats['keys_total']}</b>\n"
        f"🆕 Свободных ключей: <b>{stats['keys_fresh']}</b>\n"
        f"🟢 Активных пользователей: <b>{stats['users_active']}</b>\n"
        f"🔴 Отключённых: <b>{stats['users_revoked']}</b>\n"
        f"🧩 С токенами: <b>{stats['with_tokens']}</b>\n"
        f"🚀 Запущено зеркал: <b>{running}</b>\n\n"
        "Схема: ключ → пользователь вводит Link/Express токены → мастер поднимает его личные копии. "
        "Вы в любой момент можете забрать доступ и остановить копии."
    )


async def show_admin_panel(target: Message | CallbackQuery) -> None:
    text = await admin_panel_text()
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=admin_keyboard())  # type: ignore[union-attr]
        await target.answer()
    else:
        await target.answer(text, reply_markup=admin_keyboard())


async def save_token_flow(message: Message, kind: str, token: str) -> None:
    db, pm, _ = deps()
    user_id = message.from_user.id
    token = clean_token(token)
    ok, bot_id, username, label = await validate_bot_token(token)
    if not ok or not bot_id:
        await message.answer(f"❌ {h(label)}")
        return
    pm.stop_kind(user_id, kind)
    await db.set_token(user_id, kind, token, bot_id, username)
    await pm.ensure_tenant_db(user_id, active_admin=True)
    await message.answer(f"✅ {h(label)} сохранён как <b>{'Link' if kind == 'links' else 'Express'}</b>.")


async def parse_user_id(raw: str) -> int | None:
    raw = raw.strip().replace("/", "")
    try:
        return int(raw)
    except ValueError:
        return None


@router.message(CommandStart())
async def start(message: Message) -> None:
    db, _, owner_id = deps()
    if not message.from_user:
        return
    if message.from_user.id == owner_id:
        await show_admin_panel(message)
        return
    if await db.is_active_user(message.from_user.id, owner_id):
        await send_or_edit_panel(message)
        return
    await message.answer(
        "🪞 <b>Mirror Hub</b>\n\n"
        "Здесь клиент вводит свои токены Link/Express, а система создаёт его личные версии ботов.\n\n"
        "Чтобы начать, активируйте одноразовый ключ доступа.",
        reply_markup=locked_keyboard(),
    )


@router.message(Command("panel"))
async def panel_command(message: Message) -> None:
    if not await access_required(message):
        return
    await send_or_edit_panel(message)


@router.message(Command("admin"))
async def admin_command(message: Message) -> None:
    if not await owner_required(message):
        return
    await show_admin_panel(message)


@router.callback_query(F.data == "m:panel")
async def panel_callback(callback: CallbackQuery) -> None:
    if not await access_required(callback):
        return
    await send_or_edit_panel(callback)


@router.callback_query(F.data == "m:activate")
async def activate_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(MirrorStates.activation_key)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🔑 <b>Активация доступа</b>\n\n"
        "Отправьте ключ одним сообщением. Пример: <code>VMP-ABCD-1234-WXYZ</code>",
        reply_markup=back_user_keyboard(),
    )
    await callback.answer()


@router.message(MirrorStates.activation_key)
async def activate_finish(message: Message, state: FSMContext) -> None:
    db, _, _ = deps()
    if not message.from_user:
        return
    ok, text = await db.claim_key(message.text or "", message.from_user)
    await state.clear()
    if not ok:
        await message.answer(f"❌ {h(text)}", reply_markup=locked_keyboard())
        return
    await db.log_event("activate_key", user_id=message.from_user.id, created_by=message.from_user.id)
    await message.answer(f"✅ {h(text)}")
    await send_or_edit_panel(message)


@router.callback_query(F.data == "m:about")
async def about(callback: CallbackQuery) -> None:
    await callback.message.edit_text(  # type: ignore[union-attr]
        "📘 <b>Что делает Mirror Hub</b>\n\n"
        "1. Главный админ создаёт ключ доступа.\n"
        "2. Пользователь активирует ключ.\n"
        "3. Пользователь вводит токены своих Link/Express ботов из BotFather.\n"
        "4. Система запускает отдельные копии этих ботов с отдельной базой.\n"
        "5. Админы копий: сам пользователь и <code>2223555</code>.\n\n"
        "Без ключа ботом пользоваться нельзя.",
        reply_markup=locked_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "m:tokens")
async def tokens_menu(callback: CallbackQuery) -> None:
    if not await access_required(callback):
        return
    db, _, _ = deps()
    bots = await db.get_bots(callback.from_user.id)
    text = (
        "🔑 <b>Токены зеркала</b>\n\n"
        f"🔗 Link: <code>{h(mask_token(bots.links_token if bots else None))}</code>"
        f" {('@' + h(bots.links_username)) if bots and bots.links_username else ''}\n"
        f"⚡️ Express: <code>{h(mask_token(bots.express_token if bots else None))}</code>"
        f" {('@' + h(bots.express_username)) if bots and bots.express_username else ''}\n\n"
        "Токены берутся у @BotFather. После ввода можно сразу запускать зеркало."
    )
    await callback.message.edit_text(text, reply_markup=tokens_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data == "m:set:links")
async def set_links_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await access_required(callback):
        return
    await state.set_state(MirrorStates.link_token)
    await callback.message.edit_text("🔗 Отправьте токен <b>Link</b> бота одним сообщением.", reply_markup=back_user_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.message(MirrorStates.link_token)
async def set_links_finish(message: Message, state: FSMContext) -> None:
    if not await access_required(message):
        await state.clear()
        return
    await save_token_flow(message, "links", message.text or "")
    await state.clear()
    await send_or_edit_panel(message)


@router.callback_query(F.data == "m:set:express")
async def set_express_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await access_required(callback):
        return
    await state.set_state(MirrorStates.express_token)
    await callback.message.edit_text("⚡️ Отправьте токен <b>Express</b> бота одним сообщением.", reply_markup=back_user_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.message(MirrorStates.express_token)
async def set_express_finish(message: Message, state: FSMContext) -> None:
    if not await access_required(message):
        await state.clear()
        return
    await save_token_flow(message, "express", message.text or "")
    await state.clear()
    await send_or_edit_panel(message)


@router.callback_query(F.data == "m:set:both")
async def set_both_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await access_required(callback):
        return
    await state.set_state(MirrorStates.both_tokens)
    await callback.message.edit_text(  # type: ignore[union-attr]
        "🧩 Отправьте оба токена двумя строками:\n\n"
        "<code>LINK_TOKEN\nEXPRESS_TOKEN</code>\n\n"
        "Первая строка — Link, вторая — Express.",
        reply_markup=back_user_keyboard(),
    )
    await callback.answer()


@router.message(MirrorStates.both_tokens)
async def set_both_finish(message: Message, state: FSMContext) -> None:
    if not await access_required(message):
        await state.clear()
        return
    lines = [x.strip() for x in (message.text or "").splitlines() if x.strip()]
    if len(lines) < 2:
        await message.answer("Нужно отправить два токена: первая строка Link, вторая Express.")
        return
    await save_token_flow(message, "links", lines[0])
    await save_token_flow(message, "express", lines[1])
    await state.clear()
    await send_or_edit_panel(message)


@router.callback_query(F.data == "m:clear_tokens")
async def clear_tokens(callback: CallbackQuery) -> None:
    if not await access_required(callback):
        return
    db, pm, _ = deps()
    await pm.stop_user(callback.from_user.id)
    await db.clear_tokens(callback.from_user.id)
    await callback.message.edit_text("🧹 Токены удалены, зеркало остановлено.", reply_markup=back_user_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data.in_({"m:start", "m:restart"}))
async def start_user_bots(callback: CallbackQuery) -> None:
    if not await access_required(callback):
        return
    db, pm, _ = deps()
    bots = await db.get_bots(callback.from_user.id)
    if not bots:
        await callback.answer("Сначала введите токены", show_alert=True)
        return
    ok, text = await pm.start_user(bots)
    await callback.answer(text, show_alert=not ok)
    await send_or_edit_panel(callback)


@router.callback_query(F.data == "m:stop")
async def stop_user_bots(callback: CallbackQuery) -> None:
    if not await access_required(callback):
        return
    _, pm, _ = deps()
    await pm.stop_user(callback.from_user.id)
    await callback.answer("Зеркало остановлено")
    await send_or_edit_panel(callback)


@router.callback_query(F.data == "m:status")
async def status_callback(callback: CallbackQuery) -> None:
    if not await access_required(callback):
        return
    await send_or_edit_panel(callback)


@router.callback_query(F.data == "m:check")
async def check_tokens(callback: CallbackQuery) -> None:
    if not await access_required(callback):
        return
    db, _, _ = deps()
    bots = await db.get_bots(callback.from_user.id)
    if not bots or not (bots.links_token or bots.express_token):
        await callback.answer("Токены ещё не заданы", show_alert=True)
        return
    parts = []
    if bots.links_token:
        ok, _, username, label = await validate_bot_token(bots.links_token)
        parts.append(f"🔗 Link: {'✅' if ok else '❌'} {('@' + h(username)) if username else h(label)}")
    if bots.express_token:
        ok, _, username, label = await validate_bot_token(bots.express_token)
        parts.append(f"⚡️ Express: {'✅' if ok else '❌'} {('@' + h(username)) if username else h(label)}")
    await callback.message.edit_text("🧪 <b>Проверка токенов</b>\n\n" + "\n".join(parts), reply_markup=back_user_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data == "m:help")
async def help_callback(callback: CallbackQuery) -> None:
    if not await access_required(callback):
        return
    await callback.message.edit_text(  # type: ignore[union-attr]
        "📘 <b>Как запустить зеркало</b>\n\n"
        "1. Создайте два бота в @BotFather: один для Link, второй для Express.\n"
        "2. Нажмите <b>Токены</b> и вставьте токены.\n"
        "3. Нажмите <b>Запустить</b> или <b>Перезапустить зеркало</b>.\n"
        "4. Откройте созданные Link/Express боты и настройте их через /admin.\n\n"
        "В каждой копии права админа автоматически получают вы и <code>2223555</code>. "
        "Главный админ может отключить доступ и остановить зеркало в любой момент.",
        reply_markup=back_user_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "a:panel")
async def admin_panel_callback(callback: CallbackQuery) -> None:
    if not await owner_required(callback):
        return
    await show_admin_panel(callback)


@router.callback_query(F.data.startswith("a:key:"))
async def create_key_callback(callback: CallbackQuery) -> None:
    if not await owner_required(callback):
        return
    db, _, _ = deps()
    count = int(callback.data.rsplit(":", 1)[1])  # type: ignore[union-attr]
    codes: list[str] = []
    for _ in range(count):
        for _ in range(10):
            code = make_key()
            try:
                await db.create_key(code, callback.from_user.id)
                codes.append(code)
                break
            except Exception:
                continue
    await callback.message.edit_text(  # type: ignore[union-attr]
        "✅ <b>Ключи созданы</b>\n\n" + "\n".join(f"<code>{h(x)}</code>" for x in codes),
        reply_markup=back_admin_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("a:keys:"))
async def keys_list(callback: CallbackQuery) -> None:
    if not await owner_required(callback):
        return
    db, _, _ = deps()
    status = callback.data.rsplit(":", 1)[1]  # type: ignore[union-attr]
    rows = await db.list_keys(status if status != "all" else None, limit=30)
    if not rows:
        body = "Пусто."
    else:
        body = "\n".join(
            f"• <code>{h(r['code'])}</code> · {h(r['status'])}" + (f" · user <code>{r['used_by']}</code>" if r.get("used_by") else "")
            for r in rows
        )
    await callback.message.edit_text(f"🔑 <b>Ключи</b>\n\n{body}", reply_markup=back_admin_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data.startswith("a:users:"))
async def users_list(callback: CallbackQuery) -> None:
    if not await owner_required(callback):
        return
    db, pm, _ = deps()
    mode = callback.data.rsplit(":", 1)[1]  # type: ignore[union-attr]
    status = None if mode == "all" else mode
    rows = await db.list_users(status, limit=30)
    if not rows:
        body = "Пользователей пока нет."
    else:
        lines = []
        for r in rows:
            running = "🟢" if pm.any_alive(int(r["user_id"])) else "⚪️"
            links = f"@{r['links_username']}" if r.get("links_username") else "—"
            express = f"@{r['express_username']}" if r.get("express_username") else "—"
            lines.append(
                f"{running} <code>{r['user_id']}</code> · {h(r['status'])} · Link: {h(links)} · Express: {h(express)}"
            )
        body = "\n".join(lines)
    await callback.message.edit_text(f"👥 <b>Пользователи</b>\n\n{body}", reply_markup=users_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data == "a:processes")
async def processes_callback(callback: CallbackQuery) -> None:
    if not await owner_required(callback):
        return
    db, pm, _ = deps()
    rows = await db.list_startable_users()
    if not rows:
        body = "Нет пользователей с токенами."
    else:
        lines = []
        for row in rows[:40]:
            states = pm.states(row.user_id)
            s = " · ".join(f"{x.kind}:{'on' if x.alive else 'off'}" + (f"({x.pid})" if x.pid else "") for x in states)
            lines.append(f"• <code>{row.user_id}</code> — {h(s)}")
        body = "\n".join(lines)
    await callback.message.edit_text(f"🖥 <b>Процессы зеркал</b>\n\n{body}", reply_markup=back_admin_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data == "a:start_all")
async def start_all_callback(callback: CallbackQuery) -> None:
    if not await owner_required(callback):
        return
    _, pm, _ = deps()
    ok, fail = await pm.start_all()
    await callback.answer(f"Запущено: {ok}, ошибок: {fail}", show_alert=True)
    await show_admin_panel(callback)


@router.callback_query(F.data == "a:stop_all")
async def stop_all_callback(callback: CallbackQuery) -> None:
    if not await owner_required(callback):
        return
    _, pm, _ = deps()
    count = await pm.stop_all()
    await callback.answer(f"Остановлено зеркал: {count}", show_alert=True)
    await show_admin_panel(callback)


@router.callback_query(F.data == "a:revoke_user")
async def revoke_user_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await owner_required(callback):
        return
    await state.set_state(MirrorStates.revoke_user)
    await callback.message.edit_text("🚫 Отправьте ID пользователя, у которого нужно забрать доступ.", reply_markup=back_admin_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.message(MirrorStates.revoke_user)
async def revoke_user_finish(message: Message, state: FSMContext) -> None:
    if not await owner_required(message):
        await state.clear()
        return
    db, pm, _ = deps()
    user_id = await parse_user_id(message.text or "")
    if not user_id:
        await message.answer("ID должен быть числом.")
        return
    ok = await db.revoke_user(user_id, message.from_user.id)
    await pm.revoke_runtime(user_id)
    await state.clear()
    await message.answer("✅ Доступ забран, процессы остановлены, админка в копиях снята." if ok else "⚠️ Пользователь не найден.")
    await show_admin_panel(message)


@router.callback_query(F.data == "a:restore_user")
async def restore_user_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await owner_required(callback):
        return
    await state.set_state(MirrorStates.restore_user)
    await callback.message.edit_text("✅ Отправьте ID пользователя, которому нужно вернуть доступ.", reply_markup=back_admin_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.message(MirrorStates.restore_user)
async def restore_user_finish(message: Message, state: FSMContext) -> None:
    if not await owner_required(message):
        await state.clear()
        return
    db, pm, _ = deps()
    user_id = await parse_user_id(message.text or "")
    if not user_id:
        await message.answer("ID должен быть числом.")
        return
    ok = await db.restore_user(user_id, message.from_user.id)
    if ok:
        await pm.ensure_tenant_db(user_id, active_admin=True)
    await state.clear()
    await message.answer("✅ Доступ возвращён." if ok else "⚠️ Пользователь не найден.")
    await show_admin_panel(message)


@router.callback_query(F.data == "a:grant_user")
async def grant_user_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await owner_required(callback):
        return
    await state.set_state(MirrorStates.grant_user)
    await callback.message.edit_text("🎁 Отправьте ID пользователя, которому нужно выдать доступ без ключа.", reply_markup=back_admin_keyboard())  # type: ignore[union-attr]
    await callback.answer()


@router.message(MirrorStates.grant_user)
async def grant_user_finish(message: Message, state: FSMContext) -> None:
    if not await owner_required(message):
        await state.clear()
        return
    db, pm, _ = deps()
    user_id = await parse_user_id(message.text or "")
    if not user_id:
        await message.answer("ID должен быть числом.")
        return
    await db.grant_user(user_id, message.from_user.id, "manual grant")
    await pm.ensure_tenant_db(user_id, active_admin=True)
    await state.clear()
    await message.answer(f"✅ Доступ выдан пользователю <code>{user_id}</code>.")
    await show_admin_panel(message)


@router.message(Command("key"))
async def key_command(message: Message, command: CommandObject) -> None:
    if not await owner_required(message):
        return
    db, _, _ = deps()
    raw = (command.args or "1").strip()
    try:
        count = max(1, min(20, int(raw)))
    except ValueError:
        count = 1
    codes = []
    for _ in range(count):
        code = make_key()
        await db.create_key(code, message.from_user.id)
        codes.append(code)
    await message.answer("✅ <b>Ключи</b>\n\n" + "\n".join(f"<code>{h(x)}</code>" for x in codes))


@router.message(Command("grant"))
async def grant_command(message: Message, command: CommandObject) -> None:
    if not await owner_required(message):
        return
    db, pm, _ = deps()
    user_id = await parse_user_id(command.args or "")
    if not user_id:
        await message.answer("Использование: <code>/grant 123456</code>")
        return
    await db.grant_user(user_id, message.from_user.id, "manual grant")
    await pm.ensure_tenant_db(user_id, active_admin=True)
    await message.answer(f"✅ Доступ выдан: <code>{user_id}</code>")


@router.message(Command("revoke"))
async def revoke_command(message: Message, command: CommandObject) -> None:
    if not await owner_required(message):
        return
    db, pm, _ = deps()
    user_id = await parse_user_id(command.args or "")
    if not user_id:
        await message.answer("Использование: <code>/revoke 123456</code>")
        return
    ok = await db.revoke_user(user_id, message.from_user.id)
    await pm.revoke_runtime(user_id)
    await message.answer("✅ Доступ забран." if ok else "⚠️ Пользователь не найден.")


@router.message(Command("restore"))
async def restore_command(message: Message, command: CommandObject) -> None:
    if not await owner_required(message):
        return
    db, pm, _ = deps()
    user_id = await parse_user_id(command.args or "")
    if not user_id:
        await message.answer("Использование: <code>/restore 123456</code>")
        return
    ok = await db.restore_user(user_id, message.from_user.id)
    if ok:
        await pm.ensure_tenant_db(user_id, active_admin=True)
    await message.answer("✅ Доступ возвращён." if ok else "⚠️ Пользователь не найден.")


async def on_startup() -> None:
    db, pm, _ = deps()
    rows = await db.list_startable_users()
    for row in rows:
        if row.status == "running" and not pm.any_alive(row.user_id):
            await pm.start_user(row)
            await asyncio.sleep(0.3)


async def main() -> None:
    global DB, PM, OWNER_ID
    cfg: Config = load_config(require_master=True)
    OWNER_ID = cfg.owner_id
    DB = MirrorDatabase(cfg.mirror_db_path)
    await DB.init()
    PM = ProcessManager(tenants_dir=cfg.tenants_dir, owner_id=cfg.owner_id, mirror_db=DB)
    bot = Bot(cfg.master_bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    dp.startup.register(on_startup)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
