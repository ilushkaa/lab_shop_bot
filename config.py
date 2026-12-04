"""Настройки бота из окружения и .env."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _require_token() -> str:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token.startswith("123456789:replace"):
        raise RuntimeError(
            "BOT_TOKEN не задан. Скопируйте .env.example в .env и вставьте токен из @BotFather."
        )
    if ":" not in token:
        raise RuntimeError("BOT_TOKEN выглядит некорректно: в токене BotFather есть двоеточие.")
    return token


def _parse_admin_ids(raw: str) -> set[int]:
    ids: set[int] = set()
    for part in raw.split(","):
        piece = part.strip()
        if not piece:
            continue
        if not piece.isdigit():
            raise RuntimeError(f"ADMIN_IDS содержит нечисловое значение: {piece}")
        ids.add(int(piece))
    return ids


def _resolve_sqlite_url(raw: str) -> str:
    prefix = "sqlite+aiosqlite:///"
    if not raw.startswith(prefix):
        return raw
    # Четыре слэша — уже абсолютный unix-путь, не трогаем.
    if raw.startswith("sqlite+aiosqlite:////"):
        return raw
    relative = raw.removeprefix(prefix)
    path = Path(relative)
    if path.is_absolute():
        return f"{prefix}{path.as_posix()}"
    absolute = (BASE_DIR / path).resolve()
    return f"{prefix}{absolute.as_posix()}"


def _parse_price(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError("DEFAULT_PRICE должен быть целым числом звёзд.") from exc
    if value < 1:
        raise RuntimeError("DEFAULT_PRICE должен быть целым числом звёзд >= 1.")
    return value


def _parse_log_level(raw: str) -> str:
    name = raw.strip().upper() or "INFO"
    if not isinstance(getattr(logging, name, None), int):
        return "INFO"
    return name


BOT_TOKEN = _require_token()
ADMIN_IDS = _parse_admin_ids(os.getenv("ADMIN_IDS", ""))
DEFAULT_PRICE = _parse_price(os.getenv("DEFAULT_PRICE", "5"))
DB_URL = _resolve_sqlite_url(os.getenv("DB_URL", "sqlite+aiosqlite:///bot.db").strip())
LOG_LEVEL = _parse_log_level(os.getenv("LOG_LEVEL", "INFO"))
LOG_FILE = BASE_DIR / "bot.log"

_labs = Path(os.getenv("LABS_DIR", "labs").strip() or "labs")
LABS_DIR = _labs if _labs.is_absolute() else (BASE_DIR / _labs).resolve()

# Скидки — целые проценты. Лабу дня и её процент задаёт администратор.
MIN_STARS = 1
