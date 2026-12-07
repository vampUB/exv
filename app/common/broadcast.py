from __future__ import annotations

import asyncio

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest
from aiogram.types import Message

from app.common.db import Database


async def run_broadcast(
    *,
    bot: Bot,
    db: Database,
    bot_key: str,
    admin_id: int,
    source_message: Message,
    mode: str,
    status_message: Message | None = None,
) -> tuple[int, int, int]:
    user_ids = await db.get_active_user_ids(bot_key)
    total = len(user_ids)
    ok = 0
    fail = 0

    if status_message:
        await status_message.edit_text(f"📣 Рассылка запущена. Получателей: <b>{total}</b>...")

    for idx, user_id in enumerate(user_ids, start=1):
        try:
            if mode == "forward":
                await source_message.forward(chat_id=user_id)
            else:
                await source_message.copy_to(chat_id=user_id)
            ok += 1
        except TelegramForbiddenError:
            fail += 1
            await db.mark_user_blocked(bot_key, user_id)
        except TelegramBadRequest:
            fail += 1
        except Exception:
            fail += 1
        if idx % 25 == 0:
            await asyncio.sleep(0.8)
            if status_message:
                try:
                    await status_message.edit_text(f"📣 Рассылка: {idx}/{total}\n✅ {ok} · ⚠️ {fail}")
                except Exception:
                    pass
        else:
            await asyncio.sleep(0.05)

    await db.add_rass_log(bot_key, admin_id, mode, total, ok, fail)
    return total, ok, fail
