from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import aiosqlite
from aiogram.types import User

from app.common.utils import utc_now_iso


@dataclass(slots=True)
class MirrorUser:
    user_id: int
    status: str
    access_key_id: int | None
    first_name: str | None
    username: str | None
    created_at: str
    updated_at: str
    revoked_by: int | None
    revoked_at: str | None
    note: str | None


@dataclass(slots=True)
class UserBots:
    user_id: int
    links_token: str | None
    links_username: str | None
    links_bot_id: int | None
    express_token: str | None
    express_username: str | None
    express_bot_id: int | None
    status: str
    last_error: str | None
    created_at: str
    updated_at: str


class MirrorDatabase:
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
                CREATE TABLE IF NOT EXISTS access_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL DEFAULT 'fresh',
                    note TEXT,
                    created_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    used_by INTEGER,
                    used_at TEXT,
                    revoked_by INTEGER,
                    revoked_at TEXT
                );

                CREATE TABLE IF NOT EXISTS mirror_users (
                    user_id INTEGER PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT 'active',
                    access_key_id INTEGER,
                    first_name TEXT,
                    username TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    revoked_by INTEGER,
                    revoked_at TEXT,
                    note TEXT,
                    FOREIGN KEY(access_key_id) REFERENCES access_keys(id)
                );

                CREATE TABLE IF NOT EXISTS user_bots (
                    user_id INTEGER PRIMARY KEY,
                    links_token TEXT,
                    links_username TEXT,
                    links_bot_id INTEGER,
                    express_token TEXT,
                    express_username TEXT,
                    express_bot_id INTEGER,
                    status TEXT NOT NULL DEFAULT 'stopped',
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES mirror_users(user_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS mirror_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    event TEXT NOT NULL,
                    details TEXT,
                    created_by INTEGER,
                    created_at TEXT NOT NULL
                );
                """
            )
            await db.commit()

    async def log_event(self, event: str, *, user_id: int | None = None, details: str | None = None, created_by: int | None = None) -> None:
        async with self.connection() as db:
            await db.execute(
                "INSERT INTO mirror_events(user_id, event, details, created_by, created_at) VALUES(?,?,?,?,?)",
                (user_id, event, details, created_by, utc_now_iso()),
            )
            await db.commit()

    async def stats(self) -> dict[str, int]:
        async with self.connection() as db:
            keys_total = await self.fetchone(db, "SELECT COUNT(*) AS c FROM access_keys")
            keys_fresh = await self.fetchone(db, "SELECT COUNT(*) AS c FROM access_keys WHERE status = 'fresh'")
            users_active = await self.fetchone(db, "SELECT COUNT(*) AS c FROM mirror_users WHERE status = 'active'")
            users_revoked = await self.fetchone(db, "SELECT COUNT(*) AS c FROM mirror_users WHERE status = 'revoked'")
            with_tokens = await self.fetchone(
                db,
                "SELECT COUNT(*) AS c FROM user_bots WHERE links_token IS NOT NULL OR express_token IS NOT NULL",
            )
            return {
                "keys_total": int(keys_total["c"]),
                "keys_fresh": int(keys_fresh["c"]),
                "users_active": int(users_active["c"]),
                "users_revoked": int(users_revoked["c"]),
                "with_tokens": int(with_tokens["c"]),
            }

    async def create_key(self, code: str, created_by: int, note: str | None = None) -> None:
        async with self.connection() as db:
            await db.execute(
                "INSERT INTO access_keys(code, status, note, created_by, created_at) VALUES(?,?,?,?,?)",
                (code, "fresh", note, created_by, utc_now_iso()),
            )
            await db.commit()

    async def list_keys(self, status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        async with self.connection() as db:
            if status:
                rows = await self.fetchall(
                    db,
                    "SELECT * FROM access_keys WHERE status = ? ORDER BY id DESC LIMIT ?",
                    (status, limit),
                )
            else:
                rows = await self.fetchall(db, "SELECT * FROM access_keys ORDER BY id DESC LIMIT ?", (limit,))
            return [dict(r) for r in rows]

    async def revoke_key(self, code: str, admin_id: int) -> bool:
        async with self.connection() as db:
            cur = await db.execute(
                "UPDATE access_keys SET status = 'revoked', revoked_by = ?, revoked_at = ? WHERE code = ? AND status != 'revoked'",
                (admin_id, utc_now_iso(), code),
            )
            await db.commit()
            return cur.rowcount > 0

    async def claim_key(self, code: str, user: User) -> tuple[bool, str]:
        now = utc_now_iso()
        normalized = code.strip().upper()
        async with self.connection() as db:
            current = await self.fetchone(db, "SELECT status FROM mirror_users WHERE user_id = ?", (user.id,))
            if current and current["status"] == "active":
                return True, "У вас уже есть активный доступ."
            key = await self.fetchone(db, "SELECT * FROM access_keys WHERE code = ?", (normalized,))
            if not key:
                return False, "Ключ не найден. Проверьте символы и попробуйте ещё раз."
            if key["status"] == "revoked":
                return False, "Этот ключ отозван главным админом."
            if key["status"] == "used" and int(key["used_by"] or 0) != user.id:
                return False, "Этот ключ уже использован другим пользователем."
            await db.execute(
                "UPDATE access_keys SET status = 'used', used_by = ?, used_at = ? WHERE id = ?",
                (user.id, now, key["id"]),
            )
            await db.execute(
                """
                INSERT INTO mirror_users(user_id, status, access_key_id, first_name, username, created_at, updated_at, revoked_by, revoked_at)
                VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    status='active',
                    access_key_id=excluded.access_key_id,
                    first_name=excluded.first_name,
                    username=excluded.username,
                    updated_at=excluded.updated_at,
                    revoked_by=NULL,
                    revoked_at=NULL
                """,
                (user.id, "active", key["id"], user.first_name, user.username, now, now, None, None),
            )
            await db.execute(
                """
                INSERT INTO user_bots(user_id, status, created_at, updated_at)
                VALUES(?,?,?,?)
                ON CONFLICT(user_id) DO NOTHING
                """,
                (user.id, "stopped", now, now),
            )
            await db.commit()
            return True, "Доступ активирован."

    async def grant_user(self, user_id: int, admin_id: int, note: str | None = None) -> None:
        now = utc_now_iso()
        async with self.connection() as db:
            await db.execute(
                """
                INSERT INTO mirror_users(user_id, status, access_key_id, created_at, updated_at, revoked_by, revoked_at, note)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    status='active',
                    updated_at=excluded.updated_at,
                    revoked_by=NULL,
                    revoked_at=NULL,
                    note=COALESCE(excluded.note, note)
                """,
                (user_id, "active", None, now, now, None, None, note),
            )
            await db.execute(
                """
                INSERT INTO user_bots(user_id, status, created_at, updated_at)
                VALUES(?,?,?,?)
                ON CONFLICT(user_id) DO NOTHING
                """,
                (user_id, "stopped", now, now),
            )
            await db.commit()
        await self.log_event("grant_user", user_id=user_id, created_by=admin_id, details=note)

    async def get_user(self, user_id: int) -> MirrorUser | None:
        async with self.connection() as db:
            row = await self.fetchone(db, "SELECT * FROM mirror_users WHERE user_id = ?", (user_id,))
            return MirrorUser(**dict(row)) if row else None

    async def is_active_user(self, user_id: int, owner_id: int) -> bool:
        if user_id == owner_id:
            return True
        user = await self.get_user(user_id)
        return bool(user and user.status == "active")

    async def list_users(self, status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        async with self.connection() as db:
            if status:
                rows = await self.fetchall(
                    db,
                    "SELECT u.*, b.links_username, b.express_username, b.status AS bots_status FROM mirror_users u LEFT JOIN user_bots b ON b.user_id = u.user_id WHERE u.status = ? ORDER BY u.updated_at DESC LIMIT ?",
                    (status, limit),
                )
            else:
                rows = await self.fetchall(
                    db,
                    "SELECT u.*, b.links_username, b.express_username, b.status AS bots_status FROM mirror_users u LEFT JOIN user_bots b ON b.user_id = u.user_id ORDER BY u.updated_at DESC LIMIT ?",
                    (limit,),
                )
            return [dict(r) for r in rows]

    async def revoke_user(self, user_id: int, admin_id: int, reason: str | None = None) -> bool:
        async with self.connection() as db:
            cur = await db.execute(
                "UPDATE mirror_users SET status = 'revoked', revoked_by = ?, revoked_at = ?, updated_at = ?, note = COALESCE(?, note) WHERE user_id = ?",
                (admin_id, utc_now_iso(), utc_now_iso(), reason, user_id),
            )
            await db.execute(
                "UPDATE user_bots SET status = 'stopped', updated_at = ? WHERE user_id = ?",
                (utc_now_iso(), user_id),
            )
            await db.commit()
            ok = cur.rowcount > 0
        if ok:
            await self.log_event("revoke_user", user_id=user_id, created_by=admin_id, details=reason)
        return ok

    async def restore_user(self, user_id: int, admin_id: int) -> bool:
        async with self.connection() as db:
            cur = await db.execute(
                "UPDATE mirror_users SET status = 'active', revoked_by = NULL, revoked_at = NULL, updated_at = ? WHERE user_id = ?",
                (utc_now_iso(), user_id),
            )
            await db.commit()
            ok = cur.rowcount > 0
        if ok:
            await self.log_event("restore_user", user_id=user_id, created_by=admin_id)
        return ok

    async def set_token(self, user_id: int, kind: str, token: str, bot_id: int, username: str | None) -> None:
        now = utc_now_iso()
        if kind not in {"links", "express"}:
            raise ValueError("unknown bot kind")
        token_col = f"{kind}_token"
        username_col = f"{kind}_username"
        id_col = f"{kind}_bot_id"
        async with self.connection() as db:
            await db.execute(
                f"""
                INSERT INTO user_bots(user_id, {token_col}, {username_col}, {id_col}, status, created_at, updated_at)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    {token_col}=excluded.{token_col},
                    {username_col}=excluded.{username_col},
                    {id_col}=excluded.{id_col},
                    updated_at=excluded.updated_at,
                    last_error=NULL
                """,
                (user_id, token, username, bot_id, "stopped", now, now),
            )
            await db.commit()
        await self.log_event(f"set_{kind}_token", user_id=user_id, created_by=user_id, details=username)

    async def clear_tokens(self, user_id: int) -> None:
        async with self.connection() as db:
            await db.execute(
                """
                UPDATE user_bots SET
                    links_token=NULL,
                    links_username=NULL,
                    links_bot_id=NULL,
                    express_token=NULL,
                    express_username=NULL,
                    express_bot_id=NULL,
                    status='stopped',
                    updated_at=?
                WHERE user_id=?
                """,
                (utc_now_iso(), user_id),
            )
            await db.commit()

    async def get_bots(self, user_id: int) -> UserBots | None:
        async with self.connection() as db:
            row = await self.fetchone(db, "SELECT * FROM user_bots WHERE user_id = ?", (user_id,))
            return UserBots(**dict(row)) if row else None

    async def set_bots_status(self, user_id: int, status: str, error: str | None = None) -> None:
        async with self.connection() as db:
            await db.execute(
                "UPDATE user_bots SET status = ?, last_error = ?, updated_at = ? WHERE user_id = ?",
                (status, error, utc_now_iso(), user_id),
            )
            await db.commit()

    async def list_startable_users(self) -> list[UserBots]:
        async with self.connection() as db:
            rows = await self.fetchall(
                db,
                """
                SELECT b.* FROM user_bots b
                JOIN mirror_users u ON u.user_id = b.user_id
                WHERE u.status = 'active' AND (b.links_token IS NOT NULL OR b.express_token IS NOT NULL)
                ORDER BY b.updated_at DESC
                """,
            )
            return [UserBots(**dict(r)) for r in rows]
