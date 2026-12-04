"""Счета Telegram Stars (XTR), выдача файла, отзывы и повторная отправка."""

from __future__ import annotations

import json
import logging

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, LabeledPrice, Message, PreCheckoutQuery
from aiogram.exceptions import TelegramBadRequest
from sqlalchemy.ext.asyncio import AsyncSession

from database import crud
from database.models import Purchase, PurchaseStatus
from handlers.catalog import open_catalog, open_product
from keyboards import inline
from services.files import get_file_path
from services.pricing import decode_payload, encode_payload, make_quote
from states.user_states import ReviewStates
from utils import texts
from utils.callbacks import parse_ints
from utils.ui import is_navigation_text, promo_code_from_state, reset_state_keep_promo

logger = logging.getLogger(__name__)

router = Router(name="payment")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


async def _refund(bot: Bot, user_id: int, charge_id: str) -> bool:
    try:
        result = await bot.refund_star_payment(
            user_id=user_id,
            telegram_payment_charge_id=charge_id,
        )
        return bool(result)
    except TelegramBadRequest as exc:
        lowered = str(exc).lower()
        if "refund" in lowered or "already" in lowered:
            logger.info("Платёж уже возвращён: %s", charge_id)
            return True
        logger.exception("refund_star_payment отклонён: %s", charge_id)
        return False
    except Exception:
        logger.exception("Не удалось вернуть звёзды charge=%s", charge_id)
        return False


async def _send_file(bot: Bot, chat_id: int, purchase: Purchase) -> bool:
    path = get_file_path(purchase.lab_number, purchase.variant)
    if path is None or not path.is_file():
        return False
    filename = f"lab_{purchase.lab_number}_variant_{purchase.variant}{path.suffix.lower()}"
    await bot.send_document(
        chat_id,
        FSInputFile(path, filename=filename),
        caption=texts.thanks(),
        reply_markup=inline.after_purchase(purchase.id),
    )
    return True


async def _deliver(bot: Bot, chat_id: int, session: AsyncSession, purchase: Purchase) -> str:
    """sent — файл ушёл; refunded — звёзды возвращены; failed — файл на месте, но Telegram не принял."""
    path = get_file_path(purchase.lab_number, purchase.variant)
    if path is None or not path.is_file():
        refunded = await _refund(bot, purchase.user_id, purchase.charge_id)
        if refunded:
            await crud.mark_refunded(session, purchase.id)
            await bot.send_message(chat_id, texts.file_refunded(), reply_markup=inline.help_menu())
            return "refunded"
        await bot.send_message(
            chat_id,
            texts.file_refund_failed(purchase.charge_id),
            reply_markup=inline.help_menu(),
        )
        return "failed"
    try:
        await _send_file(bot, chat_id, purchase)
    except Exception:
        logger.exception("Не удалось отправить файл покупки #%s", purchase.id)
        await bot.send_message(
            chat_id,
            texts.delivery_failed(purchase.charge_id),
            reply_markup=inline.after_purchase(purchase.id),
        )
        return "failed"
    return "sent"


@router.callback_query(F.data.startswith("buy:"))
async def buy(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
    bot: Bot,
) -> None:
    parsed = parse_ints(callback.data or "", "buy")
    if not parsed or len(parsed) != 3 or callback.message is None or callback.from_user is None:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    lab_number, variant, shown_price = parsed
    if get_file_path(lab_number, variant) is None:
        await callback.answer("Файл уже недоступен", show_alert=True)
        await open_catalog(callback, state, session, ack=False)
        return
    quote = await make_quote(
        session,
        lab_number=lab_number,
        promo_code=await promo_code_from_state(state),
    )
    if quote.final != shown_price:
        await callback.answer("Цена обновилась — проверьте карточку", show_alert=True)
        await open_product(callback, session, state, lab_number, variant, ack=False)
        return
    await session.commit()
    payload = encode_payload(
        lab_number=lab_number,
        variant=variant,
        price=quote.final,
        promo_id=quote.promo_id,
        user_id=callback.from_user.id,
    )
    provider_data = json.dumps(
        {"lab": lab_number, "variant": variant, "stars": quote.final},
        separators=(",", ":"),
    )
    title = _clip(f"Лаб №{lab_number} · вар. {variant}", 32)
    description = _clip(
        f"Цифровой файл лабораторной №{lab_number}, вариант {variant}. Цена {quote.final} звёзд.",
        255,
    )
    label = _clip(f"Лаб {lab_number} вар. {variant}", 32)
    await callback.answer()
    try:
        await bot.send_invoice(
            chat_id=callback.message.chat.id,
            title=title,
            description=description,
            payload=payload,
            currency="XTR",
            prices=[LabeledPrice(label=label, amount=quote.final)],
            provider_token="",
            start_parameter=f"lab{lab_number}_v{variant}",
            provider_data=provider_data,
        )
    except TelegramBadRequest as exc:
        logger.exception("send_invoice не удался")
        await callback.message.answer(texts.invoice_failed(str(exc)))
        return
    logger.info(
        "Счёт XTR: user=%s lab=%s var=%s price=%s",
        callback.from_user.id,
        lab_number,
        variant,
        quote.final,
    )


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery, session: AsyncSession) -> None:
    try:
        payload = decode_payload(query.invoice_payload)
        if payload is None:
            await query.answer(ok=False, error_message="Счёт устарел. Откройте товар заново.")
            return
        if payload.user_id != query.from_user.id:
            await query.answer(ok=False, error_message="Этот счёт выставлен другому пользователю.")
            return
        if query.currency != "XTR" or query.total_amount != payload.price:
            await query.answer(ok=False, error_message="Сумма счёта не совпадает с заказом.")
            return
        if get_file_path(payload.lab_number, payload.variant) is None:
            await query.answer(ok=False, error_message="Файл больше не доступен.")
            return
        quote = await make_quote(
            session,
            lab_number=payload.lab_number,
            promo_id=payload.promo_id,
        )
        if quote.final != payload.price:
            await query.answer(ok=False, error_message="Цена изменилась. Откройте карточку заново.")
            return
        await query.answer(ok=True)
    except Exception:
        logger.exception("Ошибка pre_checkout")
        try:
            await query.answer(ok=False, error_message="Не удалось проверить заказ. Попробуйте ещё раз.")
        except Exception:
            logger.exception("Не удалось ответить на pre_checkout")


@router.message(F.successful_payment)
async def successful_payment(message: Message, session: AsyncSession, bot: Bot) -> None:
    payment = message.successful_payment
    if payment is None or message.from_user is None:
        return
    charge_id = payment.telegram_payment_charge_id or ""
    if payment.currency != "XTR":
        logger.error("Оплата не в XTR: %s user=%s", payment.currency, message.from_user.id)
        return
    payload = decode_payload(payment.invoice_payload)
    if not charge_id or payload is None:
        logger.error("Успешная оплата без charge_id или payload: user=%s", message.from_user.id)
        if charge_id:
            await _refund(bot, message.from_user.id, charge_id)
            await message.answer(texts.file_refunded(), reply_markup=inline.help_menu())
        return
    if payload.user_id != message.from_user.id:
        logger.error("Оплата чужого счёта: payer=%s owner=%s", message.from_user.id, payload.user_id)
        await _refund(bot, message.from_user.id, charge_id)
        await message.answer(texts.file_refunded(), reply_markup=inline.help_menu())
        return

    buyer = await crud.get_user(session, message.from_user.id)
    if buyer is not None and buyer.is_banned:
        refunded = await _refund(bot, message.from_user.id, charge_id)
        if refunded:
            existing = await crud.get_purchase_by_charge(session, charge_id)
            if existing is not None:
                await crud.mark_refunded(session, existing.id)
        await message.answer(texts.banned() if refunded else texts.file_refund_failed(charge_id))
        return

    price = int(payment.total_amount)
    purchase, created, is_first = await crud.create_paid_purchase(
        session,
        user_id=message.from_user.id,
        username=message.from_user.username,
        full_name=message.from_user.full_name,
        lab_number=payload.lab_number,
        variant=payload.variant,
        price_stars=price,
        charge_id=charge_id,
        promo_id=payload.promo_id,
    )
    if purchase.status == PurchaseStatus.refunded:
        await message.answer(texts.order_refunded_already(), reply_markup=inline.help_menu())
        return
    if not created:
        await message.answer(texts.already_accounted())
    try:
        result = await _deliver(bot, message.chat.id, session, purchase)
    except Exception:
        logger.exception("Сбой выдачи покупки #%s", purchase.id)
        await message.answer(texts.delivery_failed(charge_id), reply_markup=inline.after_purchase(purchase.id))
        return
    if result != "sent" or not created:
        return
    if is_first:
        await message.answer(texts.first_purchase())
    await message.answer(texts.review_prompt(), reply_markup=inline.review_rating(purchase.id))


@router.callback_query(F.data.startswith("getfile:"))
async def resend(callback: CallbackQuery, session: AsyncSession, bot: Bot) -> None:
    parsed = parse_ints(callback.data or "", "getfile")
    if not parsed or len(parsed) != 1 or callback.message is None:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    purchase = await crud.get_purchase(session, parsed[0])
    if purchase is None or purchase.user_id != callback.from_user.id:
        await callback.answer(texts.review_not_found(), show_alert=True)
        return
    if purchase.status != PurchaseStatus.paid:
        await callback.answer(texts.order_refunded_already(), show_alert=True)
        return
    await callback.answer()
    path = get_file_path(purchase.lab_number, purchase.variant)
    if path is None:
        refunded = await _refund(bot, purchase.user_id, purchase.charge_id)
        if refunded:
            await crud.mark_refunded(session, purchase.id)
            await callback.message.answer(texts.file_refunded(), reply_markup=inline.help_menu())
        else:
            await callback.message.answer(texts.file_refund_failed(purchase.charge_id))
        return
    try:
        await _send_file(bot, callback.message.chat.id, purchase)
    except Exception:
        logger.exception("Повторная отправка #%s не удалась", purchase.id)
        await callback.message.answer(texts.delivery_failed(purchase.charge_id))
        return
    await callback.message.answer(texts.resend_ok())


@router.callback_query(F.data.startswith("rate:"))
async def rate(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    parsed = parse_ints(callback.data or "", "rate")
    if not parsed or len(parsed) != 2 or callback.message is None:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    purchase_id, rating = parsed
    if rating < 1 or rating > 5:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    purchase = await crud.get_purchase(session, purchase_id)
    if purchase is None or purchase.user_id != callback.from_user.id:
        await callback.answer(texts.review_not_found(), show_alert=True)
        return
    if purchase.status != PurchaseStatus.paid:
        await callback.answer(texts.order_refunded_already(), show_alert=True)
        return
    await crud.save_rating(
        session,
        user_id=callback.from_user.id,
        purchase_id=purchase_id,
        rating=rating,
    )
    await state.set_state(ReviewStates.wait_text)
    await state.update_data(review_purchase_id=purchase_id)
    await callback.answer("Оценка сохранена")
    await callback.message.answer(texts.review_text_prompt(), reply_markup=inline.review_skip(purchase_id))


@router.callback_query(F.data.startswith("rateskip:"))
async def rate_skip(callback: CallbackQuery, state: FSMContext) -> None:
    parsed = parse_ints(callback.data or "", "rateskip")
    if not parsed or len(parsed) != 1:
        await callback.answer(texts.outdated(), show_alert=True)
        return
    await reset_state_keep_promo(state)
    await callback.answer("Можно без текста")
    if isinstance(callback.message, Message):
        await callback.message.answer(texts.review_saved(), reply_markup=inline.help_menu())


@router.message(ReviewStates.wait_text, F.text)
async def review_text(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if is_navigation_text(message.text):
        raise SkipHandler()
    data = await state.get_data()
    purchase_id = data.get("review_purchase_id")
    if not isinstance(purchase_id, int) or message.from_user is None:
        await reset_state_keep_promo(state)
        await message.answer(texts.review_need_rating())
        return
    saved = await crud.set_review_text(
        session,
        user_id=message.from_user.id,
        purchase_id=purchase_id,
        text=(message.text or "").strip(),
    )
    await reset_state_keep_promo(state)
    if saved is None:
        await message.answer(texts.review_need_rating())
        return
    await message.answer(texts.review_saved(), reply_markup=inline.help_menu())


@router.message(ReviewStates.wait_text)
async def review_not_text(message: Message) -> None:
    if message.successful_payment is not None or is_navigation_text(message.text):
        raise SkipHandler()
    await message.answer("Напишите отзыв текстом или нажмите «Пропустить».")
