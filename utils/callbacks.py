"""Разбор callback_data с числовыми хвостами."""

from __future__ import annotations


def parse_ints(data: str, *prefix: str) -> tuple[int, ...] | None:
    """Возвращает положительные целые после префикса или None, если формат чужой.

    Пример: parse_ints("var:1:2", "var") -> (1, 2)
    """
    parts = data.split(":")
    head = list(prefix)
    if parts[: len(head)] != head:
        return None
    tail = parts[len(head) :]
    if not tail:
        return None
    values: list[int] = []
    for item in tail:
        if not item.isdigit():
            return None
        number = int(item)
        if number <= 0 or number > 10**15:
            return None
        values.append(number)
    return tuple(values)
