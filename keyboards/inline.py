"""Инлайн-навигация. На вложенных экранах есть «Назад» и «В меню»."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database.models import PromoCode, Purchase, User


def _nav(back: str | None) -> list[InlineKeyboardButton]:
    row: list[InlineKeyboardButton] = []
    if back:
        row.append(InlineKeyboardButton(text="◀️ Назад", callback_data=back))
    row.append(InlineKeyboardButton(text="🏠 В меню", callback_data="menu:main"))
    return row


def _markup(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_menu(is_admin: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="📚 Каталог работ", callback_data="menu:catalog")],
        [InlineKeyboardButton(text="👤 Мой профиль", callback_data="menu:profile")],
        [InlineKeyboardButton(text="🏆 Топ покупателей", callback_data="menu:top")],
        [InlineKeyboardButton(text="ℹ️ Помощь", callback_data="menu:help")],
    ]
    if is_admin:
        rows.append([InlineKeyboardButton(text="🛠 Админ-панель", callback_data="menu:admin")])
    return _markup(rows)


def catalog(labs: list[int], lab_day: int | None, day_percent: int = 0) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for number in labs:
        if number == lab_day and day_percent > 0:
            title = f"🔥 Лабораторная №{number} · лаба дня −{day_percent}%"
        else:
            title = f"📘 Лабораторная №{number}"
        rows.append([InlineKeyboardButton(text=title, callback_data=f"lab:{number}")])
    rows.append(_nav("menu:main"))
    return _markup(rows)


def variants(lab_number: int, numbers: list[int]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"📄 Вариант {number}", callback_data=f"var:{lab_number}:{number}")]
        for number in numbers
    ]
    rows.append(_nav("menu:catalog"))
    return _markup(rows)


def product(lab_number: int, variant: int, price: int) -> InlineKeyboardMarkup:
    return _markup(
        [
            [
                InlineKeyboardButton(
                    text=f"✅ Купить за {price} ⭐",
                    callback_data=f"buy:{lab_number}:{variant}:{price}",
                )
            ],
            _nav(f"lab:{lab_number}"),
        ]
    )


def profile(*, has_promo: bool) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="📜 История покупок", callback_data="profile:history")],
        [InlineKeyboardButton(text="🎁 Промокод", callback_data="profile:promo")],
    ]
    if has_promo:
        rows.append(
            [InlineKeyboardButton(text="🗑 Сбросить промокод", callback_data="profile:promo_clear")]
        )
    rows.append(_nav("menu:main"))
    return _markup(rows)


def history() -> InlineKeyboardMarkup:
    return _markup(
        [
            [InlineKeyboardButton(text="📚 В каталог", callback_data="menu:catalog")],
            _nav("menu:profile"),
        ]
    )


def promo_wait() -> InlineKeyboardMarkup:
    return _markup([_nav("menu:profile")])


def top(*, weekly: bool) -> InlineKeyboardMarkup:
    all_time = "✅ За всё время" if not weekly else "🏆 За всё время"
    week = "✅ За неделю" if weekly else "📅 За неделю"
    return _markup(
        [
            [
                InlineKeyboardButton(text=all_time, callback_data="menu:top"),
                InlineKeyboardButton(text=week, callback_data="menu:top:week"),
            ],
            [InlineKeyboardButton(text="📚 В каталог", callback_data="menu:catalog")],
            _nav("menu:main"),
        ]
    )


def help_menu() -> InlineKeyboardMarkup:
    return _markup(
        [
            [InlineKeyboardButton(text="📚 Каталог работ", callback_data="menu:catalog")],
            _nav("menu:main"),
        ]
    )


def empty_catalog() -> InlineKeyboardMarkup:
    return _markup([_nav("menu:main")])


def after_purchase(purchase_id: int) -> InlineKeyboardMarkup:
    return _markup(
        [
            [
                InlineKeyboardButton(
                    text="📄 Получить файл ещё раз",
                    callback_data=f"getfile:{purchase_id}",
                )
            ],
            _nav("menu:catalog"),
        ]
    )


def review_rating(purchase_id: int) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(text=f"{star}⭐", callback_data=f"rate:{purchase_id}:{star}")
        for star in range(1, 6)
    ]
    return _markup([row, _nav("menu:main")])


def review_skip(purchase_id: int) -> InlineKeyboardMarkup:
    return _markup(
        [
            [InlineKeyboardButton(text="Пропустить", callback_data=f"rateskip:{purchase_id}")],
            _nav("menu:main"),
        ]
    )


def admin_menu() -> InlineKeyboardMarkup:
    return _markup(
        [
            [InlineKeyboardButton(text="⚙️ Изменить цену", callback_data="admin:price")],
            [InlineKeyboardButton(text="🔥 Лаба дня", callback_data="admin:labday")],
            [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin:broadcast")],
            [InlineKeyboardButton(text="💸 Вернуть звёзды", callback_data="admin:refund")],
            [InlineKeyboardButton(text="📊 Статистика", callback_data="admin:stats")],
            [InlineKeyboardButton(text="🎁 Промокоды", callback_data="admin:promos")],
            [InlineKeyboardButton(text="👥 Пользователи", callback_data="admin:users")],
            _nav("menu:main"),
        ]
    )


def admin_back() -> InlineKeyboardMarkup:
    return _markup([_nav("menu:admin")])


def admin_lab_day(labs: list[int], *, can_delete: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=f"🔥 Поставить №{number}", callback_data=f"admin:labday:{number}")]
        for number in labs
    ]
    if can_delete:
        rows.append(
            [InlineKeyboardButton(text="🗑 Удалить лабу дня", callback_data="admin:labday:clear")]
        )
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="admin:cancel")])
    return _markup(rows)


def admin_cancel() -> InlineKeyboardMarkup:
    return _markup(
        [[InlineKeyboardButton(text="❌ Отмена", callback_data="admin:cancel")]]
    )


def admin_users(users: list[User]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for user in users:
        mark = "🚫" if user.is_banned else "👤"
        name = " ".join(user.full_name.split())
        if len(name) > 18:
            name = name[:17] + "…"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark} {name} · {user.id}",
                    callback_data=f"admin:user:{user.id}",
                )
            ]
        )
    rows.append(_nav("menu:admin"))
    return _markup(rows)


def admin_user(user: User) -> InlineKeyboardMarkup:
    if user.is_banned:
        action = InlineKeyboardButton(text="✅ Разбанить", callback_data=f"admin:ban:{user.id}")
    else:
        action = InlineKeyboardButton(text="🚫 Забанить", callback_data=f"admin:ban:{user.id}")
    return _markup([[action], _nav("admin:users")])


def admin_promos(promos: list[PromoCode]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="➕ Создать промокод", callback_data="admin:promo:add")]
    ]
    for promo in promos:
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        f"🗑 {promo.code} · −{promo.discount_percent}% · "
                        f"№{promo.lab_number or '—'}"
                    ),
                    callback_data=f"admin:promodel:{promo.id}",
                )
            ]
        )
    rows.append(_nav("menu:admin"))
    return _markup(rows)


def admin_refund_choices(purchases: list[Purchase]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in purchases:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"#{item.id} лаб {item.lab_number}.{item.variant} · {item.price_stars}⭐",
                    callback_data=f"admin:rfd:{item.id}",
                )
            ]
        )
    if purchases:
        rows.append(
            [InlineKeyboardButton(text="💫 Вернуть за все лабы", callback_data="admin:rfdall")]
        )
        rows.append(
            [InlineKeyboardButton(text="↩️ Последняя оплата", callback_data="admin:rfdlast")]
        )
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="admin:cancel")])
    return _markup(rows)


def admin_refund_confirm() -> InlineKeyboardMarkup:
    return _markup(
        [
            [InlineKeyboardButton(text="✅ Подтвердить возврат", callback_data="admin:refund:yes")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="admin:cancel")],
        ]
    )
