"""Все пользовательские тексты. HTML, пользовательские данные экранируются."""

from __future__ import annotations

import html
from datetime import datetime, timezone

from database.crud import RankedBuyer
from database.models import PromoCode, Purchase, PurchaseStatus, User
from services.pricing import PriceQuote

DIVIDER = "━━━━━━━━━━━━"
WELCOME_PHOTO_URL = "https://telegram.org/img/t_logo.png"
BTN_MAIN_MENU = "🏠 Главное меню"
BTN_HELP = "ℹ️ Помощь"


def esc(value: object, limit: int = 256) -> str:
    text = " ".join(str(value if value is not None else "").split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return html.escape(text, quote=False)


def fmt_dt(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")


def format_avg(total: int, count: int) -> str:
    if count <= 0:
        return "пока нет"
    scaled = (total * 10 + count // 2) // count
    return f"{scaled // 10}.{scaled % 10}"


def welcome(full_name: str) -> str:
    return (
        f"👋 <b>Привет, {esc(full_name, 80)}!</b>\n"
        f"{DIVIDER}\n"
        "📚 Магазин лабораторных работ\n"
        "<i>Оплата звёздами Telegram · файл сразу после покупки</i>\n"
        f"{DIVIDER}\n"
        "Выберите раздел в меню ниже."
    )


def main_menu(lab_day: int | None, day_percent: int = 0) -> str:
    day_line = ""
    if lab_day is not None and day_percent > 0:
        day_line = (
            f"\n🔥 <b>Лаба дня:</b> №{lab_day} — скидка {day_percent}%\n"
        )
    return (
        f"🏠 <b>Главное меню</b>\n"
        f"{DIVIDER}\n"
        "📚 Каталог · 👤 Профиль · 🏆 Топ"
        f"{day_line}\n"
        f"{DIVIDER}\n"
        "<i>Оплата звёздами Telegram ⭐</i>"
    )


def profile(
    user: User,
    *,
    promo_code: str | None,
    promo_percent: int | None,
    promo_lab: int | None = None,
) -> str:
    username = f"@{esc(user.username)}" if user.username else "не указан"
    if promo_code and promo_percent and promo_lab:
        promo_line = (
            f"🎁 Промокод: <code>{esc(promo_code, 32)}</code> "
            f"(−{promo_percent}%, только лаб. №{promo_lab})\n"
        )
    else:
        promo_line = "🎁 Промокод: <i>не применён</i>\n"
    return (
        f"👤 <b>Мой профиль</b>\n"
        f"{DIVIDER}\n"
        f"Имя: <b>{esc(user.full_name, 80)}</b>\n"
        f"Username: {username}\n"
        f"ID: <code>{user.id}</code>\n"
        f"{DIVIDER}\n"
        f"🛒 Покупок: <b>{user.purchases_count}</b>\n"
        f"⭐ Потрачено: <b>{user.stars_spent}</b>\n"
        f"📅 Регистрация: {fmt_dt(user.registered_at)}\n"
        f"{DIVIDER}\n"
        f"{promo_line}"
        "<i>Промокод действует только на одну лабораторную.</i>"
    )


def history(purchases: list[Purchase]) -> str:
    if not purchases:
        body = "Покупок пока нет.\n<i>Откройте каталог и выберите вариант.</i>"
    else:
        lines = ["<b>Последние покупки</b>", DIVIDER]
        for item in purchases:
            status = "✅ оплачен" if item.status == PurchaseStatus.paid else "↩️ возврат"
            lines.append(
                f"• Лаб. <b>№{item.lab_number}</b>, вариант <b>{item.variant}</b>\n"
                f"  {item.price_stars} ⭐ · {fmt_dt(item.created_at)} · {status}"
            )
        body = "\n".join(lines)
    return f"📜 <b>История покупок</b>\n{DIVIDER}\n{body}"


def promo_prompt(active: str | None) -> str:
    current = (
        f"Сейчас активен <code>{esc(active, 32)}</code>. Новый код его заменит.\n"
        if active
        else ""
    )
    return (
        f"🎁 <b>Промокод</b>\n"
        f"{DIVIDER}\n"
        f"{current}"
        "Отправьте код одним сообщением.\n"
        "<i>Скидка сработает только на ту лабораторную, для которой создан код.</i>"
    )


def promo_applied(code: str, percent: int, uses_left: int, lab_number: int) -> str:
    return (
        f"✅ Промокод <code>{esc(code, 32)}</code> сохранён: <b>−{percent}%</b>.\n"
        f"Только лабораторная <b>№{lab_number}</b>.\n"
        f"Осталось активаций: <b>{uses_left}</b>."
    )


def promo_invalid() -> str:
    return "❌ Такой промокод не найден. Проверьте код и попробуйте ещё раз."


def promo_ended() -> str:
    return "❌ Промокод закончился."


def promo_cleared() -> str:
    return "🗑 Промокод сброшен."


def catalog(lab_day: int | None, day_percent: int = 0) -> str:
    day = (
        f"🔥 <b>Лаба дня: №{lab_day}</b> — скидка <b>{day_percent}%</b>\n"
        f"{DIVIDER}\n"
        if lab_day is not None and day_percent > 0
        else ""
    )
    return (
        f"📚 <b>Каталог работ</b>\n"
        f"{DIVIDER}\n"
        f"{day}"
        "Выберите номер лабораторной.\n"
        "<i>В списке только те номера, для которых уже загружен файл.</i>"
    )


def catalog_empty() -> str:
    return (
        "🚧 <b>Работа скоро появится!</b>\n"
        f"{DIVIDER}\n"
        "Файлы лабораторных ещё не загружены.\n"
        "<i>Загляните чуть позже — как только преподаватель положит варианты, они появятся здесь.</i>"
    )


def variants(lab_number: int, *, day_percent: int = 0) -> str:
    badge = f"\n🔥 На эту лабу скидка {day_percent}%." if day_percent > 0 else ""
    return (
        f"📘 <b>Лабораторная №{lab_number}</b>\n"
        f"{DIVIDER}\n"
        f"Выберите вариант.{badge}"
    )


def variants_empty() -> str:
    return (
        "🚧 <b>Работа скоро появится!</b>\n"
        f"{DIVIDER}\n"
        "У этой лабораторной пока нет файлов вариантов."
    )


def product_card(
    *,
    lab_number: int,
    variant: int,
    extension: str,
    quote: PriceQuote,
    rating_total: int,
    rating_count: int,
    comments: list[tuple[int, str]],
    already_owned: bool,
) -> str:
    if quote.final < quote.base:
        price_line = f"💵 Цена: <s>{quote.base}</s> <b>{quote.final} ⭐</b>"
    else:
        price_line = f"💵 Цена: <b>{quote.final} ⭐</b>"
    details: list[str] = []
    if quote.lab_percent:
        details.append(f"🔥 Лаба дня: −{quote.lab_percent}%")
    if quote.promo_percent and quote.promo_code:
        details.append(
            f"🎁 Промокод <code>{esc(quote.promo_code, 32)}</code>: −{quote.promo_percent}%"
        )
    detail_block = ("\n".join(details) + "\n") if details else ""
    owned = "✅ <i>Этот вариант уже есть в ваших покупках. Можно купить ещё раз.</i>\n" if already_owned else ""
    if quote.promo_block == "ended":
        dropped = "❌ Промокод закончился.\n"
    elif quote.promo_block == "wrong_lab" and quote.promo_bound_code:
        lab_note = f"№{quote.promo_bound_lab}" if quote.promo_bound_lab else "другой лабораторной"
        dropped = (
            f"⚠️ Промокод <code>{esc(quote.promo_bound_code, 32)}</code> "
            f"действует только на лабораторную {lab_note}.\n"
        )
    elif quote.promo_block == "missing":
        dropped = "⚠️ Сохранённый промокод больше не действует.\n"
    else:
        dropped = ""
    rating = format_avg(rating_total, rating_count)
    rating_line = f"⭐ Рейтинг: <b>{rating}</b>"
    if rating_count:
        rating_line += f" · отзывов: {rating_count}"
    comment_lines = []
    for score, text in comments:
        comment_lines.append(f"• {score}⭐ {esc(text, 120)}")
    comments_block = ("\n" + "\n".join(comment_lines)) if comment_lines else ""
    return (
        f"📘 <b>Лабораторная №{lab_number}</b>\n"
        f"🔢 Вариант <b>{variant}</b> · формат <code>{esc(extension, 8)}</code>\n"
        f"{DIVIDER}\n"
        f"{price_line}\n"
        f"{detail_block}"
        f"{rating_line}{comments_block}\n"
        f"{DIVIDER}\n"
        f"{owned}{dropped}"
        "<i>После оплаты файл придёт в этот чат.</i>"
    )


def thanks() -> str:
    return (
        "🎉 <b>Спасибо за покупку!</b>\n"
        f"{DIVIDER}\n"
        "Ваша лабораторная во вложении. Успехов в учёбе!"
    )


def first_purchase() -> str:
    return (
        "🎊 <b>Это ваша первая покупка!</b>\n"
        f"{DIVIDER}\n"
        "Добро пожаловать.\n"
        "<i>Успехов на защите.</i>"
    )


def file_refunded() -> str:
    return (
        "⚠️ <b>Файл уже недоступен</b>\n"
        f"{DIVIDER}\n"
        "Звёзды возвращены на ваш баланс Telegram.\n"
        "<i>Если они не появились сразу, подождите минуту и проверьте профиль.</i>"
    )


def file_refund_failed(charge_id: str) -> str:
    return (
        "⚠️ <b>Не удалось выдать файл и вернуть звёзды автоматически</b>\n"
        f"{DIVIDER}\n"
        "Напишите администратору и укажите платёж:\n"
        f"<code>{esc(charge_id, 128)}</code>"
    )


def delivery_failed(charge_id: str) -> str:
    return (
        "⚠️ Оплата прошла, но Telegram не принял файл.\n"
        "Нажмите «Получить файл ещё раз» или напишите в поддержку.\n"
        f"Платёж: <code>{esc(charge_id, 128)}</code>"
    )


def already_accounted() -> str:
    return "Эта оплата уже была учтена. Отправляю файл ещё раз."


def order_refunded_already() -> str:
    return "По этому платежу звёзды уже возвращены."


def review_prompt() -> str:
    return (
        "⭐ <b>Оцените работу</b>\n"
        f"{DIVIDER}\n"
        "Насколько полезным был материал?\n"
        "<i>Средняя оценка появится в карточке товара.</i>"
    )


def review_text_prompt() -> str:
    return (
        "✍️ Напишите короткий отзыв одним сообщением\n"
        "<i>или нажмите «Пропустить».</i>"
    )


def review_saved() -> str:
    return "🙏 <b>Спасибо!</b> Отзыв сохранён и виден в карточке товара."


def _top_lines(buyers: list[RankedBuyer]) -> str:
    if not buyers:
        return "<i>Пока пусто. Первое место свободно.</i>"
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for index, row in enumerate(buyers, start=1):
        user = row.user
        medal = medals[index - 1] if index <= 3 else "🏅"
        username = (user.username or "").strip().lstrip("@")
        nick = f"@{esc(username, 32)}" if username else "@None"
        lines.append(
            f"{medal} <b>{index}.</b> {esc(user.full_name, 40)} · {nick} · "
            f"<code>{user.id}</code> — <b>{row.stars}</b> ⭐"
        )
    return "\n".join(lines)


def top(buyers: list[RankedBuyer], rank: int | None, *, weekly: bool) -> str:
    title = "За неделю" if weekly else "За всё время"
    note = (
        "Последние 7 дней, без возвратов."
        if weekly
        else "Все оплаченные покупки."
    )
    place = f"\n📍 Ваше место: <b>{rank}</b>" if rank else "\n📍 Вас пока нет в этом списке."
    return (
        f"🏆 <b>Топ покупателей · {title}</b>\n"
        f"{DIVIDER}\n"
        f"{_top_lines(buyers)}"
        f"{place}\n"
        f"{DIVIDER}\n"
        f"<i>{note} Рейтинг по потраченным звёздам.</i>"
    )


def help_text() -> str:
    return (
        "ℹ️ <b>Помощь</b>\n"
        f"{DIVIDER}\n"
        "<b>Команды</b>\n"
        "/start — запуск и главное меню\n"
        "/help — эта справка\n"
        "/profile — профиль и промокод\n"
        "/catalog — каталог лабораторных\n"
        "/paysupport — вопрос по оплате\n"
        "/admin — админ-панель <i>(только администраторы)</i>\n"
        f"{DIVIDER}\n"
        "<b>Кнопки</b>\n"
        "🏠 Главное меню и ℹ️ Помощь — внизу клавиатуры.\n"
        "Остальная навигация — инлайн-кнопками.\n"
        "◀️ Назад возвращает на предыдущий шаг, 🏠 В меню — в начало.\n"
        f"{DIVIDER}\n"
        "<b>Как купить</b>\n"
        "1. Каталог → номер лабораторной → вариант.\n"
        "2. Проверьте цену в ⭐ и нажмите «Купить».\n"
        "3. Оплатите счёт Telegram Stars.\n"
        "4. Файл придёт в чат сразу после оплаты.\n"
        f"{DIVIDER}\n"
        "<b>Скидки</b>\n"
        "🔥 Лаба дня — номер и процент выбирает администратор.\n"
        "🎁 Промокод вводится в профиле и действует только на одну лабораторную.\n"
        "Если активации кончились, бот пишет, что промокод закончился.\n"
        "Скидки считаются по очереди, цена — целое число звёзд, минимум 1.\n"
        f"{DIVIDER}\n"
        "<b>После оплаты</b>\n"
        "Файл прикреплён к сообщению. Кнопка «Получить файл ещё раз» отправит его повторно.\n"
        "Бот попросит оценку 1–5 и короткий отзыв.\n"
        f"{DIVIDER}\n"
        "<b>Возврат</b>\n"
        "Если файл исчез с сервера после оплаты, бот возвращает звёзды сам.\n"
        "Другие возвраты делает администратор бота из админ-панели "
        "(это тест для владельца бота, не кнопка покупателя)."
    )


def paysupport(user_id: int) -> str:
    return (
        "💬 <b>Поддержка оплаты</b>\n"
        f"{DIVIDER}\n"
        "Если звёзды списались, а файла нет — нажмите «Получить файл ещё раз» "
        "под сообщением о покупке или откройте историю в профиле.\n"
        "Для ручного возврата напишите администратору бота.\n"
        f"Ваш ID: <code>{user_id}</code>"
    )


def banned() -> str:
    return (
        "🚫 <b>Доступ ограничен</b>\n"
        f"{DIVIDER}\n"
        "Аккаунт заблокирован администратором."
    )


def admin_denied() -> str:
    return "⛔ Админ-панель доступна только администраторам бота."


def admin_menu() -> str:
    return (
        "🛠 <b>Админ-панель</b>\n"
        f"{DIVIDER}\n"
        "⚙️ Цена · 🔥 Лаба дня · 📢 Рассылка · 💸 Возврат\n"
        "📊 Статистика · 🎁 Промокоды · 👥 Пользователи\n"
        f"{DIVIDER}\n"
        "<i>Возврат звёзд доступен только владельцу бота и нужен для тестов.</i>"
    )


def admin_price_prompt(current: int) -> str:
    return (
        f"⚙️ <b>Новая цена</b>\n"
        f"{DIVIDER}\n"
        f"Сейчас: <b>{current} ⭐</b>\n"
        "Отправьте целое число звёзд (от 1). Оно применится ко всем новым покупкам."
    )


def admin_price_saved(value: int) -> str:
    return f"✅ Цена сохранена: <b>{value} ⭐</b>"


def admin_price_bad() -> str:
    return "❌ Нужно целое число звёзд от 1 до 1 000 000."


def admin_broadcast_prompt() -> str:
    return (
        "📢 <b>Рассылка</b>\n"
        f"{DIVIDER}\n"
        "Пришлите текст, фото или документ.\n"
        "Бот скопирует сообщение всем, кто не заблокирован.\n"
        "<i>Между отправками пауза 0,05 с. Отчёт придёт отдельным сообщением.</i>"
    )


def admin_broadcast_started() -> str:
    return "🚀 Рассылка запущена. Бот продолжит отвечать на оплаты, отчёт придёт по завершении."


def admin_broadcast_busy() -> str:
    return "⏳ Рассылка уже выполняется. Дождитесь отчёта."


def admin_broadcast_need_content() -> str:
    return "Пришлите текст, фото или документ — это сообщение уйдёт пользователям."


def admin_refund_user_prompt() -> str:
    return (
        "💸 <b>Возврат звёзд</b>\n"
        f"{DIVIDER}\n"
        "Только для владельца бота, для проверки оплаты.\n"
        "Отправьте Telegram ID пользователя."
    )


def admin_refund_unknown_user() -> str:
    return "Пользователь не найден. Пусть он сначала напишет боту /start."


def admin_refund_bad_user() -> str:
    return "❌ ID должен быть положительным целым числом."


def admin_refund_pick(user: User, has_paid_items: bool) -> str:
    hint = (
        "Выберите покупку кнопкой, верните звёзды за все работы, "
        "отправьте charge_id или «-» для последней оплаты."
        if has_paid_items
        else "Оплаченных покупок нет. Можно ввести charge_id вручную, если платёж есть в Telegram."
    )
    return (
        f"💸 <b>Возврат · {esc(user.full_name, 40)}</b>\n"
        f"ID: <code>{user.id}</code>\n"
        f"{DIVIDER}\n"
        f"{hint}"
    )


def admin_refund_confirm(
    *,
    user_id: int,
    charge_id: str,
    lab_number: int | None,
    variant: int | None,
    price: int | None,
    in_database: bool,
) -> str:
    if in_database and lab_number and variant and price:
        about = f"Лаб. №{lab_number}, вариант {variant} · <b>{price} ⭐</b>\n"
    elif in_database:
        about = "Покупка найдена в базе.\n"
    else:
        about = "⚠️ В базе такой покупки нет. Звёзды уйдут только через Telegram.\n"
    return (
        "❓ <b>Подтвердите возврат</b>\n"
        f"{DIVIDER}\n"
        f"Пользователь: <code>{user_id}</code>\n"
        f"{about}"
        f"charge_id: <code>{esc(charge_id, 128)}</code>\n"
        f"{DIVIDER}\n"
        "<i>Действие вернёт звёзды и пометит покупку как refunded.</i>"
    )


def admin_refund_all_confirm(user_id: int, count: int, stars: int) -> str:
    return (
        "❓ <b>Вернуть звёзды за все работы?</b>\n"
        f"{DIVIDER}\n"
        f"Пользователь: <code>{user_id}</code>\n"
        f"Оплаченных покупок: <b>{count}</b>\n"
        f"К возврату: <b>{stars} ⭐</b>\n"
        f"{DIVIDER}\n"
        "<i>Каждая оплаченная работа будет возвращена через Telegram "
        "и помечена как refunded. Уже возвращённые покупки не входят в список.</i>"
    )


def admin_refund_all_done(ok_count: int, fail_count: int, stars: int, failed_lines: str) -> str:
    body = (
        "✅ <b>Возврат за все работы</b>\n"
        f"{DIVIDER}\n"
        f"Возвращено: <b>{ok_count}</b> · <b>{stars} ⭐</b>\n"
        f"Ошибок: <b>{fail_count}</b>"
    )
    if failed_lines:
        body += f"\n{DIVIDER}\n{failed_lines}"
    return body


def admin_refund_done(charge_id: str, updated: bool) -> str:
    tail = "Покупка помечена как возврат, баланс в базе уменьшен." if updated else "Запрос в Telegram выполнен."
    return (
        f"✅ Возврат выполнен.\n<code>{esc(charge_id, 128)}</code>\n{tail}"
    )


def admin_refund_already() -> str:
    return "Эта покупка уже помечена как возвращённая."


def admin_refund_mismatch() -> str:
    return "Этот charge_id принадлежит другому пользователю."


def admin_refund_fail(reason: str) -> str:
    return f"❌ Telegram не принял возврат.\n<code>{esc(reason, 300)}</code>"


def admin_refund_no_paid() -> str:
    return "У пользователя нет оплаченных покупок."


def admin_stats(stats_users: int, purchases: int, earned: int, refunded: int, lines: str) -> str:
    return (
        "📊 <b>Статистика</b>\n"
        f"{DIVIDER}\n"
        f"👥 Пользователей: <b>{stats_users}</b>\n"
        f"🛒 Оплаченных покупок: <b>{purchases}</b>\n"
        f"⭐ Заработано: <b>{earned}</b>\n"
        f"↩️ Возвратов: <b>{refunded}</b>\n"
        f"{DIVIDER}\n"
        f"<b>Топ-5 лабораторных</b>\n"
        f"{lines}"
    )


def admin_promos(promos: list[PromoCode], truncated: bool) -> str:
    if not promos:
        body = "Промокодов пока нет."
    else:
        rows = []
        for promo in promos:
            lab = f"лаб. №{promo.lab_number}" if promo.lab_number else "без лабораторной"
            rows.append(
                f"• <code>{esc(promo.code, 32)}</code> · −{promo.discount_percent}% · "
                f"{lab} · осталось {promo.uses_left}"
            )
        body = "\n".join(rows)
    extra = "\n<i>Показаны последние 30.</i>" if truncated else ""
    return f"🎁 <b>Промокоды</b>\n{DIVIDER}\n{body}{extra}"


def admin_promo_code_prompt() -> str:
    return (
        "🎁 <b>Новый промокод</b>\n"
        f"{DIVIDER}\n"
        "Отправьте код: 3–32 символа, латиница, цифры, _ или -."
    )


def admin_promo_percent_prompt(code: str) -> str:
    return (
        f"Код <code>{esc(code, 32)}</code> принят.\n"
        "Отправьте скидку в процентах: целое число от 1 до 99."
    )


def admin_promo_uses_prompt() -> str:
    return "Сколько активаций у кода? Целое число от 1 до 1 000 000."


def admin_promo_lab_prompt() -> str:
    return (
        "На какую лабораторную действует код?\n"
        "Отправьте номер, например <code>1</code>. Скидка сработает только на нём."
    )


def admin_promo_bad_lab() -> str:
    return "❌ Номер лабораторной — целое число от 1."


def admin_promo_created(code: str, percent: int, uses: int, lab_number: int) -> str:
    return (
        f"✅ Промокод <code>{esc(code, 32)}</code> создан: "
        f"−{percent}%, лабораторная №{lab_number}, активаций {uses}."
    )


def admin_lab_day_prompt(lab_number: int | None, percent: int, available: list[int]) -> str:
    if lab_number is None or percent <= 0:
        current = "Сейчас лаба дня не выбрана."
    else:
        current = f"Сейчас: лабораторная <b>№{lab_number}</b>, скидка <b>{percent}%</b>."
    if available:
        nums = ", ".join(f"№{number}" for number in available)
    else:
        nums = "пока нет загруженных работ"
    return (
        f"🔥 <b>Лаба дня</b>\n"
        f"{DIVIDER}\n"
        f"{current}\n"
        f"В каталоге есть: {nums}.\n"
        "Нажмите номер, чтобы поставить или заменить лабу дня.\n"
        "Кнопка ниже удаляет текущую. Можно и текстом: номер или <code>0</code>."
    )


def admin_lab_day_percent_prompt(lab_number: int) -> str:
    return (
        f"Лабораторная <b>№{lab_number}</b>.\n"
        "Отправьте скидку в процентах: целое число от 1 до 99."
    )


def admin_lab_day_saved(lab_number: int, percent: int) -> str:
    return f"✅ Лаба дня: <b>№{lab_number}</b>, скидка <b>{percent}%</b>."


def admin_lab_day_cleared() -> str:
    return "✅ Лаба дня выключена."


def admin_lab_day_bad_number() -> str:
    return "❌ Номер лабораторной — целое число из каталога, либо 0 чтобы выключить."


def admin_lab_day_missing(lab_number: int, available: list[int]) -> str:
    if available:
        nums = ", ".join(f"№{number}" for number in available)
    else:
        nums = "файлы ещё не загружены"
    return (
        f"❌ Лабораторной <b>№{lab_number}</b> нет в каталоге, скидка не сохранена.\n"
        f"Сейчас доступны: {nums}."
    )


def admin_promo_bad_code() -> str:
    return "❌ Код: 3–32 символа, только A–Z, 0–9, _ и -."


def admin_promo_exists() -> str:
    return "❌ Такой код уже есть."


def admin_promo_bad_percent() -> str:
    return "❌ Процент — целое число от 1 до 99."


def admin_promo_bad_uses() -> str:
    return "❌ Число активаций — целое от 1 до 1 000 000."


def admin_users(total: int, shown: int) -> str:
    return (
        "👥 <b>Пользователи</b>\n"
        f"{DIVIDER}\n"
        f"Всего: <b>{total}</b>. Показаны последние <b>{shown}</b>.\n"
        "<i>Нажмите человека, чтобы открыть карточку и бан.</i>"
    )


def admin_user_card(user: User) -> str:
    username = f"@{esc(user.username)}" if user.username else "—"
    status = "🚫 заблокирован" if user.is_banned else "✅ активен"
    return (
        f"👤 <b>{esc(user.full_name, 80)}</b>\n"
        f"{DIVIDER}\n"
        f"Username: {username}\n"
        f"ID: <code>{user.id}</code>\n"
        f"Статус: {status}\n"
        f"Покупок: <b>{user.purchases_count}</b>\n"
        f"Потрачено: <b>{user.stars_spent}</b> ⭐\n"
        f"Регистрация: {fmt_dt(user.registered_at)}"
    )


def outdated() -> str:
    return "Кнопка устарела. Откройте меню заново."


def not_integer() -> str:
    return "Нужно целое число. Попробуйте ещё раз или нажмите отмену."


def confirm_buttons_only() -> str:
    return "Нажмите «Подтвердить возврат» или «Отмена»."


def invoice_failed(reason: str) -> str:
    return (
        "❌ <b>Не удалось выставить счёт</b>\n"
        f"{DIVIDER}\n"
        "Проверьте, что бот запущен с токеном @BotFather и платежи Stars доступны.\n"
        f"<code>{esc(reason, 240)}</code>"
    )


def resend_ok() -> str:
    return "📄 Файл отправлен ещё раз."


def review_not_found() -> str:
    return "Покупка для отзыва не найдена."


def review_need_rating() -> str:
    return "Сначала поставьте оценку кнопками."
