from __future__ import annotations

import math
import sys

import pytest

from diffeoforge.scientific_csv import csv_number_cell, csv_text_cell, verify_numeric_cells


def test_csv_numeric_cells_preserve_float64_boundaries_counts_and_missing_values() -> None:
    for value in (0.0, -0.0, -0.25, -math.ulp(0.0), -sys.float_info.max, sys.float_info.max):
        assert float(csv_number_cell(value)).hex() == value.hex()
    assert csv_number_cell(2**54 + 1) == str(2**54 + 1)
    assert csv_number_cell(None) == ""
    for invalid in ("-0.25", "=2+3", True):
        with pytest.raises(TypeError):
            csv_number_cell(invalid)
    for non_finite in (math.inf, -math.inf, math.nan):
        with pytest.raises(ValueError):
            csv_number_cell(non_finite)


def test_csv_text_cells_keep_spreadsheet_protection() -> None:
    for prefix in "=+-@\t\r":
        assert csv_text_cell(prefix + "01") == "'" + prefix + "01"
    assert csv_text_cell("") == ""
    assert csv_text_cell("sample-1") == "sample-1"


def test_numeric_csv_readback_detects_changed_values_and_missing_fields() -> None:
    rows = [("a,b", 3, -0.25, None)]
    header = "label,count,mean,sd\n"
    verify_numeric_cells(header + '"a,b",3,-0.25,\n', rows)
    for fields in ("4,-0.25,", "3,0.25,", "3,'-0.25,", "3,-0.25,0", "3,-0.25"):
        with pytest.raises(ValueError):
            verify_numeric_cells(header + f'"a,b",{fields}\n', rows)
