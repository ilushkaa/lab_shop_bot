"""Каталог: номер лабораторной → вариант → карточка."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from database import crud
from keyboards import inline
from services.files import get_available_labs, get_file_path, get_variants
from services.pricing import lab_of_day_offer, make_quote
from utils.callbacks import parse_ints
from utils import texts
from utils.ui import promo_code_from_state, reset_state_keep_promo, show_screen

router = Router(name="catalog")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


async def open_catalog(
    event: Message | CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    *,
    ack: bool = True,
    reset: bool = True,
) -> None:
    if reset:
        await reset_state_keep_promo(state)
    labs = get_available_labs()
    if not labs:
        await show_screen(event, texts.catalog_empty(), inline.empty_catalog(), ack=ack)
        return
    day_lab, day_percent = await lab_of_day_offer(session)
    shown = day_lab if day_lab in labs else None
    await show_screen(
        event,
        texts.catalog(shown, day_percent if shown else 0),
        inline.catalog(labs, shown, day_percent if shown else 0),
        ack=ack,
    )


async def open_variants(
    event: Message | CallbackQuery,
    lab_number: int,
    session: AsyncSession,
    *,
    ack: bool = True,
) -> None:
    numbers = get_variants(lab_number)
    if not numbers:
        await show_screen(event, texts.variants_empty(), inline.empty_catalog(), ack=ack)
        return
    day_lab, day_percent = await lab_of_day_offer(session)
    percent = day_percent if day_lab == lab_number else 0
    await show_screen(
        event,
        texts.variants(lab_number, day_percent=percent),
        inline.variants(lab_number, numbers),
        ack=ack,
    )


async def open_product(
    event: Message | CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
    lab_number: int,
    variant: int,
    *,
    ack: bool = True,
) -> None:
    path = get_file_path(lab_number, variant)
    if path is None:
        await open_variants(event, lab_number, session, ack=ack)
        return
    user_id = event.from_user.id if event.from_user else 0
    stored = await promo_code_from_state(state)
    quote = await make_quote(
        session,
        lab_number=lab_number,
        promo_code=stored,
    )
    if quote.promo_block in {"ended", "missing"}:
        await state.update_data(promo_code=None)
    total, count = await crud.rating_summary(session, lab_number, variant)
    comments = await crud.recent_comments(session, lab_number, variant)
    owned = await crud.has_paid(session, user_id, lab_number, variant) if user_id else False
    await show_screen(
        event,
        texts.product_card(
            lab_number=lab_number,
            variant=variant,
            extension=path.suffix.lstrip(".").upper(),
            quote=quote,
            rating_total=total,
            rating_count=count,
            comments=comments,
            already_owned=owned,
        ),
        inline.product(lab_number, variant, quote.final),
        ack=ack,
    )


@router.message(Command("catalog"))
async def cmd_catalog(message: Message, session: AsyncSession, state: FSMContext) -> None:
    await open_catalog(message, state, session)


@router.callback_query(F.data == "menu:catalog")
async def cb_catalog(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await open_catalog(callback, state, session)


@router.callback_query(F.data.startswith("lab:"))
async def cb_lab(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    parsed = parse_ints(callback.data or "", "lab")
    if not parsed or len(parsed) != 1:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    await reset_state_keep_promo(state)
    await open_variants(callback, parsed[0], session)


@router.callback_query(F.data.startswith("var:"))
async def cb_variant(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    parsed = parse_ints(callback.data or "", "var")
    if not parsed or len(parsed) != 2:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    lab_number, variant = parsed
    await open_product(callback, session, state, lab_number, variant)
