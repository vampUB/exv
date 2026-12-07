from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def locked_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔑 Активировать ключ", callback_data="m:activate")
    kb.button(text="📘 Что это?", callback_data="m:about")
    kb.adjust(1)
    return kb.as_markup()


def user_keyboard(*, has_any_token: bool, is_running: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔑 Токены", callback_data="m:tokens")
    if has_any_token:
        kb.button(text="🔄 Перезапустить зеркало", callback_data="m:restart")
        if is_running:
            kb.button(text="🛑 Остановить", callback_data="m:stop")
        else:
            kb.button(text="🚀 Запустить", callback_data="m:start")
        kb.button(text="🧪 Проверить токены", callback_data="m:check")
    kb.button(text="📊 Статус", callback_data="m:status")
    kb.button(text="📘 Инструкция", callback_data="m:help")
    kb.adjust(1)
    return kb.as_markup()


def tokens_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔗 Ввести Link token", callback_data="m:set:links")
    kb.button(text="⚡️ Ввести Express token", callback_data="m:set:express")
    kb.button(text="🧩 Ввести оба токена", callback_data="m:set:both")
    kb.button(text="🧹 Удалить токены", callback_data="m:clear_tokens")
    kb.button(text="⬅️ Назад", callback_data="m:panel")
    kb.adjust(1)
    return kb.as_markup()


def admin_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Создать ключ", callback_data="a:key:1")
    kb.button(text="🧾 Создать 5 ключей", callback_data="a:key:5")
    kb.button(text="🔑 Свободные ключи", callback_data="a:keys:fresh")
    kb.button(text="👥 Пользователи", callback_data="a:users:all")
    kb.button(text="🚫 Забрать доступ", callback_data="a:revoke_user")
    kb.button(text="✅ Вернуть доступ", callback_data="a:restore_user")
    kb.button(text="🎁 Выдать доступ без ключа", callback_data="a:grant_user")
    kb.button(text="🖥 Процессы", callback_data="a:processes")
    kb.button(text="🚀 Запустить всех", callback_data="a:start_all")
    kb.button(text="🛑 Остановить всех", callback_data="a:stop_all")
    kb.adjust(1)
    return kb.as_markup()


def users_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🟢 Активные", callback_data="a:users:active")
    kb.button(text="🔴 Отключённые", callback_data="a:users:revoked")
    kb.button(text="📋 Все", callback_data="a:users:all")
    kb.button(text="⬅️ Админка", callback_data="a:panel")
    kb.adjust(1)
    return kb.as_markup()


def back_admin_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Админка", callback_data="a:panel")
    kb.adjust(1)
    return kb.as_markup()


def back_user_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Назад", callback_data="m:panel")
    kb.adjust(1)
    return kb.as_markup()
