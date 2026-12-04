"""Справка и поддержка оплаты."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from keyboards import inline
from utils import texts
from utils.texts import BTN_HELP
from utils.ui import reset_state_keep_promo, show_screen

router = Router(name="help")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


async def open_help(
    event: Message | CallbackQuery,
    state: FSMContext,
    *,
    ack: bool = True,
) -> None:
    await reset_state_keep_promo(state)
    await show_screen(event, texts.help_text(), inline.help_menu(), ack=ack)


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext) -> None:
    await open_help(message, state)


@router.message(Command("paysupport"))
async def cmd_paysupport(message: Message, state: FSMContext) -> None:
    await reset_state_keep_promo(state)
    user_id = message.from_user.id if message.from_user else 0
    await message.answer(texts.paysupport(user_id), reply_markup=inline.help_menu())


@router.message(F.text == BTN_HELP)
async def reply_help(message: Message, state: FSMContext) -> None:
    await open_help(message, state)


@router.callback_query(F.data == "menu:help")
async def cb_help(callback: CallbackQuery, state: FSMContext) -> None:
    await open_help(callback, state)
