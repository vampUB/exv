"""Сайт для покупателей: регистрация, запросы, ответы продавцов.

Запуск:  python -m app.web      (читает тот же .env / DB_PATH, что и Express-бот)
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.common.config import Config, load_config
from app.common.web_store import WebStore, now_utc, verify_password

STATIC = Path(__file__).parent / "static"
COOKIE = "xsid"
SESSION_DAYS = 60
LOGIN_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,32}$")
MEDIA_RE = re.compile(r"^[0-9a-f]{24}\.jpg$")


class ApiError(HTTPException):
    def __init__(self, status: int, message: str):
        super().__init__(status_code=status, detail=message)


class RateLimiter:
    """Простой лимитер в памяти: не больше `limit` событий за `window` секунд на ключ."""

    def __init__(self, limit: int, window: int):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


class AuthIn(BaseModel):
    login: str = ""
    password: str = ""
    website: str = ""  # honeypot: живой человек это поле не видит


class ResetIn(BaseModel):
    login: str = ""
    code: str = ""
    password: str = ""


class RequestIn(BaseModel):
    text: str = ""


def plural_days(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} день"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} дня"
    return f"{n} дней"


def create_app(cfg: Config | None = None) -> FastAPI:
    cfg = cfg or load_config()
    store = WebStore(cfg.db_path)
    media_dir = Path(cfg.web_media_dir)
    reg_lock = asyncio.Lock()
    login_limiter = RateLimiter(limit=10, window=15 * 60)
    reset_limiter = RateLimiter(limit=5, window=15 * 60)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await store.init()
        media_dir.mkdir(parents=True, exist_ok=True)
        yield

    app = FastAPI(title=f"{cfg.web_brand} web", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.exception_handler(HTTPException)
    async def _err(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.middleware("http")
    async def _guard(request: Request, call_next):
        # Защита от CSRF: все изменяющие запросы идут только из нашего JS с кастомным заголовком.
        if request.method == "POST" and request.headers.get("x-requested-with") != "fetch":
            return JSONResponse({"error": "Bad request"}, status_code=400)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    def client_ip(request: Request) -> str:
        peer = request.client.host if request.client else "0.0.0.0"
        if peer in cfg.web_trusted_proxies:
            real = request.headers.get("x-real-ip")
            if real:
                return real.strip()
            fwd = request.headers.get("x-forwarded-for")
            if fwd:
                return fwd.split(",")[-1].strip()
        return peer

    def set_session(response: Response, token: str) -> None:
        response.set_cookie(
            COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=cfg.web_cookie_secure
        )

    async def current_user(request: Request) -> dict:
        token = request.cookies.get(COOKIE)
        user = await store.user_by_session(token) if token else None
        if not user:
            raise ApiError(401, "Нужно войти")
        return user

    def public_user(u: dict) -> dict:
        return {"id": u["id"], "login": u["login"], "created_at": u["created_at"]}

    # ------------------------------------------------------------ pages
    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/config")
    async def config() -> dict:
        return {
            "brand": cfg.web_brand,
            "admin_tg": cfg.web_admin_tg,
            "reg_cooldown_days": cfg.web_reg_ip_cooldown_days,
            "max_len": 500,
        }

    # ------------------------------------------------------------- auth
    @app.post("/api/register")
    async def register(body: AuthIn, request: Request, response: Response) -> dict:
        ip = client_ip(request)
        login = body.login.strip()
        if body.website:
            raise ApiError(400, "Не получилось, попробуйте ещё раз")
        if not LOGIN_RE.match(login):
            raise ApiError(400, "Логин: 3–32 символа, латиница, цифры, точка, _ или -")
        if not 6 <= len(body.password) <= 128:
            raise ApiError(400, "Пароль должен быть не короче 6 символов")
        async with reg_lock:
            if cfg.web_reg_ip_cooldown_days > 0:
                last = await store.last_registration_from_ip(ip)
                if last:
                    left = last + timedelta(days=cfg.web_reg_ip_cooldown_days) - now_utc()
                    if left.total_seconds() > 0:
                        days = max(1, left.days + (1 if left.seconds else 0))
                        raise ApiError(
                            429,
                            f"С этого IP уже создавали аккаунт. Новая регистрация будет доступна через {plural_days(days)}. "
                            "Если это ваш аккаунт — просто войдите.",
                        )
            user_id = await store.create_user(login, body.password, ip)
        if not user_id:
            raise ApiError(409, "Такой логин уже занят")
        set_session(response, await store.create_session(user_id, ip, SESSION_DAYS))
        user = await store.get_user_by_login(login)
        return {"user": public_user(user)}  # type: ignore[arg-type]

    @app.post("/api/login")
    async def login(body: AuthIn, request: Request, response: Response) -> dict:
        ip = client_ip(request)
        user = await store.get_user_by_login(body.login.strip())
        ok = bool(user) and verify_password(body.password, user["password_hash"])  # type: ignore[index]
        if not ok:
            if not login_limiter.hit(ip):
                raise ApiError(429, "Слишком много попыток. Подождите 15 минут.")
            raise ApiError(401, "Неверный логин или пароль")
        if user["is_banned"]:  # type: ignore[index]
            raise ApiError(403, "Аккаунт заблокирован администратором")
        set_session(response, await store.create_session(user["id"], ip, SESSION_DAYS))  # type: ignore[index]
        return {"user": public_user(user)}  # type: ignore[arg-type]

    @app.post("/api/logout")
    async def logout(request: Request, response: Response) -> dict:
        token = request.cookies.get(COOKIE)
        if token:
            await store.delete_session(token)
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.post("/api/reset")
    async def reset(body: ResetIn, request: Request, response: Response) -> dict:
        ip = client_ip(request)
        if not reset_limiter.hit(ip):
            raise ApiError(429, "Слишком много попыток. Подождите 15 минут.")
        if not 6 <= len(body.password) <= 128:
            raise ApiError(400, "Новый пароль должен быть не короче 6 символов")
        user = await store.check_reset_code(body.login.strip(), body.code)
        if not user:
            raise ApiError(400, "Код неверный или устарел. Попросите админа выдать новый.")
        await store.set_password(user["id"], body.password)
        set_session(response, await store.create_session(user["id"], ip, SESSION_DAYS))
        return {"user": public_user(user)}

    @app.get("/api/me")
    async def me(user: dict = Depends(current_user)) -> dict:
        return {"user": public_user(user)}

    # --------------------------------------------------------- requests
    @app.get("/api/requests")
    async def list_requests(user: dict = Depends(current_user)) -> dict:
        return {"items": await store.list_requests(user["id"])}

    @app.post("/api/requests")
    async def create_request(body: RequestIn, user: dict = Depends(current_user)) -> dict:
        text = re.sub(r"[ \t]+", " ", body.text).strip()
        text = re.sub(r"\n{3,}", "\n\n", text)
        if len(text) < 2:
            raise ApiError(400, "Напишите, что ищете")
        if len(text) > 500:
            raise ApiError(400, "Слишком длинно — максимум 500 символов")
        now = now_utc()
        if cfg.web_request_cooldown_sec and await store.count_requests_since(
            user["id"], now - timedelta(seconds=cfg.web_request_cooldown_sec)
        ):
            raise ApiError(429, f"Не так быстро — новый запрос можно через {cfg.web_request_cooldown_sec} сек.")
        if await store.count_requests_since(user["id"], now - timedelta(days=1)) >= cfg.web_requests_per_day:
            raise ApiError(429, "Лимит запросов на сегодня исчерпан")
        request_id = await store.create_request(user["id"], text)
        return {"id": request_id}

    @app.get("/api/requests/{request_id}")
    async def get_request(request_id: int, seen: int = 0, user: dict = Depends(current_user)) -> dict:
        req = await store.get_request(user["id"], request_id)
        if not req:
            raise ApiError(404, "Запрос не найден")
        if seen:
            await store.mark_seen(user["id"], request_id)
        return req

    @app.post("/api/requests/{request_id}/close")
    async def close_request(request_id: int, user: dict = Depends(current_user)) -> dict:
        return {"ok": await store.close_request(user["id"], request_id)}

    @app.get("/media/{name}")
    async def media(name: str, user: dict = Depends(current_user)) -> FileResponse:
        if not MEDIA_RE.match(name) or await store.media_owner(name) != user["id"]:
            raise ApiError(404, "Нет файла")
        path = media_dir / name
        if not path.exists():
            raise ApiError(404, "Нет файла")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    return app


def main() -> None:
    import uvicorn

    cfg = load_config()
    uvicorn.run(create_app(cfg), host=cfg.web_host, port=cfg.web_port, proxy_headers=False)


if __name__ == "__main__":
    main()
