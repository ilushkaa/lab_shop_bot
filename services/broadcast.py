"""Рассылка copy_message с паузой 0.05 с. Не блокирует обработку оплат."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from database import crud
from database.engine import async_session

logger = logging.getLogger(__name__)

_guard = asyncio.Lock()
_running = False
_tasks: set[asyncio.Task[None]] = set()


def is_running() -> bool:
    return _running


async def start_broadcast(
    bot: Bot,
    *,
    from_chat_id: int,
    message_id: int,
    admin_chat_id: int,
) -> bool:
    """Ставит рассылку в фон. False, если предыдущая ещё идёт."""
    global _running
    async with _guard:
        if _running:
            return False
        _running = True
    task = asyncio.create_task(
        _run(bot, from_chat_id=from_chat_id, message_id=message_id, admin_chat_id=admin_chat_id)
    )
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


async def _run(bot: Bot, *, from_chat_id: int, message_id: int, admin_chat_id: int) -> None:
    global _running
    delivered = 0
    failed = 0
    try:
        async with async_session() as session:
            user_ids = await crud.list_active_user_ids(session)
            await session.commit()
        for user_id in user_ids:
            try:
                await bot.copy_message(
                    chat_id=user_id,
                    from_chat_id=from_chat_id,
                    message_id=message_id,
                )
                delivered += 1
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after)
                try:
                    await bot.copy_message(
                        chat_id=user_id,
                        from_chat_id=from_chat_id,
                        message_id=message_id,
                    )
                    delivered += 1
                except Exception:
                    logger.info("Повтор рассылки не удался: user=%s", user_id)
                    failed += 1
            except TelegramForbiddenError:
                failed += 1
            except Exception:
                logger.exception("Ошибка рассылки user=%s", user_id)
                failed += 1
            await asyncio.sleep(0.05)
        text = (
            "✅ <b>Рассылка завершена</b>\n"
            "━━━━━━━━━━━━\n"
            f"Доставлено: <b>{delivered}</b>\n"
            f"Ошибок: <b>{failed}</b>"
        )
        try:
            await bot.send_message(admin_chat_id, text)
        except Exception:
            logger.exception("Не удалось отправить отчёт о рассылке")
        logger.info("Рассылка: доставлено %s, ошибок %s", delivered, failed)
    finally:
        async with _guard:
            _running = False
