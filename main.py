"""Точка входа магазина лабораторных.

FSM по умолчанию хранится в памяти процесса. Чтобы перейти на Redis:

    pip install redis
    from aiogram.fsm.storage.redis import RedisStorage
    storage = RedisStorage.from_url("redis://localhost:6379/0")
"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault, ErrorEvent

import config
from database.engine import engine, init_db
from handlers.admin import router as admin_router
from handlers.catalog import router as catalog_router
from handlers.help import router as help_router
from handlers.payment import router as payment_router
from handlers.profile import router as profile_router
from handlers.start import router as start_router
from middlewares import AdminMiddleware, BanMiddleware, DbSessionMiddleware, UserSyncMiddleware
from services.files import get_available_labs

logger = logging.getLogger(__name__)

PUBLIC_COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="catalog", description="Каталог работ"),
    BotCommand(command="profile", description="Мой профиль"),
    BotCommand(command="help", description="Помощь"),
    BotCommand(command="paysupport", description="Поддержка оплаты"),
]
ADMIN_COMMANDS = PUBLIC_COMMANDS + [BotCommand(command="admin", description="Админ-панель")]


def setup_logging() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    level = getattr(logging, config.LOG_LEVEL, logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level)
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(formatter)
    file_handler = logging.FileHandler(config.LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(stream)
    root.addHandler(file_handler)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("aiogram").setLevel(level)


def register_middlewares(dispatcher: Dispatcher) -> None:
    for observer in (
        dispatcher.message,
        dispatcher.callback_query,
        dispatcher.pre_checkout_query,
    ):
        observer.middleware(DbSessionMiddleware())
        observer.middleware(UserSyncMiddleware())
        observer.middleware(BanMiddleware())
        observer.middleware(AdminMiddleware())


async def setup_commands(bot: Bot) -> None:
    await bot.set_my_commands(PUBLIC_COMMANDS, scope=BotCommandScopeDefault())
    for admin_id in config.ADMIN_IDS:
        try:
            await bot.set_my_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=admin_id))
        except Exception:
            logger.warning("Не удалось записать команды для админа %s (чат ещё не открыт)", admin_id)


async def on_error(event: ErrorEvent) -> bool:
    logger.exception("Необработанная ошибка апдейта: %s", event.exception)
    update = event.update
    try:
        if update.callback_query is not None:
            await update.callback_query.answer("Произошла ошибка. Попробуйте ещё раз.", show_alert=True)
        elif update.message is not None:
            await update.message.answer("⚠️ Что-то пошло не так. Откройте /start и повторите действие.")
    except Exception:
        logger.exception("Не удалось сообщить пользователю об ошибке")
    return True


async def on_startup(bot: Bot) -> None:
    await init_db()
    labs = get_available_labs()
    logger.info("Доступные лабораторные: %s", labs or "нет файлов")
    if not config.ADMIN_IDS:
        logger.warning("ADMIN_IDS пуст — админ-панель никому не доступна")
    await setup_commands(bot)
    me = await bot.get_me()
    logger.info("Бот @%s запущен", me.username)


async def on_shutdown() -> None:
    logger.info("Остановка бота")
    await engine.dispose()


async def main() -> None:
    if sys.version_info < (3, 11):
        raise RuntimeError("Нужен Python 3.11 или новее")
    setup_logging()
    bot = Bot(
        token=config.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    # MemoryStorage сбрасывается при перезапуске (промокод в FSM тоже).
    # RedisStorage подключается так, как в шапке этого файла.
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.startup.register(on_startup)
    dispatcher.shutdown.register(on_shutdown)
    register_middlewares(dispatcher)
    dispatcher.include_routers(
        start_router,
        help_router,
        profile_router,
        catalog_router,
        payment_router,
        admin_router,
    )
    dispatcher.errors.register(on_error)
    await dispatcher.start_polling(
        bot,
        allowed_updates=dispatcher.resolve_used_update_types(),
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
