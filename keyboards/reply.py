"""Постоянная reply-клавиатура: только меню и помощь."""

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

from utils.texts import BTN_HELP, BTN_MAIN_MENU


def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=BTN_MAIN_MENU),
                KeyboardButton(text=BTN_HELP),
            ]
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Меню или помощь",
    )
