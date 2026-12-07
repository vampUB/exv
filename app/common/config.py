from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: str = ".env") -> None:
    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Config:
    links_bot_token: str
    express_bot_token: str
    master_bot_token: str
    db_path: str
    mirror_db_path: str
    tenants_dir: str
    owner_id: int
    # --- сайт для покупателей ---
    web_media_dir: str = "web_media"
    web_host: str = "127.0.0.1"
    web_port: int = 8080
    web_brand: str = "Express"
    web_admin_tg: str = ""              # @username админа для восстановления пароля
    web_reg_ip_cooldown_days: int = 7   # одна регистрация с одного IP раз в N дней (0 — выкл)
    web_requests_per_day: int = 30
    web_request_cooldown_sec: int = 20
    web_trusted_proxies: tuple[str, ...] = ("127.0.0.1", "::1")
    web_cookie_secure: bool = False


class ConfigError(RuntimeError):
    pass


def load_config(*, require_links: bool = False, require_express: bool = False, require_master: bool = False) -> Config:
    _load_dotenv()
    owner_raw = os.getenv("OWNER_ID", "2223555").strip()
    try:
        owner_id = int(owner_raw)
    except ValueError as exc:
        raise ConfigError("OWNER_ID должен быть числом") from exc

    cfg = Config(
        links_bot_token=os.getenv("LINKS_BOT_TOKEN", "").strip(),
        express_bot_token=os.getenv("EXPRESS_BOT_TOKEN", "").strip(),
        master_bot_token=os.getenv("MASTER_BOT_TOKEN", "").strip(),
        db_path=os.getenv("DB_PATH", "bot_data.sqlite3").strip(),
        mirror_db_path=os.getenv("MIRROR_DB_PATH", "mirror_data.sqlite3").strip(),
        tenants_dir=os.getenv("TENANTS_DIR", "tenants").strip(),
        owner_id=owner_id,
        web_media_dir=os.getenv("WEB_MEDIA_DIR", "").strip()
        or str(Path(os.getenv("DB_PATH", "bot_data.sqlite3").strip()).resolve().parent / "web_media"),
        web_host=os.getenv("WEB_HOST", "127.0.0.1").strip(),
        web_port=int(os.getenv("WEB_PORT", "8080")),
        web_brand=os.getenv("WEB_BRAND", "Express").strip() or "Express",
        web_admin_tg=os.getenv("WEB_ADMIN_TG", "").strip().lstrip("@"),
        web_reg_ip_cooldown_days=int(os.getenv("WEB_REG_IP_COOLDOWN_DAYS", "7")),
        web_requests_per_day=int(os.getenv("WEB_REQUESTS_PER_DAY", "30")),
        web_request_cooldown_sec=int(os.getenv("WEB_REQUEST_COOLDOWN_SEC", "20")),
        web_trusted_proxies=tuple(
            x.strip() for x in os.getenv("WEB_TRUSTED_PROXIES", "127.0.0.1,::1").split(",") if x.strip()
        ),
        web_cookie_secure=os.getenv("WEB_COOKIE_SECURE", "0").strip() in {"1", "true", "yes"},
    )
    if require_links and not cfg.links_bot_token:
        raise ConfigError("Заполните LINKS_BOT_TOKEN в .env")
    if require_express and not cfg.express_bot_token:
        raise ConfigError("Заполните EXPRESS_BOT_TOKEN в .env")
    if require_master and not cfg.master_bot_token:
        raise ConfigError("Заполните MASTER_BOT_TOKEN в .env")
    return cfg
