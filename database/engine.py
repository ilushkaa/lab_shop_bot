"""Асинхронный движок SQLAlchemy и создание таблиц."""

from __future__ import annotations

import logging

from sqlalchemy import event, inspect
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

import config
from database.models import Base, Setting

logger = logging.getLogger(__name__)


def _build_engine() -> AsyncEngine:
    url = config.DB_URL
    if url.startswith("sqlite"):
        engine = create_async_engine(url, echo=False, connect_args={"timeout": 30})

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(dbapi_connection, connection_record) -> None:  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

        return engine
    return create_async_engine(
        url,
        echo=False,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


engine = _build_engine()
async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


def _add_promo_lab_column(sync_conn) -> None:  # noqa: ANN001
    """Старые базы создавались без привязки промокода к лабораторной."""
    inspector = inspect(sync_conn)
    if not inspector.has_table("promo_codes"):
        return
    names = {column["name"] for column in inspector.get_columns("promo_codes")}
    if "lab_number" in names:
        return
    sync_conn.exec_driver_sql("ALTER TABLE promo_codes ADD COLUMN lab_number INTEGER")
    logger.info("В promo_codes добавлен столбец lab_number")


async def init_db() -> None:
    """Создаёт таблицы и записывает цену по умолчанию, если её ещё нет."""
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(_add_promo_lab_column)
    async with async_session() as session:
        current = await session.get(Setting, "default_price")
        if current is None:
            session.add(Setting(key="default_price", value=str(config.DEFAULT_PRICE)))
            await session.commit()
            logger.info("Сохранена стартовая цена: %s ⭐", config.DEFAULT_PRICE)
        else:
            logger.info("Текущая цена в базе: %s ⭐", current.value)
