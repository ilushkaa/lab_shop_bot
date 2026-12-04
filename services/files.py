"""Безопасное чтение каталога лабораторных. Имена только variant_N.pdf|docx|zip."""

from __future__ import annotations

import re
from pathlib import Path

import config

_VARIANT_RE = re.compile(r"^variant_(\d+)\.(pdf|docx|zip)$", re.IGNORECASE)
_EXT_RANK = {"pdf": 0, "docx": 1, "zip": 2}


def labs_root() -> Path:
    root = config.LABS_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve().relative_to(root)
    except ValueError:
        return False
    return True


def _lab_folders() -> dict[int, Path]:
    root = labs_root()
    found: dict[int, Path] = {}
    for entry in root.iterdir():
        if not entry.is_dir() or not entry.name.isdigit():
            continue
        number = int(entry.name)
        if number <= 0:
            continue
        resolved = entry.resolve()
        if not _inside(root, resolved):
            continue
        previous = found.get(number)
        if previous is None or entry.name == str(number):
            found[number] = resolved
    return found


def _variants_in(folder: Path) -> dict[int, Path]:
    root = labs_root()
    found: dict[int, tuple[int, Path]] = {}
    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        match = _VARIANT_RE.match(entry.name)
        if match is None:
            continue
        number = int(match.group(1))
        if number <= 0:
            continue
        resolved = entry.resolve()
        if not _inside(root, resolved):
            continue
        rank = _EXT_RANK[match.group(2).lower()]
        previous = found.get(number)
        if previous is None or rank < previous[0]:
            found[number] = (rank, resolved)
    return {number: path for number, (_rank, path) in found.items()}


def get_available_labs() -> list[int]:
    """Номера папок, где есть хотя бы один файл variant_N.(pdf|docx|zip)."""
    available: list[int] = []
    for number, folder in _lab_folders().items():
        if _variants_in(folder):
            available.append(number)
    return sorted(available)


def get_variants(lab_number: int) -> list[int]:
    if not isinstance(lab_number, int) or isinstance(lab_number, bool) or lab_number <= 0:
        return []
    folder = _lab_folders().get(lab_number)
    if folder is None:
        return []
    return sorted(_variants_in(folder))


def get_file_path(lab_number: int, variant: int) -> Path | None:
    if (
        not isinstance(lab_number, int)
        or isinstance(lab_number, bool)
        or not isinstance(variant, int)
        or isinstance(variant, bool)
        or lab_number <= 0
        or variant <= 0
    ):
        return None
    folder = _lab_folders().get(lab_number)
    if folder is None:
        return None
    return _variants_in(folder).get(variant)
