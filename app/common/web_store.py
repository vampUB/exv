"""Общие таблицы сайта (покупатели) и Express-бота.

Сайт и бот работают с одной SQLite-базой (DB_PATH tenant'а):
  * сайт кладёт запрос в web_requests со статусом pending;
  * бот забирает pending-запросы, отправляет их в чат продажников и запоминает message_id;
  * продажник отвечает реплаем — бот сохраняет ответ в web_replies;
  * сайт показывает ответы покупателю.

Сайт сам в Telegram не ходит, поэтому токен бота ему не нужен и конфликта polling нет.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    login TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    reg_ip TEXT,
    is_banned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_seen TEXT
);

CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    ip TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES web_users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS web_reset_codes (
    user_id INTEGER PRIMARY KEY,
    code_hash TEXT NOT NULL,
    created_by INTEGER,
    expires_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES web_users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS web_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | sent | failed | closed
    attempts INTEGER NOT NULL DEFAULT 0,
    group_chat_id TEXT,
    group_message_id INTEGER,
    seen_reply_id INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    closed_at TEXT,
    FOREIGN KEY(user_id) REFERENCES web_users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_web_requests_user ON web_requests(user_id, id);
CREATE INDEX IF NOT EXISTS ix_web_requests_status ON web_requests(status);
CREATE INDEX IF NOT EXISTS ix_web_requests_group ON web_requests(group_chat_id, group_message_id);

CREATE TABLE IF NOT EXISTS web_replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL,
    group_chat_id TEXT NOT NULL,
    group_message_id INTEGER NOT NULL,
    operator_id INTEGER,
    operator_username TEXT,
    operator_name TEXT,
    text TEXT NOT NULL DEFAULT '',
    links TEXT NOT NULL DEFAULT '[]',          -- JSON: ссылки из text_link-сущностей
    media TEXT,                                -- имя файла в WEB_MEDIA_DIR (фото)
    created_at TEXT NOT NULL,
    edited_at TEXT,
    UNIQUE(group_chat_id, group_message_id),
    FOREIGN KEY(request_id) REFERENCES web_requests(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_web_replies_request ON web_replies(request_id, id);
"""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or now_utc()).isoformat(timespec="seconds")


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# --- пароли: scrypt из стандартной библиотеки, без лишних зависимостей ---
_SCRYPT = dict(n=2**14, r=8, p=1, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt_hex, dk_hex = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), **_SCRYPT)
        return hmac.compare_digest(dk.hex(), dk_hex)
    except Exception:
        return False


class WebStore:
    def __init__(self, path: str):
        self.path = path

    @asynccontextmanager
    async def conn(self):
        db = await aiosqlite.connect(self.path, timeout=15)
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys = ON")
        await db.execute("PRAGMA journal_mode = WAL")
        await db.execute("PRAGMA busy_timeout = 15000")
        try:
            yield db
        finally:
            await db.close()

    async def init(self) -> None:
        async with self.conn() as db:
            await db.executescript(SCHEMA)
            await db.commit()

    async def _one(self, db: aiosqlite.Connection, q: str, p: tuple = ()) -> dict[str, Any] | None:
        async with db.execute(q, p) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

    async def _all(self, db: aiosqlite.Connection, q: str, p: tuple = ()) -> list[dict[str, Any]]:
        async with db.execute(q, p) as cur:
            return [dict(r) for r in await cur.fetchall()]

    # ------------------------------------------------------------------ users
    async def last_registration_from_ip(self, ip: str) -> datetime | None:
        async with self.conn() as db:
            row = await self._one(db, "SELECT MAX(created_at) AS t FROM web_users WHERE reg_ip = ?", (ip,))
        return datetime.fromisoformat(row["t"]) if row and row["t"] else None

    async def create_user(self, login: str, password: str, ip: str) -> int | None:
        async with self.conn() as db:
            try:
                cur = await db.execute(
                    "INSERT INTO web_users(login, password_hash, reg_ip, created_at) VALUES(?,?,?,?)",
                    (login, hash_password(password), ip, iso()),
                )
            except aiosqlite.IntegrityError:
                return None
            await db.commit()
            return int(cur.lastrowid)

    async def get_user_by_login(self, login: str) -> dict[str, Any] | None:
        async with self.conn() as db:
            return await self._one(db, "SELECT * FROM web_users WHERE login = ?", (login,))

    async def set_password(self, user_id: int, password: str) -> None:
        async with self.conn() as db:
            await db.execute("UPDATE web_users SET password_hash = ? WHERE id = ?", (hash_password(password), user_id))
            await db.execute("DELETE FROM web_sessions WHERE user_id = ?", (user_id,))
            await db.execute("DELETE FROM web_reset_codes WHERE user_id = ?", (user_id,))
            await db.commit()

    async def set_banned(self, login: str, banned: bool) -> dict[str, Any] | None:
        async with self.conn() as db:
            user = await self._one(db, "SELECT * FROM web_users WHERE login = ?", (login,))
            if not user:
                return None
            await db.execute("UPDATE web_users SET is_banned = ? WHERE id = ?", (int(banned), user["id"]))
            if banned:
                await db.execute("DELETE FROM web_sessions WHERE user_id = ?", (user["id"],))
            await db.commit()
            return user

    async def user_stats(self) -> dict[str, int]:
        since = iso(now_utc() - timedelta(days=1))
        async with self.conn() as db:
            row = await self._one(
                db,
                """
                SELECT
                  (SELECT COUNT(*) FROM web_users) AS users,
                  (SELECT COUNT(*) FROM web_users WHERE created_at >= ?) AS users_24h,
                  (SELECT COUNT(*) FROM web_requests) AS requests,
                  (SELECT COUNT(*) FROM web_requests WHERE created_at >= ?) AS requests_24h,
                  (SELECT COUNT(*) FROM web_replies) AS replies
                """,
                (since, since),
            )
        return {k: int(v or 0) for k, v in (row or {}).items()}

    async def latest_users(self, limit: int = 15) -> list[dict[str, Any]]:
        async with self.conn() as db:
            return await self._all(
                db,
                """
                SELECT u.*, (SELECT COUNT(*) FROM web_requests r WHERE r.user_id = u.id) AS requests
                FROM web_users u ORDER BY u.id DESC LIMIT ?
                """,
                (limit,),
            )

    # --------------------------------------------------------------- sessions
    async def create_session(self, user_id: int, ip: str, days: int) -> str:
        token = secrets.token_urlsafe(32)
        async with self.conn() as db:
            await db.execute(
                "INSERT INTO web_sessions(token_hash, user_id, ip, created_at, expires_at) VALUES(?,?,?,?,?)",
                (sha256(token), user_id, ip, iso(), iso(now_utc() + timedelta(days=days))),
            )
            await db.execute("UPDATE web_users SET last_seen = ? WHERE id = ?", (iso(), user_id))
            await db.execute("DELETE FROM web_sessions WHERE expires_at < ?", (iso(),))
            await db.commit()
        return token

    async def user_by_session(self, token: str) -> dict[str, Any] | None:
        async with self.conn() as db:
            return await self._one(
                db,
                """
                SELECT u.* FROM web_sessions s JOIN web_users u ON u.id = s.user_id
                WHERE s.token_hash = ? AND s.expires_at > ? AND u.is_banned = 0
                """,
                (sha256(token), iso()),
            )

    async def delete_session(self, token: str) -> None:
        async with self.conn() as db:
            await db.execute("DELETE FROM web_sessions WHERE token_hash = ?", (sha256(token),))
            await db.commit()

    # ------------------------------------------------------- password resets
    async def create_reset_code(self, login: str, admin_id: int, minutes: int = 30) -> tuple[dict[str, Any], str] | None:
        user = await self.get_user_by_login(login)
        if not user:
            return None
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        async with self.conn() as db:
            await db.execute(
                "INSERT OR REPLACE INTO web_reset_codes(user_id, code_hash, created_by, expires_at) VALUES(?,?,?,?)",
                (user["id"], sha256(code), admin_id, iso(now_utc() + timedelta(minutes=minutes))),
            )
            await db.commit()
        return user, code

    async def check_reset_code(self, login: str, code: str) -> dict[str, Any] | None:
        user = await self.get_user_by_login(login)
        if not user:
            return None
        async with self.conn() as db:
            row = await self._one(
                db,
                "SELECT * FROM web_reset_codes WHERE user_id = ? AND expires_at > ?",
                (user["id"], iso()),
            )
        if not row or not hmac.compare_digest(row["code_hash"], sha256(code.strip().upper())):
            return None
        return user

    # --------------------------------------------------------------- requests
    async def count_requests_since(self, user_id: int, since: datetime) -> int:
        async with self.conn() as db:
            row = await self._one(
                db, "SELECT COUNT(*) AS n FROM web_requests WHERE user_id = ? AND created_at >= ?", (user_id, iso(since))
            )
        return int(row["n"]) if row else 0

    async def create_request(self, user_id: int, text: str) -> int:
        async with self.conn() as db:
            cur = await db.execute(
                "INSERT INTO web_requests(user_id, text, created_at) VALUES(?,?,?)", (user_id, text, iso())
            )
            await db.commit()
            return int(cur.lastrowid)

    async def list_requests(self, user_id: int, limit: int = 100) -> list[dict[str, Any]]:
        async with self.conn() as db:
            return await self._all(
                db,
                """
                SELECT r.id, r.text, r.status, r.created_at, r.sent_at, r.closed_at,
                       COUNT(p.id) AS replies,
                       SUM(CASE WHEN p.id > r.seen_reply_id THEN 1 ELSE 0 END) AS unread,
                       MAX(p.created_at) AS last_reply_at
                FROM web_requests r LEFT JOIN web_replies p ON p.request_id = r.id
                WHERE r.user_id = ?
                GROUP BY r.id ORDER BY COALESCE(MAX(p.created_at), r.created_at) DESC LIMIT ?
                """,
                (user_id, limit),
            )

    async def get_request(self, user_id: int, request_id: int) -> dict[str, Any] | None:
        async with self.conn() as db:
            req = await self._one(
                db,
                "SELECT id, text, status, created_at, sent_at, closed_at, seen_reply_id FROM web_requests WHERE id = ? AND user_id = ?",
                (request_id, user_id),
            )
            if not req:
                return None
            req["replies"] = await self._all(
                db,
                """
                SELECT id, operator_username, operator_name, operator_id, text, links, media, created_at, edited_at
                FROM web_replies WHERE request_id = ? ORDER BY id
                """,
                (request_id,),
            )
            return req

    async def mark_seen(self, user_id: int, request_id: int) -> None:
        async with self.conn() as db:
            await db.execute(
                """
                UPDATE web_requests SET seen_reply_id = COALESCE((SELECT MAX(id) FROM web_replies WHERE request_id = ?), 0)
                WHERE id = ? AND user_id = ?
                """,
                (request_id, request_id, user_id),
            )
            await db.commit()

    async def close_request(self, user_id: int, request_id: int) -> bool:
        async with self.conn() as db:
            cur = await db.execute(
                "UPDATE web_requests SET status = 'closed', closed_at = ? WHERE id = ? AND user_id = ? AND status != 'closed'",
                (iso(), request_id, user_id),
            )
            await db.commit()
            return cur.rowcount > 0

    async def media_owner(self, media: str) -> int | None:
        async with self.conn() as db:
            row = await self._one(
                db,
                "SELECT r.user_id FROM web_replies p JOIN web_requests r ON r.id = p.request_id WHERE p.media = ?",
                (media,),
            )
        return int(row["user_id"]) if row else None

    # ----------------------------------------------------- bot-side (outbox)
    async def pending_requests(self, limit: int = 20) -> list[dict[str, Any]]:
        async with self.conn() as db:
            return await self._all(
                db,
                """
                SELECT r.*, u.login FROM web_requests r JOIN web_users u ON u.id = r.user_id
                WHERE r.status = 'pending' ORDER BY r.id LIMIT ?
                """,
                (limit,),
            )

    async def mark_sent(self, request_id: int, chat_id: str, message_id: int) -> None:
        async with self.conn() as db:
            await db.execute(
                "UPDATE web_requests SET status = 'sent', group_chat_id = ?, group_message_id = ?, sent_at = ? WHERE id = ?",
                (str(chat_id), message_id, iso(), request_id),
            )
            await db.commit()

    async def mark_attempt_failed(self, request_id: int, max_attempts: int = 5) -> None:
        async with self.conn() as db:
            await db.execute(
                """
                UPDATE web_requests SET attempts = attempts + 1,
                  status = CASE WHEN attempts + 1 >= ? THEN 'failed' ELSE status END
                WHERE id = ?
                """,
                (max_attempts, request_id),
            )
            await db.commit()

    async def request_by_group_message(self, chat_id: str, message_id: int) -> dict[str, Any] | None:
        async with self.conn() as db:
            return await self._one(
                db,
                "SELECT * FROM web_requests WHERE group_chat_id = ? AND group_message_id = ?",
                (str(chat_id), message_id),
            )

    async def save_reply(
        self,
        *,
        request_id: int,
        chat_id: str,
        message_id: int,
        operator_id: int | None,
        operator_username: str | None,
        operator_name: str | None,
        text: str,
        links: str,
        media: str | None,
    ) -> None:
        async with self.conn() as db:
            await db.execute(
                """
                INSERT INTO web_replies(request_id, group_chat_id, group_message_id, operator_id, operator_username,
                                        operator_name, text, links, media, created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(group_chat_id, group_message_id) DO UPDATE SET
                    text = excluded.text, links = excluded.links,
                    media = COALESCE(excluded.media, web_replies.media), edited_at = excluded.created_at
                """,
                (request_id, str(chat_id), message_id, operator_id, operator_username, operator_name, text, links, media, iso()),
            )
            await db.commit()

    async def update_reply_text(self, chat_id: str, message_id: int, text: str, links: str) -> bool:
        async with self.conn() as db:
            cur = await db.execute(
                "UPDATE web_replies SET text = ?, links = ?, edited_at = ? WHERE group_chat_id = ? AND group_message_id = ?",
                (text, links, iso(), str(chat_id), message_id),
            )
            await db.commit()
            return cur.rowcount > 0
