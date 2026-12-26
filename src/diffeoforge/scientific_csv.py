"""CSV serialization for typed scientific values and untrusted text."""

from __future__ import annotations

import csv
import math
from collections.abc import Iterable, Sequence
from io import StringIO

CSVValue = str | int | float | None


def ordered_labels(values: Iterable[str], *, archived_order: Sequence[str] = ()) -> list[str]:
    """Order distinct spellings reproducibly, preserving historical casefold ties only."""
    positions = {label: index for index, label in enumerate(archived_order)}
    return sorted(values, key=lambda value: (value.casefold(), positions.get(value, 0), value))


def csv_text_cell(value: str) -> str:
    """Keep identifiers, labels and headings safe for spreadsheet import."""
    if not isinstance(value, str):
        raise TypeError("CSV text cells require a string")
    return f"'{value}" if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def csv_number_cell(value: float | int | None) -> str:
    """Write an exact integer, a round-trippable float64 or a missing value."""
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("CSV numeric cells require a number or None")
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        raise ValueError("CSV numeric cells must be finite")
    return format(value, ".17g")


def verify_numeric_cells(content: str, rows: Sequence[Sequence[CSVValue]]) -> None:
    """Read back numeric CSV columns independently from their formatting."""
    reader = csv.reader(StringIO(content, newline=""), strict=True)
    if not next(reader, None):
        raise ValueError("CSV header missing")
    for fields, expected in zip(reader, rows, strict=True):
        for field, value in zip(fields, expected, strict=True):
            if isinstance(value, str):
                continue
            if value is None:
                matches = field == ""
            elif isinstance(value, int):
                matches = int(field) == value
            else:
                matches = float(field) == value
            if not matches:
                raise ValueError("CSV numeric value differs after serialization")
