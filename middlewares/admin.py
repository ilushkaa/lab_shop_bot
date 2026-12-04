"""Флаг администратора и блокировка забаненных пользователей."""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, PreCheckoutQuery, TelegramObject

import config
from database.models import User
from utils.texts import banned

logger = logging.getLogger(__name__)


class AdminMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        data["is_admin"] = bool(user is not None and user.id in config.ADMIN_IDS)
        return await handler(event, data)


class BanMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        session = data.get("session")
        if user is None or session is None or user.id in config.ADMIN_IDS:
            return await handler(event, data)
        # Успешную оплату не глотаем: хэндлер сам вернёт звёзды, если аккаунт уже забанен.
        if isinstance(event, Message) and event.successful_payment is not None:
            return await handler(event, data)
        db_user = await session.get(User, user.id)
        if db_user is None or not db_user.is_banned:
            return await handler(event, data)
        logger.info("Заблокированный пользователь %s отклонён", user.id)
        if isinstance(event, Message):
            await event.answer(banned())
        elif isinstance(event, CallbackQuery):
            await event.answer("Аккаунт заблокирован", show_alert=True)
        elif isinstance(event, PreCheckoutQuery):
            await event.answer(ok=False, error_message="Аккаунт заблокирован")
        return None
