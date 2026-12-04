"""Админ-панель: цена, рассылка, возврат Stars, статистика, промокоды, баны."""

from __future__ import annotations

import asyncio
import logging
import re

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import config
from database import crud
from database.models import Purchase, PurchaseStatus
from keyboards import inline
from services import broadcast
from services.files import get_available_labs
from services.pricing import lab_of_day_offer
from states.admin_states import AdminStates
from utils import texts
from utils.callbacks import parse_ints
from utils.ui import is_navigation_text, reset_state_keep_promo, show_screen

logger = logging.getLogger(__name__)

router = Router(name="admin")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

_PROMO_RE = re.compile(r"^[A-Z0-9_-]{3,32}$")
_refund_lock = asyncio.Lock()


async def _deny(event: Message | CallbackQuery, is_admin: bool) -> bool:
    if is_admin:
        return False
    if isinstance(event, CallbackQuery):
        await event.answer("Только для администраторов", show_alert=True)
    else:
        await event.answer(texts.admin_denied())
    return True


async def open_admin(
    event: Message | CallbackQuery,
    state: FSMContext,
    *,
    ack: bool = True,
    reset: bool = True,
) -> None:
    if reset:
        await reset_state_keep_promo(state)
    await show_screen(event, texts.admin_menu(), inline.admin_menu(), ack=ack)


async def _show_promos(event: Message | CallbackQuery, session: AsyncSession, *, ack: bool = True) -> None:
    promos = await crud.list_promos(session, limit=30)
    total_note = len(promos) >= 30
    await show_screen(
        event,
        texts.admin_promos(promos, total_note),
        inline.admin_promos(promos),
        ack=ack,
    )


async def _show_users(event: Message | CallbackQuery, session: AsyncSession, *, ack: bool = True) -> None:
    users = await crud.list_recent_users(session, limit=20)
    total = await crud.count_users(session)
    await show_screen(
        event,
        texts.admin_users(total, len(users)),
        inline.admin_users(users),
        ack=ack,
    )


async def _ask_refund_confirm(
    event: Message | CallbackQuery,
    state: FSMContext,
    *,
    user_id: int,
    charge_id: str,
    lab_number: int | None,
    variant: int | None,
    price: int | None,
    purchase_id: int | None,
    ack: bool = True,
) -> None:
    await state.update_data(
        refund_user_id=user_id,
        refund_charge_id=charge_id,
        refund_purchase_id=purchase_id,
        refund_all=False,
    )
    await state.set_state(AdminStates.refund_confirm)
    await show_screen(
        event,
        texts.admin_refund_confirm(
            user_id=user_id,
            charge_id=charge_id,
            lab_number=lab_number,
            variant=variant,
            price=price,
            in_database=purchase_id is not None,
        ),
        inline.admin_refund_confirm(),
        ack=ack,
    )


async def _prepare_purchase_confirm(
    event: Message | CallbackQuery,
    state: FSMContext,
    purchase: Purchase,
    *,
    ack: bool = True,
) -> None:
    if purchase.status == PurchaseStatus.refunded:
        await show_screen(event, texts.admin_refund_already(), inline.admin_back(), ack=ack)
        return
    await _ask_refund_confirm(
        event,
        state,
        user_id=purchase.user_id,
        charge_id=purchase.charge_id,
        lab_number=purchase.lab_number,
        variant=purchase.variant,
        price=purchase.price_stars,
        purchase_id=purchase.id,
        ack=ack,
    )


@router.message(Command("admin"))
async def cmd_admin(message: Message, is_admin: bool, state: FSMContext) -> None:
    if await _deny(message, is_admin):
        return
    await open_admin(message, state)


@router.callback_query(F.data == "menu:admin")
async def cb_admin(callback: CallbackQuery, is_admin: bool, state: FSMContext) -> None:
    if await _deny(callback, is_admin):
        return
    await open_admin(callback, state)


@router.callback_query(F.data == "admin:cancel")
async def cb_cancel(callback: CallbackQuery, is_admin: bool, state: FSMContext) -> None:
    if await _deny(callback, is_admin):
        return
    await open_admin(callback, state)


@router.callback_query(F.data == "admin:price")
async def cb_price(
    callback: CallbackQuery,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(callback, is_admin):
        return
    current = await crud.get_default_price(session)
    await state.set_state(AdminStates.change_price)
    await show_screen(callback, texts.admin_price_prompt(current), inline.admin_cancel())


@router.message(AdminStates.change_price, F.text)
async def on_price(message: Message, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 1_000_000):
        await message.answer(texts.admin_price_bad(), reply_markup=inline.admin_cancel())
        return
    price = int(raw)
    await crud.set_default_price(session, price)
    await reset_state_keep_promo(state)
    await message.answer(texts.admin_price_saved(price))
    await open_admin(message, state, reset=False)
    logger.info("Админ %s сменил цену на %s", message.from_user.id if message.from_user else 0, price)


async def _show_lab_day(
    event: Message | CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
    *,
    ack: bool = True,
) -> None:
    lab_number, percent = await lab_of_day_offer(session)
    await state.set_state(AdminStates.lab_day_number)
    await show_screen(
        event,
        texts.admin_lab_day_prompt(lab_number, percent, get_available_labs()),
        inline.admin_lab_day(get_available_labs(), can_delete=lab_number is not None),
        ack=ack,
    )


@router.callback_query(F.data == "admin:labday")
async def cb_lab_day(
    callback: CallbackQuery,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(callback, is_admin):
        return
    await _show_lab_day(callback, session, state)


@router.callback_query(F.data == "admin:labday:clear")
async def cb_lab_day_clear(
    callback: CallbackQuery,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(callback, is_admin):
        return
    await crud.delete_setting(session, "lab_of_day")
    await crud.delete_setting(session, "lab_of_day_percent")
    await callback.answer(texts.admin_lab_day_cleared(), show_alert=True)
    await _show_lab_day(callback, session, state, ack=False)
    logger.info("Админ %s удалил лабу дня", callback.from_user.id)


@router.callback_query(F.data.startswith("admin:labday:"))
async def cb_lab_day_pick(
    callback: CallbackQuery,
    is_admin: bool,
    state: FSMContext,
) -> None:
    if await _deny(callback, is_admin):
        return
    parsed = parse_ints(callback.data or "", "admin", "labday")
    if not parsed or len(parsed) != 1:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    lab_number = parsed[0]
    available = get_available_labs()
    if lab_number not in available:
        await callback.answer("Этой лабораторной нет в каталоге", show_alert=True)
        return
    await state.update_data(lab_day_number=lab_number)
    await state.set_state(AdminStates.lab_day_percent)
    await show_screen(
        callback,
        texts.admin_lab_day_percent_prompt(lab_number),
        inline.admin_cancel(),
    )


@router.message(AdminStates.lab_day_number, F.text)
async def on_lab_day_number(message: Message, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    raw = (message.text or "").strip()
    if raw == "0":
        await crud.delete_setting(session, "lab_of_day")
        await crud.delete_setting(session, "lab_of_day_percent")
        await reset_state_keep_promo(state)
        await message.answer(texts.admin_lab_day_cleared())
        await open_admin(message, state, reset=False)
        logger.info("Админ %s выключил лабу дня", message.from_user.id if message.from_user else 0)
        return
    if not raw.isdigit() or int(raw) < 1:
        await message.answer(texts.admin_lab_day_bad_number(), reply_markup=inline.admin_cancel())
        return
    lab_number = int(raw)
    available = get_available_labs()
    if lab_number not in available:
        await message.answer(
            texts.admin_lab_day_missing(lab_number, available),
            reply_markup=inline.admin_cancel(),
        )
        return
    await state.update_data(lab_day_number=lab_number)
    await state.set_state(AdminStates.lab_day_percent)
    await message.answer(texts.admin_lab_day_percent_prompt(lab_number), reply_markup=inline.admin_cancel())


@router.message(AdminStates.lab_day_percent, F.text)
async def on_lab_day_percent(message: Message, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 99):
        await message.answer(texts.admin_promo_bad_percent(), reply_markup=inline.admin_cancel())
        return
    data = await state.get_data()
    lab_number = data.get("lab_day_number")
    if not isinstance(lab_number, int):
        await reset_state_keep_promo(state)
        await message.answer("Шаг сброшен. Откройте лабу дня заново.")
        await open_admin(message, state, reset=False)
        return
    available = get_available_labs()
    if lab_number not in available:
        await reset_state_keep_promo(state)
        await message.answer(
            texts.admin_lab_day_missing(lab_number, available),
            reply_markup=inline.admin_cancel(),
        )
        return
    percent = int(raw)
    await crud.set_setting(session, "lab_of_day", str(lab_number))
    await crud.set_setting(session, "lab_of_day_percent", str(percent))
    await reset_state_keep_promo(state)
    await message.answer(texts.admin_lab_day_saved(lab_number, percent))
    await open_admin(message, state, reset=False)
    logger.info("Админ %s задал лабу дня %s −%s%%", message.from_user.id if message.from_user else 0, lab_number, percent)


@router.callback_query(F.data == "admin:broadcast")
async def cb_broadcast(callback: CallbackQuery, is_admin: bool, state: FSMContext) -> None:
    if await _deny(callback, is_admin):
        return
    if broadcast.is_running():
        await callback.answer(texts.admin_broadcast_busy(), show_alert=True)
        return
    await state.set_state(AdminStates.broadcast_wait_message)
    await show_screen(callback, texts.admin_broadcast_prompt(), inline.admin_cancel())


@router.message(AdminStates.broadcast_wait_message)
async def on_broadcast(message: Message, is_admin: bool, state: FSMContext, bot: Bot) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    has_content = any(
        (
            message.text,
            message.caption,
            message.photo,
            message.document,
            message.video,
            message.animation,
            message.audio,
            message.voice,
        )
    )
    if not has_content:
        await message.answer(texts.admin_broadcast_need_content(), reply_markup=inline.admin_cancel())
        return
    await reset_state_keep_promo(state)
    started = await broadcast.start_broadcast(
        bot,
        from_chat_id=message.chat.id,
        message_id=message.message_id,
        admin_chat_id=message.chat.id,
    )
    await message.answer(
        texts.admin_broadcast_started() if started else texts.admin_broadcast_busy(),
        reply_markup=inline.admin_menu(),
    )


@router.callback_query(F.data == "admin:refund")
async def cb_refund(callback: CallbackQuery, is_admin: bool, state: FSMContext) -> None:
    if await _deny(callback, is_admin):
        return
    await state.set_state(AdminStates.refund_user_id)
    await show_screen(callback, texts.admin_refund_user_prompt(), inline.admin_cancel())


@router.message(AdminStates.refund_user_id, F.text)
async def on_refund_user(
    message: Message,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(texts.admin_refund_bad_user(), reply_markup=inline.admin_cancel())
        return
    user = await crud.get_user(session, int(raw))
    if user is None:
        await message.answer(texts.admin_refund_unknown_user(), reply_markup=inline.admin_cancel())
        return
    paid = await crud.list_paid_purchases(session, user.id, limit=10)
    await state.update_data(refund_user_id=user.id)
    await state.set_state(AdminStates.refund_charge_id)
    await message.answer(
        texts.admin_refund_pick(user, bool(paid)),
        reply_markup=inline.admin_refund_choices(paid),
    )


async def _confirm_charge_text(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
    charge_id: str,
    user_id: int,
) -> None:
    purchase = await crud.get_purchase_by_charge(session, charge_id)
    if purchase is not None and purchase.user_id != user_id:
        await message.answer(texts.admin_refund_mismatch(), reply_markup=inline.admin_cancel())
        return
    if purchase is not None:
        await _prepare_purchase_confirm(message, state, purchase)
        return
    await _ask_refund_confirm(
        message,
        state,
        user_id=user_id,
        charge_id=charge_id,
        lab_number=None,
        variant=None,
        price=None,
        purchase_id=None,
    )


@router.message(AdminStates.refund_charge_id, F.text)
async def on_refund_charge(
    message: Message,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    data = await state.get_data()
    user_id = data.get("refund_user_id")
    if not isinstance(user_id, int):
        await message.answer(texts.admin_refund_user_prompt(), reply_markup=inline.admin_cancel())
        await state.set_state(AdminStates.refund_user_id)
        return
    raw = (message.text or "").strip()
    if raw == "-":
        last = await crud.list_paid_purchases(session, user_id, limit=1)
        if not last:
            await message.answer(texts.admin_refund_no_paid(), reply_markup=inline.admin_cancel())
            return
        await _prepare_purchase_confirm(message, state, last[0])
        return
    if len(raw) < 4 or len(raw) > 128:
        await message.answer("charge_id: от 4 до 128 символов, либо «-» для последней оплаты.", reply_markup=inline.admin_cancel())
        return
    await _confirm_charge_text(message, session, state, raw, user_id)


@router.callback_query(F.data.startswith("admin:rfd:"))
async def cb_refund_pick(
    callback: CallbackQuery,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(callback, is_admin):
        return
    parsed = parse_ints(callback.data or "", "admin", "rfd")
    if not parsed or len(parsed) != 1:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    purchase = await crud.get_purchase(session, parsed[0])
    if purchase is None:
        await callback.answer("Покупка не найдена", show_alert=True)
        return
    await _prepare_purchase_confirm(callback, state, purchase)


@router.callback_query(F.data == "admin:rfdlast")
async def cb_refund_last(
    callback: CallbackQuery,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(callback, is_admin):
        return
    data = await state.get_data()
    user_id = data.get("refund_user_id")
    if not isinstance(user_id, int):
        await callback.answer("Сначала укажите пользователя", show_alert=True)
        return
    last = await crud.list_paid_purchases(session, user_id, limit=1)
    if not last:
        await callback.answer(texts.admin_refund_no_paid(), show_alert=True)
        return
    await _prepare_purchase_confirm(callback, state, last[0])


@router.callback_query(F.data == "admin:rfdall")
async def cb_refund_all(
    callback: CallbackQuery,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(callback, is_admin):
        return
    data = await state.get_data()
    user_id = data.get("refund_user_id")
    if not isinstance(user_id, int):
        await callback.answer("Сначала укажите пользователя", show_alert=True)
        return
    paid = await crud.list_all_paid_purchases(session, user_id)
    if not paid:
        await callback.answer(texts.admin_refund_no_paid(), show_alert=True)
        return
    stars = sum(item.price_stars for item in paid)
    await state.update_data(
        refund_user_id=user_id,
        refund_all=True,
        refund_charge_id=None,
        refund_purchase_id=None,
    )
    await state.set_state(AdminStates.refund_confirm)
    await show_screen(
        callback,
        texts.admin_refund_all_confirm(user_id, len(paid), stars),
        inline.admin_refund_confirm(),
    )


async def _refund_star(bot: Bot, user_id: int, charge_id: str) -> tuple[bool, str]:
    """Возврат одной оплаты. Уже возвращённый платёж считается успехом."""

    async def _call() -> bool:
        return bool(
            await bot.refund_star_payment(user_id=user_id, telegram_payment_charge_id=charge_id)
        )

    try:
        ok = await _call()
        return ok, "" if ok else "Telegram вернул false"
    except TelegramRetryAfter as exc:
        await asyncio.sleep(float(exc.retry_after))
        try:
            ok = await _call()
            return ok, "" if ok else "Telegram вернул false"
        except TelegramBadRequest as retry_exc:
            lowered = str(retry_exc).lower()
            if "refund" in lowered or "already" in lowered:
                return True, ""
            return False, str(retry_exc)
        except Exception as retry_exc:
            return False, str(retry_exc)
    except TelegramBadRequest as exc:
        lowered = str(exc).lower()
        if "refund" in lowered or "already" in lowered:
            return True, ""
        return False, str(exc)
    except Exception as exc:
        return False, str(exc)


async def _refund_every_paid(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
    bot: Bot,
    user_id: int,
) -> None:
    paid = await crud.list_all_paid_purchases(session, user_id)
    if not paid:
        await reset_state_keep_promo(state)
        await show_screen(callback, texts.admin_refund_no_paid(), inline.admin_back())
        return
    snapshot = [(item.id, item.charge_id, item.lab_number, item.variant, item.price_stars) for item in paid]
    await session.commit()
    await reset_state_keep_promo(state)
    await callback.answer("Возвращаю все покупки…")
    ok_count = 0
    stars = 0
    failed: list[str] = []
    for index, (purchase_id, charge_id, lab_number, variant, price) in enumerate(snapshot):
        if index:
            await asyncio.sleep(0.05)
        success, reason = await _refund_star(bot, user_id, charge_id)
        if not success:
            failed.append(f"• №{lab_number}.{variant}: {texts.esc(reason, 80)}")
            logger.warning("Массовый возврат не прошёл purchase=%s: %s", purchase_id, reason)
            continue
        current = await crud.get_purchase(session, purchase_id)
        if current is None:
            failed.append(f"• №{lab_number}.{variant}: покупка не найдена в базе")
            continue
        already = current.status == PurchaseStatus.refunded
        updated = await crud.mark_refunded(session, purchase_id)
        if updated is None:
            failed.append(f"• №{lab_number}.{variant}: покупка не найдена в базе")
            continue
        ok_count += 1
        if not already:
            stars += price
    failed_lines = "\n".join(failed[:8])
    if len(failed) > 8:
        failed_lines += f"\n<i>и ещё {len(failed) - 8}</i>"
    await show_screen(
        callback,
        texts.admin_refund_all_done(ok_count, len(failed), stars, failed_lines),
        inline.admin_back(),
        ack=False,
    )
    logger.info(
        "Админ %s вернул все покупки user=%s ok=%s fail=%s stars=%s",
        callback.from_user.id,
        user_id,
        ok_count,
        len(failed),
        stars,
    )


@router.message(AdminStates.refund_confirm)
async def on_refund_confirm_text(message: Message, is_admin: bool) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    await message.answer(texts.confirm_buttons_only(), reply_markup=inline.admin_refund_confirm())


@router.callback_query(F.data == "admin:refund:yes")
async def cb_refund_yes(
    callback: CallbackQuery,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
    bot: Bot,
) -> None:
    if await _deny(callback, is_admin):
        return
    async with _refund_lock:
        if await state.get_state() != AdminStates.refund_confirm.state:
            await callback.answer("Подтверждение устарело", show_alert=True)
            return
        data = await state.get_data()
        user_id = data.get("refund_user_id")
        if data.get("refund_all") is True:
            if not isinstance(user_id, int):
                await callback.answer("Данные возврата потеряны", show_alert=True)
                await open_admin(callback, state, ack=False)
                return
            await _refund_every_paid(callback, session, state, bot, user_id)
            return
        charge_id = data.get("refund_charge_id")
        purchase_id = data.get("refund_purchase_id")
    if not isinstance(user_id, int) or not isinstance(charge_id, str):
        await callback.answer("Данные возврата потеряны", show_alert=True)
        await open_admin(callback, state, ack=False)
        return
    purchase = None
    if isinstance(purchase_id, int):
        purchase = await crud.get_purchase(session, purchase_id)
        if purchase is not None and purchase.status == PurchaseStatus.refunded:
            await reset_state_keep_promo(state)
            await show_screen(callback, texts.admin_refund_already(), inline.admin_back())
            return
    try:
        ok = await bot.refund_star_payment(user_id=user_id, telegram_payment_charge_id=charge_id)
    except TelegramBadRequest as exc:
        lowered = str(exc).lower()
        if "refund" in lowered or "already" in lowered:
            ok = True
        else:
            logger.exception("Админский возврат отклонён")
            await show_screen(callback, texts.admin_refund_fail(str(exc)), inline.admin_back())
            return
    except Exception as exc:
        logger.exception("Админский возврат упал")
        await show_screen(callback, texts.admin_refund_fail(str(exc)), inline.admin_back())
        return
    if not ok:
        await show_screen(callback, texts.admin_refund_fail("Telegram вернул false"), inline.admin_back())
        return
    updated = False
    if purchase is not None:
        await crud.mark_refunded(session, purchase.id)
        updated = True
    elif charge_id:
        found = await crud.get_purchase_by_charge(session, charge_id)
        if found is not None:
            await crud.mark_refunded(session, found.id)
            updated = True
    await reset_state_keep_promo(state)
    await show_screen(callback, texts.admin_refund_done(charge_id, updated), inline.admin_back())
    logger.info("Админ %s вернул charge=%s user=%s", callback.from_user.id, charge_id, user_id)


@router.callback_query(F.data == "admin:stats")
async def cb_stats(callback: CallbackQuery, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    if await _deny(callback, is_admin):
        return
    await reset_state_keep_promo(state)
    stats = await crud.shop_stats(session)
    if stats.top_labs:
        lines = "\n".join(
            f"• Лаб. <b>№{lab}</b> — {count} шт. · {stars} ⭐" for lab, count, stars in stats.top_labs
        )
    else:
        lines = "<i>Покупок ещё не было.</i>"
    await show_screen(
        callback,
        texts.admin_stats(stats.users, stats.purchases, stats.earned_stars, stats.refunded, lines),
        inline.admin_back(),
    )


@router.callback_query(F.data == "admin:promos")
async def cb_promos(callback: CallbackQuery, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    if await _deny(callback, is_admin):
        return
    await reset_state_keep_promo(state)
    await _show_promos(callback, session)


@router.callback_query(F.data == "admin:promo:add")
async def cb_promo_add(callback: CallbackQuery, is_admin: bool, state: FSMContext) -> None:
    if await _deny(callback, is_admin):
        return
    await state.set_state(AdminStates.promo_code)
    await show_screen(callback, texts.admin_promo_code_prompt(), inline.admin_cancel())


@router.message(AdminStates.promo_code, F.text)
async def on_promo_code(message: Message, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    code = (message.text or "").strip().upper()
    if _PROMO_RE.fullmatch(code) is None:
        await message.answer(texts.admin_promo_bad_code(), reply_markup=inline.admin_cancel())
        return
    if await crud.get_promo_by_code(session, code) is not None:
        await message.answer(texts.admin_promo_exists(), reply_markup=inline.admin_cancel())
        return
    await state.update_data(new_promo_code=code)
    await state.set_state(AdminStates.promo_percent)
    await message.answer(texts.admin_promo_percent_prompt(code), reply_markup=inline.admin_cancel())


@router.message(AdminStates.promo_percent, F.text)
async def on_promo_percent(message: Message, is_admin: bool, state: FSMContext) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 99):
        await message.answer(texts.admin_promo_bad_percent(), reply_markup=inline.admin_cancel())
        return
    await state.update_data(new_promo_percent=int(raw))
    await state.set_state(AdminStates.promo_uses)
    await message.answer(texts.admin_promo_uses_prompt(), reply_markup=inline.admin_cancel())


@router.message(AdminStates.promo_uses, F.text)
async def on_promo_uses(message: Message, is_admin: bool, state: FSMContext) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 1_000_000):
        await message.answer(texts.admin_promo_bad_uses(), reply_markup=inline.admin_cancel())
        return
    data = await state.get_data()
    code = data.get("new_promo_code")
    percent = data.get("new_promo_percent")
    if not isinstance(code, str) or not isinstance(percent, int):
        await reset_state_keep_promo(state)
        await message.answer("Шаги промокода сброшены. Начните заново.")
        await open_admin(message, state, reset=False)
        return
    await state.update_data(new_promo_uses=int(raw))
    await state.set_state(AdminStates.promo_lab)
    await message.answer(texts.admin_promo_lab_prompt(), reply_markup=inline.admin_cancel())


@router.message(AdminStates.promo_lab, F.text)
async def on_promo_lab(message: Message, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 1_000_000):
        await message.answer(texts.admin_promo_bad_lab(), reply_markup=inline.admin_cancel())
        return
    data = await state.get_data()
    code = data.get("new_promo_code")
    percent = data.get("new_promo_percent")
    uses = data.get("new_promo_uses")
    if not isinstance(code, str) or not isinstance(percent, int) or not isinstance(uses, int):
        await reset_state_keep_promo(state)
        await message.answer("Шаги промокода сброшены. Начните заново.")
        await open_admin(message, state, reset=False)
        return
    lab_number = int(raw)
    try:
        await crud.create_promo(
            session,
            code=code,
            discount_percent=percent,
            uses_left=uses,
            lab_number=lab_number,
        )
    except IntegrityError:
        await message.answer(texts.admin_promo_exists(), reply_markup=inline.admin_cancel())
        return
    await reset_state_keep_promo(state)
    await message.answer(texts.admin_promo_created(code, percent, uses, lab_number))
    await _show_promos(message, session)
    logger.info("Создан промокод %s −%s%% лаб %s × %s", code, percent, lab_number, uses)


@router.callback_query(F.data.startswith("admin:promodel:"))
async def cb_promo_delete(
    callback: CallbackQuery,
    is_admin: bool,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if await _deny(callback, is_admin):
        return
    parsed = parse_ints(callback.data or "", "admin", "promodel")
    if not parsed or len(parsed) != 1:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    deleted = await crud.delete_promo(session, parsed[0])
    await callback.answer("Удалено" if deleted else "Уже удалено", show_alert=False)
    await reset_state_keep_promo(state)
    await _show_promos(callback, session, ack=False)


@router.callback_query(F.data == "admin:users")
async def cb_users(callback: CallbackQuery, is_admin: bool, session: AsyncSession, state: FSMContext) -> None:
    if await _deny(callback, is_admin):
        return
    await reset_state_keep_promo(state)
    await _show_users(callback, session)


@router.callback_query(F.data.startswith("admin:user:"))
async def cb_user_card(callback: CallbackQuery, is_admin: bool, session: AsyncSession) -> None:
    if await _deny(callback, is_admin):
        return
    parsed = parse_ints(callback.data or "", "admin", "user")
    if not parsed or len(parsed) != 1:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    user = await crud.get_user(session, parsed[0])
    if user is None:
        await callback.answer("Пользователь не найден", show_alert=True)
        return
    await show_screen(callback, texts.admin_user_card(user), inline.admin_user(user))


@router.callback_query(F.data.startswith("admin:ban:"))
async def cb_ban(callback: CallbackQuery, is_admin: bool, session: AsyncSession) -> None:
    if await _deny(callback, is_admin):
        return
    parsed = parse_ints(callback.data or "", "admin", "ban")
    if not parsed or len(parsed) != 1:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    user_id = parsed[0]
    if user_id in config.ADMIN_IDS:
        await callback.answer("Нельзя заблокировать администратора", show_alert=True)
        return
    user = await crud.get_user(session, user_id)
    if user is None:
        await callback.answer("Пользователь не найден", show_alert=True)
        return
    updated = await crud.set_banned(session, user_id, not user.is_banned)
    if updated is None:
        await callback.answer("Пользователь не найден", show_alert=True)
        return
    await callback.answer("Заблокирован" if updated.is_banned else "Разблокирован", show_alert=True)
    await show_screen(callback, texts.admin_user_card(updated), inline.admin_user(updated), ack=False)
    logger.info("Бан user=%s -> %s", user_id, updated.is_banned)


async def _need_text(message: Message, is_admin: bool, hint: str) -> None:
    if await _deny(message, is_admin):
        return
    if is_navigation_text(message.text):
        raise SkipHandler()
    await message.answer(hint, reply_markup=inline.admin_cancel())


@router.message(AdminStates.change_price)
async def price_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте новую цену числом.")


@router.message(AdminStates.refund_user_id)
async def refund_user_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте Telegram ID числом.")


@router.message(AdminStates.refund_charge_id)
async def refund_charge_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте charge_id текстом или выберите покупку кнопкой.")


@router.message(AdminStates.promo_code)
async def promo_code_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте код текстом.")


@router.message(AdminStates.promo_percent)
async def promo_percent_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте процент числом.")


@router.message(AdminStates.promo_uses)
async def promo_uses_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте число активаций.")


@router.message(AdminStates.promo_lab)
async def promo_lab_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте номер лабораторной числом.")


@router.message(AdminStates.lab_day_number)
async def lab_day_number_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте номер лабораторной или 0, чтобы выключить скидку.")


@router.message(AdminStates.lab_day_percent)
async def lab_day_percent_not_text(message: Message, is_admin: bool) -> None:
    await _need_text(message, is_admin, "Отправьте процент скидки числом.")
