"""Операции с базой. Запись баланса сериализуется lock + refresh, чтобы не терять звёзды."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import PromoCode, Purchase, PurchaseStatus, Review, Setting, User, utcnow

logger = logging.getLogger(__name__)

# Один процесс бота: lock закрывает гонку «прочитал баланс → записал старое значение».
_balance_lock = asyncio.Lock()


def _clip_name(full_name: str | None) -> str:
    cleaned = " ".join((full_name or "").split())
    return (cleaned or "Пользователь")[:255]


def _clip_username(username: str | None) -> str | None:
    if not username:
        return None
    cleaned = username.strip().lstrip("@")
    return cleaned[:64] or None


async def touch_user(
    session: AsyncSession,
    user_id: int,
    username: str | None,
    full_name: str | None,
) -> tuple[User, bool]:
    """Обновляет профиль. Второй элемент — True, если строка создана этим вызовом."""
    username = _clip_username(username)
    full_name = _clip_name(full_name)
    user = await session.get(User, user_id)
    if user is None:
        user = User(
            id=user_id,
            username=username,
            full_name=full_name,
            stars_spent=0,
            purchases_count=0,
            registered_at=utcnow(),
            is_banned=False,
        )
        session.add(user)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            existing = await session.get(User, user_id)
            if existing is None:
                raise
            return existing, False
        return user, True
    changed = False
    if user.username != username:
        user.username = username
        changed = True
    if full_name and user.full_name != full_name:
        user.full_name = full_name
        changed = True
    if changed:
        await session.commit()
    else:
        # Закрываем read-транзакцию, не сбрасывая объект (expire_on_commit=False).
        await session.commit()
    return user, False


async def get_user(session: AsyncSession, user_id: int) -> User | None:
    return await session.get(User, user_id)


async def get_default_price(session: AsyncSession) -> int:
    row = await session.get(Setting, "default_price")
    if row is None:
        from config import DEFAULT_PRICE

        return DEFAULT_PRICE
    try:
        value = int(row.value)
    except (TypeError, ValueError):
        logger.error("Некорректная default_price в базе: %r", row.value)
        from config import DEFAULT_PRICE

        return DEFAULT_PRICE
    return value if value >= 1 else 1


async def get_setting(session: AsyncSession, key: str) -> str | None:
    row = await session.get(Setting, key)
    if row is None:
        return None
    return row.value


async def set_setting(session: AsyncSession, key: str, value: str) -> None:
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value
    await session.commit()


async def delete_setting(session: AsyncSession, key: str) -> None:
    row = await session.get(Setting, key)
    if row is None:
        return
    await session.delete(row)
    await session.commit()


async def set_default_price(session: AsyncSession, price: int) -> None:
    if price < 1:
        raise ValueError("Цена должна быть >= 1")
    row = await session.get(Setting, "default_price")
    if row is None:
        session.add(Setting(key="default_price", value=str(price)))
    else:
        row.value = str(price)
    await session.commit()


async def list_active_user_ids(session: AsyncSession) -> list[int]:
    stmt = select(User.id).where(User.is_banned.is_(False))
    return list(await session.scalars(stmt))


async def count_users(session: AsyncSession) -> int:
    value = await session.scalar(select(func.count()).select_from(User))
    return int(value or 0)


async def list_recent_users(session: AsyncSession, limit: int = 20) -> list[User]:
    stmt = select(User).order_by(User.registered_at.desc()).limit(limit)
    return list(await session.scalars(stmt))


async def set_banned(session: AsyncSession, user_id: int, banned: bool) -> User | None:
    user = await session.get(User, user_id)
    if user is None:
        return None
    user.is_banned = banned
    await session.commit()
    return user


@dataclass(frozen=True)
class RankedBuyer:
    user: User
    stars: int


def week_start() -> datetime:
    """Начало окна «за неделю»: семь суток назад по UTC."""
    return datetime.now(timezone.utc) - timedelta(days=7)


async def top_buyers(session: AsyncSession, limit: int = 10) -> list[RankedBuyer]:
    stmt = (
        select(User)
        .where(User.is_banned.is_(False), User.stars_spent > 0)
        .order_by(User.stars_spent.desc(), User.purchases_count.desc(), User.id.asc())
        .limit(limit)
    )
    users = list(await session.scalars(stmt))
    return [RankedBuyer(user=user, stars=user.stars_spent) for user in users]


async def top_buyers_since(
    session: AsyncSession,
    since: datetime,
    limit: int = 10,
) -> list[RankedBuyer]:
    totals = (
        select(
            Purchase.user_id.label("user_id"),
            func.sum(Purchase.price_stars).label("stars"),
            func.count(Purchase.id).label("buys"),
        )
        .where(
            Purchase.status == PurchaseStatus.paid,
            Purchase.created_at >= since,
        )
        .group_by(Purchase.user_id)
        .subquery()
    )
    stmt = (
        select(User, totals.c.stars)
        .join(totals, totals.c.user_id == User.id)
        .where(User.is_banned.is_(False), totals.c.stars > 0)
        .order_by(totals.c.stars.desc(), totals.c.buys.desc(), User.id.asc())
        .limit(limit)
    )
    rows = await session.execute(stmt)
    return [RankedBuyer(user=user, stars=int(stars)) for user, stars in rows.all()]


async def user_rank(session: AsyncSession, user_id: int) -> int | None:
    user = await session.get(User, user_id)
    if user is None or user.is_banned or user.stars_spent <= 0:
        return None
    higher = await session.scalar(
        select(func.count())
        .select_from(User)
        .where(User.is_banned.is_(False), User.stars_spent > user.stars_spent)
    )
    return int(higher or 0) + 1


async def user_rank_since(session: AsyncSession, user_id: int, since: datetime) -> int | None:
    user = await session.get(User, user_id)
    if user is None or user.is_banned:
        return None
    stars = await session.scalar(
        select(func.coalesce(func.sum(Purchase.price_stars), 0)).where(
            Purchase.user_id == user_id,
            Purchase.status == PurchaseStatus.paid,
            Purchase.created_at >= since,
        )
    )
    spent = int(stars or 0)
    if spent <= 0:
        return None
    totals = (
        select(
            Purchase.user_id.label("user_id"),
            func.sum(Purchase.price_stars).label("stars"),
        )
        .where(
            Purchase.status == PurchaseStatus.paid,
            Purchase.created_at >= since,
        )
        .group_by(Purchase.user_id)
        .subquery()
    )
    higher = await session.scalar(
        select(func.count())
        .select_from(totals)
        .join(User, User.id == totals.c.user_id)
        .where(User.is_banned.is_(False), totals.c.stars > spent)
    )
    return int(higher or 0) + 1


async def list_purchases(session: AsyncSession, user_id: int, limit: int = 10) -> list[Purchase]:
    stmt = (
        select(Purchase)
        .where(Purchase.user_id == user_id)
        .order_by(Purchase.created_at.desc(), Purchase.id.desc())
        .limit(limit)
    )
    return list(await session.scalars(stmt))


async def list_paid_purchases(session: AsyncSession, user_id: int, limit: int = 10) -> list[Purchase]:
    stmt = (
        select(Purchase)
        .where(Purchase.user_id == user_id, Purchase.status == PurchaseStatus.paid)
        .order_by(Purchase.created_at.desc(), Purchase.id.desc())
        .limit(limit)
    )
    return list(await session.scalars(stmt))


async def list_all_paid_purchases(session: AsyncSession, user_id: int) -> list[Purchase]:
    """Все оплаченные покупки пользователя, от старых к новым."""
    stmt = (
        select(Purchase)
        .where(Purchase.user_id == user_id, Purchase.status == PurchaseStatus.paid)
        .order_by(Purchase.created_at.asc(), Purchase.id.asc())
    )
    return list(await session.scalars(stmt))


async def get_purchase(session: AsyncSession, purchase_id: int) -> Purchase | None:
    return await session.get(Purchase, purchase_id)


async def get_purchase_by_charge(session: AsyncSession, charge_id: str) -> Purchase | None:
    stmt = select(Purchase).where(Purchase.charge_id == charge_id)
    return await session.scalar(stmt)


async def has_paid(session: AsyncSession, user_id: int, lab_number: int, variant: int) -> bool:
    stmt = (
        select(func.count())
        .select_from(Purchase)
        .where(
            Purchase.user_id == user_id,
            Purchase.lab_number == lab_number,
            Purchase.variant == variant,
            Purchase.status == PurchaseStatus.paid,
        )
    )
    return int(await session.scalar(stmt) or 0) > 0


async def create_paid_purchase(
    session: AsyncSession,
    *,
    user_id: int,
    username: str | None,
    full_name: str | None,
    lab_number: int,
    variant: int,
    price_stars: int,
    charge_id: str,
    promo_id: int | None,
) -> tuple[Purchase, bool, bool]:
    """Создаёт покупку. Возвращает (покупка, создана сейчас, это первая покупка)."""
    if price_stars < 1:
        raise ValueError("Сумма оплаты должна быть целым числом звёзд >= 1")
    async with _balance_lock:
        existing = await get_purchase_by_charge(session, charge_id)
        if existing is not None:
            return existing, False, False
        user = await session.get(User, user_id)
        if user is None:
            user = User(
                id=user_id,
                username=_clip_username(username),
                full_name=_clip_name(full_name),
                stars_spent=0,
                purchases_count=0,
                registered_at=utcnow(),
                is_banned=False,
            )
            session.add(user)
            await session.flush()
        else:
            await session.refresh(user)
            user.username = _clip_username(username)
            if full_name:
                user.full_name = _clip_name(full_name)
        is_first = user.purchases_count == 0
        user.stars_spent += price_stars
        user.purchases_count += 1
        purchase = Purchase(
            user_id=user_id,
            lab_number=lab_number,
            variant=variant,
            price_stars=price_stars,
            charge_id=charge_id,
            status=PurchaseStatus.paid,
            created_at=utcnow(),
        )
        session.add(purchase)
        if promo_id is not None:
            await session.execute(
                update(PromoCode)
                .where(PromoCode.id == promo_id, PromoCode.uses_left > 0)
                .values(uses_left=PromoCode.uses_left - 1)
            )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raced = await get_purchase_by_charge(session, charge_id)
            if raced is None:
                raise
            logger.info("Покупка с charge_id=%s уже была записана", charge_id)
            return raced, False, False
        logger.info(
            "Покупка #%s: user=%s lab=%s var=%s price=%s charge=%s",
            purchase.id,
            user_id,
            lab_number,
            variant,
            price_stars,
            charge_id,
        )
        return purchase, True, is_first


async def mark_refunded(session: AsyncSession, purchase_id: int) -> Purchase | None:
    async with _balance_lock:
        purchase = await session.get(Purchase, purchase_id)
        if purchase is None:
            return None
        await session.refresh(purchase)
        if purchase.status == PurchaseStatus.refunded:
            return purchase
        purchase.status = PurchaseStatus.refunded
        purchase.refunded_at = utcnow()
        user = await session.get(User, purchase.user_id)
        if user is not None:
            await session.refresh(user)
            user.stars_spent = max(0, user.stars_spent - purchase.price_stars)
            user.purchases_count = max(0, user.purchases_count - 1)
        await session.commit()
        logger.info(
            "Возврат покупки #%s user=%s stars=%s",
            purchase.id,
            purchase.user_id,
            purchase.price_stars,
        )
        return purchase


async def get_promo(session: AsyncSession, promo_id: int) -> PromoCode | None:
    return await session.get(PromoCode, promo_id)


async def get_promo_by_code(session: AsyncSession, code: str) -> PromoCode | None:
    normalized = code.strip().upper()
    if not normalized:
        return None
    stmt = select(PromoCode).where(PromoCode.code == normalized)
    return await session.scalar(stmt)


async def list_promos(session: AsyncSession, limit: int = 30) -> list[PromoCode]:
    stmt = select(PromoCode).order_by(PromoCode.created_at.desc()).limit(limit)
    return list(await session.scalars(stmt))


async def create_promo(
    session: AsyncSession,
    *,
    code: str,
    discount_percent: int,
    uses_left: int,
    lab_number: int,
) -> PromoCode:
    if lab_number < 1:
        raise ValueError("Промокод привязывается к лабораторной с номером >= 1")
    promo = PromoCode(
        code=code.strip().upper(),
        discount_percent=discount_percent,
        uses_left=uses_left,
        lab_number=lab_number,
        created_at=utcnow(),
    )
    session.add(promo)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise
    return promo


async def delete_promo(session: AsyncSession, promo_id: int) -> bool:
    promo = await session.get(PromoCode, promo_id)
    if promo is None:
        return False
    await session.delete(promo)
    await session.commit()
    return True


async def save_rating(
    session: AsyncSession,
    *,
    user_id: int,
    purchase_id: int,
    rating: int,
) -> Review:
    if rating < 1 or rating > 5:
        raise ValueError("Оценка должна быть от 1 до 5")
    existing = await session.scalar(select(Review).where(Review.purchase_id == purchase_id))
    if existing is not None:
        if existing.user_id != user_id:
            raise PermissionError("Чужой отзыв")
        existing.rating = rating
        await session.commit()
        return existing
    review = Review(
        user_id=user_id,
        purchase_id=purchase_id,
        rating=rating,
        text="",
        created_at=utcnow(),
    )
    session.add(review)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(select(Review).where(Review.purchase_id == purchase_id))
        if existing is None or existing.user_id != user_id:
            raise
        existing.rating = rating
        await session.commit()
        return existing
    return review


async def set_review_text(
    session: AsyncSession,
    *,
    user_id: int,
    purchase_id: int,
    text: str,
) -> Review | None:
    review = await session.scalar(select(Review).where(Review.purchase_id == purchase_id))
    if review is None or review.user_id != user_id:
        return None
    review.text = text[:1000]
    await session.commit()
    return review


async def rating_summary(session: AsyncSession, lab_number: int, variant: int) -> tuple[int, int]:
    """Сумма оценок и количество отзывов по лабе и варианту (только оплаченные)."""
    stmt = (
        select(func.coalesce(func.sum(Review.rating), 0), func.count(Review.id))
        .join(Purchase, Purchase.id == Review.purchase_id)
        .where(
            Purchase.lab_number == lab_number,
            Purchase.variant == variant,
            Purchase.status == PurchaseStatus.paid,
        )
    )
    total, count = (await session.execute(stmt)).one()
    return int(total or 0), int(count or 0)


async def recent_comments(
    session: AsyncSession,
    lab_number: int,
    variant: int,
    limit: int = 3,
) -> list[tuple[int, str]]:
    stmt = (
        select(Review.rating, Review.text)
        .join(Purchase, Purchase.id == Review.purchase_id)
        .where(
            Purchase.lab_number == lab_number,
            Purchase.variant == variant,
            Purchase.status == PurchaseStatus.paid,
            Review.text != "",
        )
        .order_by(Review.created_at.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [(int(rating), str(text)) for rating, text in rows]


@dataclass(frozen=True)
class ShopStats:
    users: int
    purchases: int
    earned_stars: int
    refunded: int
    top_labs: list[tuple[int, int, int]]


async def shop_stats(session: AsyncSession) -> ShopStats:
    users = await count_users(session)
    purchases = int(
        await session.scalar(
            select(func.count()).select_from(Purchase).where(Purchase.status == PurchaseStatus.paid)
        )
        or 0
    )
    earned = int(
        await session.scalar(
            select(func.coalesce(func.sum(Purchase.price_stars), 0)).where(
                Purchase.status == PurchaseStatus.paid
            )
        )
        or 0
    )
    refunded = int(
        await session.scalar(
            select(func.count())
            .select_from(Purchase)
            .where(Purchase.status == PurchaseStatus.refunded)
        )
        or 0
    )
    lab_rows = (
        await session.execute(
            select(
                Purchase.lab_number,
                func.count(Purchase.id),
                func.coalesce(func.sum(Purchase.price_stars), 0),
            )
            .where(Purchase.status == PurchaseStatus.paid)
            .group_by(Purchase.lab_number)
            .order_by(func.count(Purchase.id).desc(), Purchase.lab_number.asc())
            .limit(5)
        )
    ).all()
    top_labs = [(int(lab), int(count), int(stars)) for lab, count, stars in lab_rows]
    return ShopStats(
        users=users,
        purchases=purchases,
        earned_stars=earned,
        refunded=refunded,
        top_labs=top_labs,
    )
