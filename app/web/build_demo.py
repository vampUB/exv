"""Собирает статическое демо сайта (без сервера и Telegram) в папку.

    python -m app.web.build_demo dist/demo

Получится index.html + app.css + app.js + demo.js — можно открыть локально
или выложить на любой статический хостинг, чтобы показать заказчику.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).parent


def build(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    html = html.replace('href="/static/app.css', 'href="app.css').replace('src="/static/app.js', 'src="app.js')
    html = html.replace('<script src="app.js', '<script src="demo.js" defer></script>\n  <script src="app.js', 1)
    html = html.replace("<title>Express — продавцы ответят сами</title>", "<title>Express — демо</title>")
    (out / "index.html").write_text(html, encoding="utf-8")
    shutil.copy(ROOT / "static" / "app.css", out / "app.css")
    shutil.copy(ROOT / "static" / "app.js", out / "app.js")
    shutil.copy(ROOT / "demo" / "demo.js", out / "demo.js")
    return out


if __name__ == "__main__":
    print(build(Path(sys.argv[1] if len(sys.argv) > 1 else "dist/demo")))
