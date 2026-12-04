"""Модели SQLAlchemy 2.x."""

from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class PurchaseStatus(str, enum.Enum):
    paid = "paid"
    refunded = "refunded"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("stars_spent >= 0", name="ck_users_stars_spent"),
        CheckConstraint("purchases_count >= 0", name="ck_users_purchases_count"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    stars_spent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    purchases_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    is_banned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Purchase(Base):
    __tablename__ = "purchases"
    __table_args__ = (
        UniqueConstraint("charge_id", name="uq_purchases_charge_id"),
        Index("ix_purchases_user_created", "user_id", "created_at"),
        Index("ix_purchases_lab_variant", "lab_number", "variant"),
        CheckConstraint("price_stars >= 1", name="ck_purchases_price"),
        CheckConstraint("lab_number >= 1", name="ck_purchases_lab"),
        CheckConstraint("variant >= 1", name="ck_purchases_variant"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    lab_number: Mapped[int] = mapped_column(Integer, nullable=False)
    variant: Mapped[int] = mapped_column(Integer, nullable=False)
    price_stars: Mapped[int] = mapped_column(Integer, nullable=False)
    charge_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[PurchaseStatus] = mapped_column(
        Enum(
            PurchaseStatus,
            native_enum=False,
            length=16,
            values_callable=lambda obj: [item.value for item in obj],
        ),
        nullable=False,
        default=PurchaseStatus.paid,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class PromoCode(Base):
    __tablename__ = "promo_codes"
    __table_args__ = (
        UniqueConstraint("code", name="uq_promo_code"),
        CheckConstraint(
            "discount_percent >= 1 AND discount_percent <= 99",
            name="ck_promo_discount",
        ),
        CheckConstraint("uses_left >= 0", name="ck_promo_uses"),
        CheckConstraint("lab_number IS NULL OR lab_number >= 1", name="ck_promo_lab"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    discount_percent: Mapped[int] = mapped_column(Integer, nullable=False)
    uses_left: Mapped[int] = mapped_column(Integer, nullable=False)
    lab_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("purchase_id", name="uq_reviews_purchase"),
        CheckConstraint("rating >= 1 AND rating <= 5", name="ck_reviews_rating"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    purchase_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("purchases.id"), nullable=False
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
