"""On-demand review of ordinary fits across forms. No dispatch or approval controls."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QWidget

from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.pilot_cohort_comparison import contrast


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
    count = row["attempts"][name]
    attempt = f"Latest of {count} trials · " if count > 1 else ""
    if not observation.intervals:
        reason = observation.issues[0] if observation.issues else "no complete measurement"
        return attempt + reason.capitalize()
    low, high = observation.intervals["p95"]
    p99 = observation.intervals["p99"][1]
    regional = observation.intervals["regional_tail"][1]
    result = (f"{attempt}P95 {100*low:.3g}–{100*high:.3g}% · P99 {100*p99:.3g}%"
              f" · regional {100*regional:.3g}%")
    notes = list(observation.issues)
    if row["worst"] == name:
        notes.insert(0, "highest P95")
    return result + ("\n" + " · ".join(notes) if notes else "")


def _pending(order, rows, indices):
    """Keep the unresolved specimen and its setting together in the guidance."""
    for name in order:
        for i in indices:
            observation = rows[i]["results"].get(name)
            if observation and not observation.intervals:
                return f"Check the incomplete trial for {name} with setting {i + 1}."
            if observation and "duplicate source surface" in observation.issues:
                return f"Check {name}. Another form uses the same source surface."
    for name in order:
        for i in indices:
            observation = rows[i]["results"].get(name)
            if observation and observation.issues:
                return f"Review {name} with setting {i + 1} · {observation.issues[0]}."
    for name in order:
        missing = [i for i in indices if name in rows[i]["missing"]]
        if missing:
            what = "both settings" if len(missing) > 1 else f"setting {missing[0] + 1}"
            return f"Check {name} with {what}."
    return ""


def _difference(index, detail):
    metric = {"p95": "P95", "p99": "P99", "regional_tail": "worst regional distance"}.get(
        detail["metric"], "distance in one original region"
    )
    return (f"Setting {index + 1} has a lower {metric} on {detail['specimen']} "
            f"(sample gap ≈ {100 * detail['gap']:.3g} percentage points).")


def _advice(order, rows, indices):
    selected = [rows[i] for i in indices]
    if len(indices) == 2 and indices[0] == indices[1]:
        return "Select two different settings."
    pending = _pending(order, rows, indices)
    if len(indices) == 1:
        return pending or f"Inspect {selected[0]['worst']} first. It has the highest P95."
    pair = contrast(order, *selected)
    status = pair["status"]
    if status == "unmatched":
        if pair.get("specimen"):
            return f"Check {pair['specimen']}. The original samples differ between settings."
        if pair["reason"] == "saved starts":
            return "A saved start affects this comparison. Compare two fresh starts."
        return f"These trials differ in {pair['reason']}. Compare matched trials."
    if status == "insufficient":
        return f"{pending} Check both settings on the same two or more forms."
    if status == "review":
        return pending
    if status == "tradeoff":
        return "Trade-off. " + " ".join(
            _difference(i, diff) for i, diff in zip(indices, pair["differences"], strict=True)
        )
    if status == "mixed":
        return "No consistent advantage. " + (pending or "Inspect the highest P95 in each column.")
    if status == "partial":
        return f"Only {pair['paired']} of {len(order)} forms are paired. {pending}"
    index = next(i for i in indices if rows[i]["setting"] == pair["setting"])
    return (f"Setting {index + 1} improved at least one measure with no detected regression "
            f"in this pair. Inspect {rows[index]['worst']} first for its highest P95.")


def _populate(panel, summary):
    order, rows = summary["order"], summary["rows"]
    layout = QGridLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setHorizontalSpacing(14)
    layout.setVerticalSpacing(9)
    advice = _label()
    layout.addWidget(advice, 0, 0, 1, -1)
    title = f"{len(rows)} settings · latest trial per form" if len(rows) > 2 else (
        "Latest trial per form"
    )
    layout.addWidget(_label(title), 1, 0)
    layout.addWidget(_label("Measured forms"), 2, 0)
    for line, name in enumerate(order, 3):
        layout.addWidget(_label(name), line, 0)
    indices = list(summary["initial_indices"])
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


def present(window, guidance):
    summary = (guidance or {}).get("cohort_comparison")
    if (not summary or getattr(window, "_worker", None) is not None
            or getattr(window, "_restoring_search", False)):
        return
    panel = QWidget()
    disclosure = InfoDisclosure("Compare settings across forms", panel)

    def populate(expanded):
        if expanded and panel.layout() is None:
            _populate(panel, summary)

    disclosure.toggle_button.toggled.connect(populate)
    window.content_layout.addWidget(disclosure)
