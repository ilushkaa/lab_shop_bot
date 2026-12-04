"""Старт и главное меню."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from keyboards import inline, reply
from services.pricing import lab_of_day_offer
from utils import texts
from utils.texts import BTN_MAIN_MENU
from utils.ui import reset_state_keep_promo, show_screen

logger = logging.getLogger(__name__)

router = Router(name="start")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


async def open_main_menu(
    event: Message | CallbackQuery,
    is_admin: bool,
    state: FSMContext,
    session: AsyncSession,
    *,
    ack: bool = True,
    reset: bool = True,
) -> None:
    if reset:
        await reset_state_keep_promo(state)
    lab_day, day_percent = await lab_of_day_offer(session)
    await show_screen(
        event,
        texts.main_menu(lab_day, day_percent),
        inline.main_menu(is_admin),
        ack=ack,
    )


async def send_welcome(message: Message, is_admin: bool, state: FSMContext, session: AsyncSession) -> None:
    await reset_state_keep_promo(state)
    caption = texts.welcome(message.from_user.full_name if message.from_user else "друг")
    keyboard = reply.main_keyboard()
    try:
        await message.answer_photo(
            texts.WELCOME_PHOTO_URL,
            caption=caption,
            reply_markup=keyboard,
            request_timeout=12,
        )
    except Exception:
        logger.info("Приветственное фото недоступно, отправляю текст")
        await message.answer(caption, reply_markup=keyboard)
    await open_main_menu(message, is_admin, state, session, reset=False)


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    is_admin: bool,
    state: FSMContext,
    session: AsyncSession,
    is_new_user: bool = False,
) -> None:
    if is_new_user:
        await send_welcome(message, is_admin, state, session)
        return
    await open_main_menu(message, is_admin, state, session)


@router.message(F.text == BTN_MAIN_MENU)
async def reply_main(message: Message, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    await open_main_menu(message, is_admin, state, session)


@router.callback_query(F.data == "menu:main")
async def cb_main(callback: CallbackQuery, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    await open_main_menu(callback, is_admin, state, session)
