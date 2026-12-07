from __future__ import annotations

import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Iterable

import aiosqlite
from aiogram.types import User

from app.common.utils import utc_now_iso


@dataclass(slots=True)
class ChannelRow:
    id: int
    chat_id: str
    title: str
    type: str | None
    added_by: int | None
    added_at: str | None


@dataclass(slots=True)
class Settings:
    expire_seconds: int = 86400
    creates_join_request: bool = False
    member_limit: int = 0
    first_messages_enabled: bool = True
    lock_first_operator: bool = False


class Database:
    def __init__(self, path: str):
        self.path = path

    @asynccontextmanager
    async def connection(self):
        db = await aiosqlite.connect(self.path)
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys = ON")
        await db.execute("PRAGMA journal_mode = WAL")
        try:
            yield db
        finally:
            await db.close()

    async def fetchone(self, db: aiosqlite.Connection, query: str, params: tuple[Any, ...] = ()) -> aiosqlite.Row | None:
        async with db.execute(query, params) as cur:
            return await cur.fetchone()

    async def fetchall(self, db: aiosqlite.Connection, query: str, params: tuple[Any, ...] = ()) -> list[aiosqlite.Row]:
        async with db.execute(query, params) as cur:
            return await cur.fetchall()

    async def init(self) -> None:
        async with self.connection() as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS admins (
                    user_id INTEGER PRIMARY KEY,
                    added_by INTEGER,
                    added_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_settings (
                    bot_key TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (bot_key, key)
                );

                CREATE TABLE IF NOT EXISTS users (
                    bot_key TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    first_name TEXT,
                    last_name TEXT,
                    username TEXT,
                    language_code TEXT,
                    is_blocked INTEGER NOT NULL DEFAULT 0,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    PRIMARY KEY (bot_key, user_id)
                );

                CREATE TABLE IF NOT EXISTS user_username_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_key TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    username TEXT,
                    seen_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_name_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_key TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    display_name TEXT,
                    seen_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS link_chats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    type TEXT,
                    added_by INTEGER,
                    added_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS welcome_messages (
                    bot_key TEXT PRIMARY KEY,
                    source_chat_id INTEGER NOT NULL,
                    source_message_id INTEGER NOT NULL,
                    preview TEXT,
                    updated_by INTEGER,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS rass_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_key TEXT NOT NULL,
                    admin_id INTEGER NOT NULL,
                    mode TEXT NOT NULL,
                    total INTEGER NOT NULL,
                    ok INTEGER NOT NULL,
                    fail INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS express_tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    assigned_operator_id INTEGER,
                    first_response_sent INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS express_msg_map (
                    group_message_id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    ticket_id INTEGER NOT NULL,
                    user_message_id INTEGER,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(ticket_id) REFERENCES express_tickets(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS express_first_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_chat_id INTEGER NOT NULL,
                    source_message_id INTEGER NOT NULL,
                    added_by INTEGER,
                    sort_order INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            await db.commit()

    async def is_admin(self, user_id: int, owner_id: int) -> bool:
        if user_id == owner_id:
            return True
        async with self.connection() as db:
            row = await self.fetchone(db, "SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
            return row is not None

    async def add_admin(self, user_id: int, added_by: int) -> None:
        async with self.connection() as db:
            await db.execute(
                "INSERT OR IGNORE INTO admins(user_id, added_by, added_at) VALUES(?,?,?)",
                (user_id, added_by, utc_now_iso()),
            )
            await db.commit()

    async def remove_admin(self, user_id: int) -> None:
        async with self.connection() as db:
            await db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
            await db.commit()

    async def list_admins(self) -> list[int]:
        async with self.connection() as db:
            rows = await self.fetchall(db, "SELECT user_id FROM admins ORDER BY added_at DESC")
            return [int(r["user_id"]) for r in rows]

    async def set_setting(self, bot_key: str, key: str, value: Any) -> None:
        raw = json.dumps(value, ensure_ascii=False)
        async with self.connection() as db:
            await db.execute(
                """
                INSERT INTO bot_settings(bot_key, key, value, updated_at)
                VALUES(?,?,?,?)
                ON CONFLICT(bot_key, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (bot_key, key, raw, utc_now_iso()),
            )
            await db.commit()

    async def get_setting(self, bot_key: str, key: str, default: Any = None) -> Any:
        async with self.connection() as db:
            row = await self.fetchone(db, 
                "SELECT value FROM bot_settings WHERE bot_key = ? AND key = ?",
                (bot_key, key),
            )
            if not row:
                return default
            try:
                return json.loads(row["value"])
            except Exception:
                return default

    async def get_settings(self, bot_key: str) -> Settings:
        return Settings(
            expire_seconds=int(await self.get_setting(bot_key, "expire_seconds", 86400)),
            creates_join_request=bool(await self.get_setting(bot_key, "creates_join_request", False)),
            member_limit=int(await self.get_setting(bot_key, "member_limit", 0)),
            first_messages_enabled=bool(await self.get_setting(bot_key, "first_messages_enabled", True)),
            lock_first_operator=bool(await self.get_setting(bot_key, "lock_first_operator", False)),
        )

    async def upsert_user(self, bot_key: str, user: User) -> None:
        now = utc_now_iso()
        display_name = " ".join(x for x in [user.first_name, user.last_name] if x).strip()
        async with self.connection() as db:
            previous = await self.fetchone(db, 
                "SELECT username, first_name, last_name FROM users WHERE bot_key = ? AND user_id = ?",
                (bot_key, user.id),
            )
            await db.execute(
                """
                INSERT INTO users(bot_key, user_id, first_name, last_name, username, language_code, first_seen, last_seen)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(bot_key, user_id) DO UPDATE SET
                    first_name=excluded.first_name,
                    last_name=excluded.last_name,
                    username=excluded.username,
                    language_code=excluded.language_code,
                    is_blocked=0,
                    last_seen=excluded.last_seen
                """,
                (bot_key, user.id, user.first_name, user.last_name, user.username, user.language_code, now, now),
            )
            if not previous or previous["username"] != user.username:
                await db.execute(
                    "INSERT INTO user_username_history(bot_key, user_id, username, seen_at) VALUES(?,?,?,?)",
                    (bot_key, user.id, user.username, now),
                )
            prev_name = None if not previous else " ".join(x for x in [previous["first_name"], previous["last_name"]] if x).strip()
            if not previous or prev_name != display_name:
                await db.execute(
                    "INSERT INTO user_name_history(bot_key, user_id, display_name, seen_at) VALUES(?,?,?,?)",
                    (bot_key, user.id, display_name, now),
                )
            await db.commit()

    async def mark_user_blocked(self, bot_key: str, user_id: int) -> None:
        async with self.connection() as db:
            await db.execute(
                "UPDATE users SET is_blocked = 1, last_seen = ? WHERE bot_key = ? AND user_id = ?",
                (utc_now_iso(), bot_key, user_id),
            )
            await db.commit()


    async def get_user_profile(self, bot_key: str, user_id: int) -> dict[str, Any] | None:
        async with self.connection() as db:
            row = await self.fetchone(
                db,
                "SELECT * FROM users WHERE bot_key = ? AND user_id = ?",
                (bot_key, user_id),
            )
            if not row:
                return None
            usernames = await self.fetchall(
                db,
                "SELECT username, seen_at FROM user_username_history WHERE bot_key = ? AND user_id = ? ORDER BY id DESC LIMIT 10",
                (bot_key, user_id),
            )
            names = await self.fetchall(
                db,
                "SELECT display_name, seen_at FROM user_name_history WHERE bot_key = ? AND user_id = ? ORDER BY id DESC LIMIT 10",
                (bot_key, user_id),
            )
            return {
                "user": dict(row),
                "usernames": [dict(x) for x in usernames],
                "names": [dict(x) for x in names],
            }

    async def get_active_user_ids(self, bot_key: str) -> list[int]:
        async with self.connection() as db:
            rows = await self.fetchall(db, 
                "SELECT user_id FROM users WHERE bot_key = ? AND is_blocked = 0 ORDER BY last_seen DESC",
                (bot_key,),
            )
            return [int(r["user_id"]) for r in rows]

    async def user_count(self, bot_key: str) -> int:
        async with self.connection() as db:
            row = await self.fetchone(db, 
                "SELECT COUNT(*) AS c FROM users WHERE bot_key = ? AND is_blocked = 0",
                (bot_key,),
            )
            return int(row["c"] if row else 0)

    async def add_link_chat(self, chat_id: str, title: str, chat_type: str | None, added_by: int) -> None:
        async with self.connection() as db:
            await db.execute(
                """
                INSERT INTO link_chats(chat_id, title, type, added_by, added_at)
                VALUES(?,?,?,?,?)
                ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title, type=excluded.type
                """,
                (str(chat_id), title, chat_type, added_by, utc_now_iso()),
            )
            await db.commit()

    async def delete_link_chat(self, row_id: int) -> None:
        async with self.connection() as db:
            await db.execute("DELETE FROM link_chats WHERE id = ?", (row_id,))
            await db.commit()

    async def get_link_chat(self, row_id: int) -> ChannelRow | None:
        async with self.connection() as db:
            row = await self.fetchone(db, "SELECT * FROM link_chats WHERE id = ?", (row_id,))
            return ChannelRow(**dict(row)) if row else None

    async def list_link_chats(self) -> list[ChannelRow]:
        async with self.connection() as db:
            rows = await self.fetchall(db, "SELECT * FROM link_chats ORDER BY title COLLATE NOCASE")
            return [ChannelRow(**dict(r)) for r in rows]

    async def set_welcome(self, bot_key: str, source_chat_id: int, source_message_id: int, preview: str, updated_by: int) -> None:
        async with self.connection() as db:
            await db.execute(
                """
                INSERT INTO welcome_messages(bot_key, source_chat_id, source_message_id, preview, updated_by, updated_at)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(bot_key) DO UPDATE SET
                    source_chat_id=excluded.source_chat_id,
                    source_message_id=excluded.source_message_id,
                    preview=excluded.preview,
                    updated_by=excluded.updated_by,
                    updated_at=excluded.updated_at
                """,
                (bot_key, source_chat_id, source_message_id, preview, updated_by, utc_now_iso()),
            )
            await db.commit()

    async def get_welcome(self, bot_key: str) -> dict[str, Any] | None:
        async with self.connection() as db:
            row = await self.fetchone(db, "SELECT * FROM welcome_messages WHERE bot_key = ?", (bot_key,))
            return dict(row) if row else None

    async def add_rass_log(self, bot_key: str, admin_id: int, mode: str, total: int, ok: int, fail: int) -> None:
        async with self.connection() as db:
            await db.execute(
                "INSERT INTO rass_logs(bot_key, admin_id, mode, total, ok, fail, created_at) VALUES(?,?,?,?,?,?,?)",
                (bot_key, admin_id, mode, total, ok, fail, utc_now_iso()),
            )
            await db.commit()

    async def get_operator_chat_id(self) -> str | None:
        value = await self.get_setting("express", "operator_chat_id", None)
        return None if value is None else str(value)

    async def set_operator_chat_id(self, chat_id: str) -> None:
        await self.set_setting("express", "operator_chat_id", str(chat_id))

    async def get_or_create_ticket(self, user_id: int) -> dict[str, Any]:
        now = utc_now_iso()
        async with self.connection() as db:
            row = await self.fetchone(db, 
                "SELECT * FROM express_tickets WHERE user_id = ? AND status = 'open' ORDER BY id DESC LIMIT 1",
                (user_id,),
            )
            if row:
                await db.execute("UPDATE express_tickets SET updated_at = ? WHERE id = ?", (now, row["id"]))
                await db.commit()
                return dict(row)
            cur = await db.execute(
                "INSERT INTO express_tickets(user_id, status, created_at, updated_at) VALUES(?,?,?,?)",
                (user_id, "open", now, now),
            )
            await db.commit()
            return {
                "id": cur.lastrowid,
                "user_id": user_id,
                "status": "open",
                "assigned_operator_id": None,
                "first_response_sent": 0,
                "created_at": now,
                "updated_at": now,
            }

    async def map_express_message(self, group_message_id: int, user_id: int, ticket_id: int, user_message_id: int | None) -> None:
        async with self.connection() as db:
            await db.execute(
                "INSERT OR REPLACE INTO express_msg_map(group_message_id, user_id, ticket_id, user_message_id, created_at) VALUES(?,?,?,?,?)",
                (group_message_id, user_id, ticket_id, user_message_id, utc_now_iso()),
            )
            await db.commit()

    async def get_express_mapping(self, group_message_id: int) -> dict[str, Any] | None:
        async with self.connection() as db:
            row = await self.fetchone(db, "SELECT * FROM express_msg_map WHERE group_message_id = ?", (group_message_id,))
            return dict(row) if row else None

    async def get_ticket(self, ticket_id: int) -> dict[str, Any] | None:
        async with self.connection() as db:
            row = await self.fetchone(db, "SELECT * FROM express_tickets WHERE id = ?", (ticket_id,))
            return dict(row) if row else None

    async def mark_first_response(self, ticket_id: int, operator_id: int | None) -> None:
        async with self.connection() as db:
            await db.execute(
                "UPDATE express_tickets SET first_response_sent = 1, assigned_operator_id = COALESCE(assigned_operator_id, ?), updated_at = ? WHERE id = ?",
                (operator_id, utc_now_iso(), ticket_id),
            )
            await db.commit()

    async def assign_ticket(self, ticket_id: int, operator_id: int) -> None:
        async with self.connection() as db:
            await db.execute(
                "UPDATE express_tickets SET assigned_operator_id = COALESCE(assigned_operator_id, ?), updated_at = ? WHERE id = ?",
                (operator_id, utc_now_iso(), ticket_id),
            )
            await db.commit()

    async def add_first_message(self, source_chat_id: int, source_message_id: int, added_by: int) -> None:
        async with self.connection() as db:
            row = await self.fetchone(db, "SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM express_first_messages")
            await db.execute(
                "INSERT INTO express_first_messages(source_chat_id, source_message_id, added_by, sort_order, created_at) VALUES(?,?,?,?,?)",
                (source_chat_id, source_message_id, added_by, int(row["n"]), utc_now_iso()),
            )
            await db.commit()

    async def list_first_messages(self) -> list[dict[str, Any]]:
        async with self.connection() as db:
            rows = await self.fetchall(db, "SELECT * FROM express_first_messages ORDER BY sort_order")
            return [dict(r) for r in rows]

    async def clear_first_messages(self) -> None:
        async with self.connection() as db:
            await db.execute("DELETE FROM express_first_messages")
            await db.commit()
