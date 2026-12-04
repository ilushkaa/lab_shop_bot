"""Профиль, история, топ и ввод промокода."""

from __future__ import annotations

import logging
import re

from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from database import crud
from keyboards import inline
from states.user_states import ProfileStates
from utils import texts
from utils.ui import is_navigation_text, promo_code_from_state, reset_state_keep_promo, show_screen

logger = logging.getLogger(__name__)

router = Router(name="profile")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

_CODE_RE = re.compile(r"^[A-Z0-9_-]{3,32}$")


async def open_profile(
    event: Message | CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
    *,
    ack: bool = True,
    reset: bool = True,
) -> None:
    if reset:
        await reset_state_keep_promo(state)
    user_id = event.from_user.id if event.from_user else 0
    user = await crud.get_user(session, user_id)
    if user is None:
        await show_screen(event, texts.help_text(), inline.help_menu(), ack=ack)
        return
    code = await promo_code_from_state(state)
    percent: int | None = None
    promo_lab: int | None = None
    if code:
        promo = await crud.get_promo_by_code(session, code)
        if promo is None or promo.uses_left <= 0 or promo.lab_number is None:
            await state.update_data(promo_code=None)
            code = None
        else:
            percent = promo.discount_percent
            promo_lab = promo.lab_number
    await show_screen(
        event,
        texts.profile(user, promo_code=code, promo_percent=percent, promo_lab=promo_lab),
        inline.profile(has_promo=bool(code)),
        ack=ack,
    )


@router.message(Command("profile"))
async def cmd_profile(message: Message, session: AsyncSession, state: FSMContext) -> None:
    await open_profile(message, session, state)


@router.callback_query(F.data == "menu:profile")
async def cb_profile(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await open_profile(callback, session, state)


@router.callback_query(F.data == "profile:history")
async def cb_history(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await reset_state_keep_promo(state)
    user_id = callback.from_user.id
    purchases = await crud.list_purchases(session, user_id, limit=10)
    await show_screen(callback, texts.history(purchases), inline.history())


async def _show_top(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
    *,
    weekly: bool,
) -> None:
    await reset_state_keep_promo(state)
    if weekly:
        since = crud.week_start()
        buyers = await crud.top_buyers_since(session, since, limit=10)
        rank = await crud.user_rank_since(session, callback.from_user.id, since)
    else:
        buyers = await crud.top_buyers(session, limit=10)
        rank = await crud.user_rank(session, callback.from_user.id)
    await show_screen(callback, texts.top(buyers, rank, weekly=weekly), inline.top(weekly=weekly))


@router.callback_query(F.data == "menu:top")
async def cb_top(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await _show_top(callback, session, state, weekly=False)


@router.callback_query(F.data == "menu:top:week")
async def cb_top_week(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await _show_top(callback, session, state, weekly=True)


@router.callback_query(F.data == "profile:promo")
async def cb_promo(callback: CallbackQuery, state: FSMContext) -> None:
    active = await promo_code_from_state(state)
    await state.set_state(ProfileStates.enter_promo)
    await show_screen(callback, texts.promo_prompt(active), inline.promo_wait())


@router.callback_query(F.data == "profile:promo_clear")
async def cb_promo_clear(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    await state.update_data(promo_code=None)
    await callback.answer(texts.promo_cleared(), show_alert=True)
    await open_profile(callback, session, state, ack=False)


@router.message(ProfileStates.enter_promo, F.text)
async def on_promo_text(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if is_navigation_text(message.text):
        raise SkipHandler()
    raw = (message.text or "").strip().upper()
    if _CODE_RE.fullmatch(raw) is None:
        await message.answer(texts.promo_invalid(), reply_markup=inline.promo_wait())
        return
    promo = await crud.get_promo_by_code(session, raw)
    if promo is None or promo.lab_number is None:
        await message.answer(texts.promo_invalid(), reply_markup=inline.promo_wait())
        return
    if promo.uses_left <= 0:
        await message.answer(texts.promo_ended(), reply_markup=inline.promo_wait())
        return
    await state.update_data(promo_code=promo.code)
    await state.set_state(None)
    await message.answer(
        texts.promo_applied(promo.code, promo.discount_percent, promo.uses_left, promo.lab_number)
    )
    await open_profile(message, session, state, reset=False)
    logger.info("Пользователь %s применил промокод %s", message.from_user.id if message.from_user else 0, promo.code)


@router.message(ProfileStates.enter_promo)
async def on_promo_not_text(message: Message) -> None:
    if is_navigation_text(message.text):
        raise SkipHandler()
    await message.answer("Отправьте промокод текстом.", reply_markup=inline.promo_wait())
