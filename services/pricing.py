"""Цена в целых звёздах: лаба дня и промокод. Без float."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

import config
from database import crud
from database.models import PromoCode
from services.files import get_available_labs


@dataclass(frozen=True)
class PriceQuote:
    base: int
    final: int
    lab_percent: int
    promo_percent: int
    promo_code: str | None
    promo_id: int | None
    promo_uses_left: int | None
    promo_block: str | None
    promo_bound_lab: int | None
    promo_bound_code: str | None
    is_lab_of_day: bool


@dataclass(frozen=True)
class InvoicePayload:
    lab_number: int
    variant: int
    price: int
    promo_id: int | None
    user_id: int


def apply_discount(price: int, percent: int) -> int:
    """Скидка процентами, округление вниз, минимум MIN_STARS."""
    if percent <= 0:
        return price
    bounded = min(percent, 99)
    discounted = (price * (100 - bounded)) // 100
    return max(config.MIN_STARS, discounted)


async def lab_of_day_offer(session: AsyncSession) -> tuple[int | None, int]:
    """Номер и процент, которые задал администратор. Пустая пара — скидки нет."""
    raw_lab = await crud.get_setting(session, "lab_of_day")
    raw_percent = await crud.get_setting(session, "lab_of_day_percent")
    if not raw_lab or not raw_percent:
        return None, 0
    try:
        lab_number = int(raw_lab)
        percent = int(raw_percent)
    except ValueError:
        return None, 0
    if lab_number < 1 or not (1 <= percent <= 99):
        return None, 0
    if lab_number not in get_available_labs():
        await crud.delete_setting(session, "lab_of_day")
        await crud.delete_setting(session, "lab_of_day_percent")
        return None, 0
    return lab_number, percent


def _match_promo(
    promo: PromoCode | None,
    lab_number: int,
) -> tuple[PromoCode | None, str | None]:
    """Промокод скидывает цену только своей лабораторной и только пока есть активации."""
    if promo is None:
        return None, "missing"
    if promo.uses_left <= 0 or promo.discount_percent <= 0:
        return None, "ended"
    if promo.lab_number is None or promo.lab_number != lab_number:
        return None, "wrong_lab"
    return promo, None


async def make_quote(
    session: AsyncSession,
    *,
    lab_number: int,
    promo_code: str | None = None,
    promo_id: int | None = None,
) -> PriceQuote:
    base = await crud.get_default_price(session)
    day_lab, day_percent = await lab_of_day_offer(session)
    is_day = day_lab == lab_number
    price = apply_discount(base, day_percent if is_day else 0)

    found: PromoCode | None = None
    if promo_id is not None:
        found = await crud.get_promo(session, promo_id)
    elif promo_code:
        found = await crud.get_promo_by_code(session, promo_code)
    looked_up = promo_id is not None or bool(promo_code)
    promo, block = _match_promo(found, lab_number) if looked_up else (None, None)
    if promo is not None:
        price = apply_discount(price, promo.discount_percent)

    return PriceQuote(
        base=base,
        final=price,
        lab_percent=day_percent if is_day else 0,
        promo_percent=promo.discount_percent if promo is not None else 0,
        promo_code=promo.code if promo is not None else None,
        promo_id=promo.id if promo is not None else None,
        promo_uses_left=promo.uses_left if promo is not None else None,
        promo_block=block,
        promo_bound_lab=found.lab_number if found is not None else None,
        promo_bound_code=found.code if found is not None else None,
        is_lab_of_day=is_day,
    )


def encode_payload(
    *,
    lab_number: int,
    variant: int,
    price: int,
    promo_id: int | None,
    user_id: int,
) -> str:
    raw = f"v1|{lab_number}|{variant}|{price}|{promo_id or 0}|{user_id}"
    if len(raw.encode("utf-8")) > 128:
        raise ValueError("Invoice payload длиннее 128 байт")
    return raw


def decode_payload(payload: str) -> InvoicePayload | None:
    parts = payload.split("|")
    if len(parts) != 6 or parts[0] != "v1":
        return None
    try:
        lab_number, variant, price, promo_raw, user_id = (int(item) for item in parts[1:])
    except ValueError:
        return None
    if min(lab_number, variant, price, user_id) <= 0 or promo_raw < 0:
        return None
    return InvoicePayload(
        lab_number=lab_number,
        variant=variant,
        price=price,
        promo_id=promo_raw or None,
        user_id=user_id,
    )
