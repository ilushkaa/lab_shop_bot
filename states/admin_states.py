"""Состояния админ-панели."""

from aiogram.fsm.state import State, StatesGroup


class AdminStates(StatesGroup):
    change_price = State()
    broadcast_wait_message = State()
    refund_user_id = State()
    refund_charge_id = State()
    refund_confirm = State()
    promo_code = State()
    promo_percent = State()
    promo_uses = State()
    promo_lab = State()
    lab_day_number = State()
    lab_day_percent = State()
