"""On-demand review of ordinary fits across forms. No dispatch or approval controls."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QWidget

from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.pilot_cohort_comparison import contrast

_ADVICE = {
    "insufficient": "Check both settings on the same two or more forms before comparing.",
    "unmatched": "Compare fresh starts on the same template, solver and iteration budget.",
    "review": "Inspect provisional results, numerical checks and outstanding reviews first.",
    "tradeoff": "The advantage reverses across forms or measurements. Inspect both worst fits.",
    "mixed": "No consistent advantage across the two samples and all regions.",
}


def _label(text=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName("infoDisclosureText")
    widget.setWordWrap(True)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def _name(index, row):
    s = row["setting"]
    return f"{index + 1} · {s.method.title()} · {s.controls} controls"


def _details(s):
    solver = "RK2" if s.rk2 else "Euler"
    start = "fresh start" if s.start == "fresh" else "saved start"
    return (f"Attachment {s.attachment:.5g} · movement {s.movement:.5g} · noise {s.noise:.5g}"
            f"\nGrid {s.grid[:8]} · spacing {s.spacing:.5g} · {solver} × {s.timepoints}"
            f" · {s.precision}"
            f"\n{start} · up to {s.iterations} iterations · tolerance {s.tolerance:g}")


def _distance(row, name):
    observation = row["results"].get(name)
    if not observation:
        return "No matching trial"
    if not observation.intervals:
        return "No complete measurement"
    low, high = observation.intervals["p95"]
    p99 = observation.intervals["p99"][1]
    regional = observation.intervals["regional_tail"][1]
    result = (f"{100*low:.3g}–{100*high:.3g}% · P99 {100*p99:.3g}%"
              f" · regional {100*regional:.3g}%")
    notes = list(observation.issues)
    if row["worst"] == name:
        notes.insert(0, "highest P95")
    return result + ("\n" + " · ".join(notes) if notes else "")


def _advice(order, rows, indices):
    selected = [rows[i] for i in indices]
    if len(indices) == 1:
        return "Check the form with the highest P95 before adopting these settings."
    if indices[0] == indices[1]:
        return "Select two different settings."
    pair = contrast(order, *selected)
    if pair["status"] in _ADVICE:
        return _ADVICE[pair["status"]]
    index = next(i for i in indices if rows[i]["setting"] == pair["setting"])
    if pair["status"] == "partial":
        return (f"Setting {index + 1} has an advantage on {pair['paired']} paired forms. "
                "Check the missing forms for both settings.")
    return (f"Of this pair, inspect setting {index + 1} first. "
            "It improved at least one measure without a detected regression on any form.")


def _panel(summary):
    order, rows = summary["order"], summary["rows"]
    panel = QWidget()
    layout = QGridLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setHorizontalSpacing(14)
    layout.setVerticalSpacing(9)
    advice = _label()
    layout.addWidget(advice, 0, 0, 1, -1)
    layout.addWidget(_label("Latest trial per setting"), 1, 0)
    layout.addWidget(_label("Measured forms"), 2, 0)
    for line, name in enumerate(order, 3):
        layout.addWidget(_label(name), line, 0)
    indices = sorted(range(len(rows)), key=lambda i: (
        rows[i]["setting"] != summary["winner"], len(rows[i]["missing"])
    ))[:2]
    columns = []
    selectors = []

    def refresh():
        advice.setText(_advice(order, rows, indices))
        for index, (details, cells) in zip(indices, columns, strict=True):
            row = rows[index]
            measured = len(order) - len(row["missing"])
            details.setText(f"{measured} / {len(order)}\n" + _details(row["setting"]))
            for name, cell in zip(order, cells, strict=True):
                cell.setText(_distance(row, name))

    def select(side, index):
        if index >= 0:
            indices[side] = index
            refresh()

    for side, index in enumerate(indices):
        col = side + 1
        if len(rows) > 2:
            selector = QComboBox()
            selector.setAccessibleName(f"Compare pilot setting {col}")
            selector.addItems([_name(i, row) for i, row in enumerate(rows)])
            selector.setCurrentIndex(index)
            layout.addWidget(selector, 1, col)
            selectors.append(selector)
        else:
            layout.addWidget(_label(_name(index, rows[index])), 1, col)
        details = _label()
        cells = [_label() for _ in order]
        columns.append((details, cells))
        layout.addWidget(details, 2, col)
        for line, cell in enumerate(cells, 3):
            layout.addWidget(cell, line, col)
        layout.setColumnStretch(col, 2)
    layout.setColumnStretch(0, 1)
    for side, selector in enumerate(selectors):
        selector.currentIndexChanged.connect(lambda index, side=side: select(side, index))
    refresh()
    layout.addWidget(_label(
        "P95 range from two samples, higher P99 and worst regional distance, "
        "all as % of the original diagonal. Lower is closer. "
        "Single-form measurements only. Common-model approvals are separate."
    ), len(order) + 3, 0, 1, -1)
    return panel


def present(window, guidance):
    summary = (guidance or {}).get("cohort_comparison")
    if (not summary or getattr(window, "_worker", None) is not None
            or getattr(window, "_restoring_search", False)):
        return
    window.content_layout.addWidget(
        InfoDisclosure("Compare settings across forms", _panel(summary))
    )
