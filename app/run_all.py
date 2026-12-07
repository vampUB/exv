from __future__ import annotations

import asyncio

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from app.common.config import load_config
from app.common.db import Database
from app.links.bot import router as links_router, set_deps as set_links_deps
from app.express.bot import router as express_router, set_deps as set_express_deps
from app.express.web_bridge import outbox_loop, set_web_deps, web_router
from app.common.web_store import WebStore


async def main() -> None:
    cfg = load_config(require_links=True, require_express=True)
    db = Database(cfg.db_path)
    await db.init()

    links_bot = Bot(cfg.links_bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    express_bot = Bot(cfg.express_bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    set_links_deps(db, cfg.owner_id)
    set_express_deps(db, cfg.owner_id)
    store = WebStore(cfg.db_path)
    await store.init()
    set_web_deps(store, db, cfg.owner_id, cfg.web_media_dir)

    links_dp = Dispatcher(storage=MemoryStorage())
    links_dp.include_router(links_router)

    express_dp = Dispatcher(storage=MemoryStorage())
    express_dp.include_router(web_router)
    express_dp.include_router(express_router)

    await asyncio.gather(
        outbox_loop(express_bot),
        links_dp.start_polling(links_bot, allowed_updates=links_dp.resolve_used_update_types()),
        express_dp.start_polling(express_bot, allowed_updates=express_dp.resolve_used_update_types()),
    )


if __name__ == "__main__":
    asyncio.run(main())
