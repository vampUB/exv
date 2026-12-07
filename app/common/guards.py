from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.common.db import Database


class AdminOnlyMiddleware(BaseMiddleware):
    def __init__(self, db: Database, owner_id: int):
        super().__init__()
        self.db = db
        self.owner_id = owner_id

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if not user or not await self.db.is_admin(user.id, self.owner_id):
            if isinstance(event, Message):
                await event.answer("⛔️ Доступ только для админов.")
            elif isinstance(event, CallbackQuery):
                await event.answer("Нет доступа", show_alert=True)
            return None
        return await handler(event, data)


async def deny_if_not_admin(message: Message, db: Database, owner_id: int) -> bool:
    if not message.from_user or not await db.is_admin(message.from_user.id, owner_id):
        await message.answer("⛔️ Доступ только для админов.")
        return True
    return False
