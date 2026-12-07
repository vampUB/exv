from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from app.common.db import Database as TenantDatabase
from app.mirror.db import MirrorDatabase, UserBots


@dataclass(slots=True)
class ProcState:
    kind: str
    pid: int | None
    alive: bool
    log_path: str


class ProcessManager:
    def __init__(self, *, tenants_dir: str, owner_id: int, mirror_db: MirrorDatabase):
        self.project_root = Path(__file__).resolve().parents[2]
        self.tenants_dir = Path(tenants_dir).resolve()
        self.owner_id = owner_id
        self.mirror_db = mirror_db
        self.tenants_dir.mkdir(parents=True, exist_ok=True)

    def tenant_dir(self, user_id: int) -> Path:
        path = self.tenants_dir / str(user_id)
        (path / "logs").mkdir(parents=True, exist_ok=True)
        return path

    def tenant_db_path(self, user_id: int) -> Path:
        return self.tenant_dir(user_id) / "bot_data.sqlite3"

    def pid_path(self, user_id: int, kind: str) -> Path:
        return self.tenant_dir(user_id) / f"{kind}.pid"

    def log_path(self, user_id: int, kind: str) -> Path:
        return self.tenant_dir(user_id) / "logs" / f"{kind}.log"

    def _read_pid(self, user_id: int, kind: str) -> int | None:
        path = self.pid_path(user_id, kind)
        if not path.exists():
            return None
        try:
            return int(path.read_text(encoding="utf-8").strip())
        except Exception:
            return None

    def _is_alive(self, pid: int | None) -> bool:
        if not pid or pid <= 0:
            return False
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except Exception:
            return False

    def state(self, user_id: int, kind: str) -> ProcState:
        pid = self._read_pid(user_id, kind)
        return ProcState(kind=kind, pid=pid, alive=self._is_alive(pid), log_path=str(self.log_path(user_id, kind)))

    def states(self, user_id: int) -> list[ProcState]:
        return [self.state(user_id, "links"), self.state(user_id, "express")]

    def any_alive(self, user_id: int) -> bool:
        return any(x.alive for x in self.states(user_id))

    def stop_kind(self, user_id: int, kind: str) -> bool:
        pid = self._read_pid(user_id, kind)
        alive = self._is_alive(pid)
        if alive and pid:
            try:
                os.kill(pid, signal.SIGTERM)
                for _ in range(20):
                    time.sleep(0.1)
                    if not self._is_alive(pid):
                        break
                if self._is_alive(pid):
                    os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except Exception:
                pass
        try:
            self.pid_path(user_id, kind).unlink(missing_ok=True)
        except Exception:
            pass
        return alive

    async def stop_user(self, user_id: int) -> None:
        self.stop_kind(user_id, "links")
        self.stop_kind(user_id, "express")
        await self.mirror_db.set_bots_status(user_id, "stopped")

    async def ensure_tenant_db(self, user_id: int, *, active_admin: bool = True) -> None:
        db = TenantDatabase(str(self.tenant_db_path(user_id)))
        await db.init()
        if active_admin:
            await db.add_admin(user_id, self.owner_id)
        else:
            await db.remove_admin(user_id)

    def _spawn(self, *, user_id: int, kind: str, token: str) -> int:
        self.stop_kind(user_id, kind)
        log = self.log_path(user_id, kind)
        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.project_root)
        env["OWNER_ID"] = str(self.owner_id)
        env["DB_PATH"] = str(self.tenant_db_path(user_id))
        if kind == "links":
            env["LINKS_BOT_TOKEN"] = token
            module = "app.links.bot"
        else:
            env["EXPRESS_BOT_TOKEN"] = token
            module = "app.express.bot"
        with open(log, "a", encoding="utf-8") as log_file:
            process = subprocess.Popen(
                [sys.executable, "-m", module],
                cwd=str(self.project_root),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                text=True,
            )
        self.pid_path(user_id, kind).write_text(str(process.pid), encoding="utf-8")
        return process.pid

    async def start_user(self, bots: UserBots) -> tuple[bool, str]:
        user = await self.mirror_db.get_user(bots.user_id)
        if not user or user.status != "active":
            await self.stop_user(bots.user_id)
            return False, "Доступ пользователя не активен."
        if not bots.links_token and not bots.express_token:
            return False, "Сначала нужно сохранить хотя бы один токен."
        await self.ensure_tenant_db(bots.user_id, active_admin=True)
        started: list[str] = []
        try:
            if bots.links_token:
                self._spawn(user_id=bots.user_id, kind="links", token=bots.links_token)
                started.append("Link")
            if bots.express_token:
                self._spawn(user_id=bots.user_id, kind="express", token=bots.express_token)
                started.append("Express")
        except Exception as exc:
            await self.mirror_db.set_bots_status(bots.user_id, "error", str(exc))
            return False, str(exc)
        await self.mirror_db.set_bots_status(bots.user_id, "running")
        return True, "Запущено: " + ", ".join(started)

    async def revoke_runtime(self, user_id: int) -> None:
        await self.stop_user(user_id)
        await self.ensure_tenant_db(user_id, active_admin=False)

    async def start_all(self) -> tuple[int, int]:
        rows = await self.mirror_db.list_startable_users()
        ok = 0
        fail = 0
        for bots in rows:
            success, _ = await self.start_user(bots)
            if success:
                ok += 1
            else:
                fail += 1
        return ok, fail

    async def stop_all(self) -> int:
        rows = await self.mirror_db.list_startable_users()
        count = 0
        for bots in rows:
            if self.any_alive(bots.user_id):
                count += 1
            await self.stop_user(bots.user_id)
        return count
