"""CSV serialization for typed scientific values and untrusted text."""

from __future__ import annotations

import csv
import math
from collections.abc import Iterable, Sequence
from io import StringIO

CSVValue = str | int | float | None
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_ESCAPED_PREFIXES = (*_FORMULA_PREFIXES, "\n", "'")


def ordered_labels(values: Iterable[str], *, archived_order: Sequence[str] = ()) -> list[str]:
    """Order distinct spellings reproducibly, preserving historical casefold ties only."""
    positions = {label: index for index, label in enumerate(archived_order)}
    return sorted(values, key=lambda value: (value.casefold(), positions.get(value, 0), value))


def legacy_csv_text_cell(value: str) -> str:
    """Reproduce archived files only. Their apostrophe prefix was ambiguous."""
    return f"'{value}" if value.startswith(_FORMULA_PREFIXES) else value


def csv_text_cell(value: str) -> str:
    """Escape formula prefixes and literal leading apostrophes exactly once."""
    if not isinstance(value, str):
        raise TypeError("CSV text cells require a string")
    return f"'{value}" if value.lstrip(" ").startswith(_ESCAPED_PREFIXES) else value


def decode_csv_text_cell(field: str) -> str:
    """Recover a current-format text field and reject noncanonical escaping."""
    value = field.removeprefix("'")
    if field.startswith("'") != value.lstrip(" ").startswith(_ESCAPED_PREFIXES):
        raise ValueError("Invalid CSV text escape")
    return value


def csv_table_text(headers: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """Serialize preformatted cells, quoting embedded CR and LF separately."""
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return buffer.getvalue()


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


def verify_numeric_cells(
    content: str,
    rows: Sequence[Sequence[CSVValue]],
    *,
    headers: Sequence[str] | None = None,
    legacy: bool = False,
) -> None:
    """Verify typed values and their column identities before publishing a CSV."""
    reader = csv.reader(StringIO(content, newline=""), strict=True)
    observed = next(reader, None)
    if not observed:
        raise ValueError("CSV header missing")
    if not legacy:
        decoded = [decode_csv_text_cell(field) for field in observed]
        if not all(decoded) or len(set(decoded)) != len(decoded):
            raise ValueError("CSV headers must be nonempty and unique")
        if headers is not None and decoded != list(headers):
            raise ValueError("CSV header identity or order changed")
    for fields, expected in zip(reader, rows, strict=True):
        if len(fields) != len(observed):
            raise ValueError("CSV row width differs from header")
        for field, value in zip(fields, expected, strict=True):
            if isinstance(value, str):
                if not legacy and decode_csv_text_cell(field) != value:
                    raise ValueError("CSV text value differs after serialization")
                continue
            if value is None:
                matches = field == ""
            elif isinstance(value, int):
                matches = int(field) == value
            else:
                matches = float(field) == value
            if not matches:
                raise ValueError("CSV numeric value differs after serialization")
