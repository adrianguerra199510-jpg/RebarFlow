"""Orden de las marcas de barra: alfabético, numérico y alfanumérico (natural), ascendente o descendente.

* **Alfabético** (``alpha``): letra por letra, sin distinguir mayúsculas: ``A1, A10, A2, B1``.
* **Numérico** (``numeric``): por el primer número que lleve la marca (``A12`` → 12); a igual número, el orden
  alfanumérico. Las marcas sin ningún número van siempre al final.
* **Alfanumérico** (``natural``): los números se comparan por su valor, no letra por letra: ``A1, A2, A10, B1``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from typing import TypeVar

T = TypeVar("T")

MODE_ALPHA = "alpha"
MODE_NUMERIC = "numeric"
MODE_NATURAL = "natural"
MODES = (MODE_ALPHA, MODE_NUMERIC, MODE_NATURAL)
MODE_NAMES = {MODE_ALPHA: "alfabético", MODE_NUMERIC: "numérico", MODE_NATURAL: "alfanumérico"}

_CHUNKS = re.compile(r"(\d+)")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def alpha_key(mark: str) -> tuple[str, str]:
    """Orden alfabético: sin distinguir mayúsculas (a igualdad, las mayúsculas primero)."""
    return mark.casefold(), mark


def natural_key(mark: str) -> tuple[tuple[int, int, str], ...]:
    """Orden alfanumérico: las partes numéricas se comparan por su valor (``A2`` antes que ``A10``)."""
    chunks = []
    for index, chunk in enumerate(_CHUNKS.split(mark)):
        if index % 2:  # trozo numérico
            chunks.append((0, int(chunk), ""))
        elif chunk:
            chunks.append((1, 0, chunk.casefold()))
    return tuple(chunks)


def first_number(mark: str) -> float | None:
    """Primer número de la marca (``"A12"`` → 12.0), o ``None`` si no tiene."""
    found = _NUMBER.search(mark)
    return float(found.group()) if found else None


def sort_marks(items: Iterable[T], mode: str, descending: bool = False, key: Callable[[T], str] = str) -> list[T]:
    """``items`` ordenados por su marca (``key(item)``) según ``mode``; estable: las marcas iguales conservan su orden.

    En el modo numérico las marcas sin número quedan al final, también en orden descendente.
    """
    if mode not in MODES:
        raise ValueError(f"Orden desconocido {mode!r} (use {', '.join(MODES)}).")
    items = list(items)
    if mode == MODE_ALPHA:
        return sorted(items, key=lambda item: alpha_key(key(item)), reverse=descending)
    if mode == MODE_NATURAL:
        return sorted(items, key=lambda item: natural_key(key(item)), reverse=descending)
    numbered = [item for item in items if first_number(key(item)) is not None]
    plain = [item for item in items if first_number(key(item)) is None]
    numbered = sorted(numbered, key=lambda item: (first_number(key(item)), natural_key(key(item))), reverse=descending)
    return numbered + sorted(plain, key=lambda item: natural_key(key(item)), reverse=descending)


def is_sorted(marks: Sequence[str], mode: str, descending: bool = False) -> bool:
    """Si ``marks`` ya está en ese orden."""
    return list(marks) == sort_marks(marks, mode, descending)
