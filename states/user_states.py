"""Состояния пользователя: промокод и текст отзыва."""

from aiogram.fsm.state import State, StatesGroup


class ProfileStates(StatesGroup):
    enter_promo = State()


class ReviewStates(StatesGroup):
    wait_text = State()
