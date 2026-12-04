"""Показ экранов и сброс FSM с сохранением промокода."""

from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from utils.texts import BTN_HELP, BTN_MAIN_MENU

logger = logging.getLogger(__name__)


def is_navigation_text(text: str | None) -> bool:
    if not text:
        return False
    if text.startswith("/"):
        return True
    return text in {BTN_MAIN_MENU, BTN_HELP}


async def reset_state_keep_promo(state: FSMContext) -> None:
    data = await state.get_data()
    promo = data.get("promo_code")
    await state.clear()
    if isinstance(promo, str) and promo.strip():
        await state.update_data(promo_code=promo.strip().upper())


async def promo_code_from_state(state: FSMContext) -> str | None:
    data = await state.get_data()
    promo = data.get("promo_code")
    if isinstance(promo, str) and promo.strip():
        return promo.strip().upper()
    return None


async def show_screen(
    event: Message | CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    ack: bool = True,
) -> None:
    if isinstance(event, CallbackQuery):
        if ack:
            await event.answer()
        message = event.message
        if not isinstance(message, Message):
            return
        try:
            await message.edit_text(text, reply_markup=reply_markup)
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
            try:
                await message.answer(text, reply_markup=reply_markup)
            except TelegramBadRequest:
                logger.exception("Не удалось показать экран")
        return
    await event.answer(text, reply_markup=reply_markup)
