"""Time choices for new corrections and read-only adaptive progress."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QSpinBox, QWidget

from diffeoforge.pilot_region_scope import label as area_label

SEARCH_DESCRIPTION = (
    "The pilot tests control points, movement widths and red-area weights. "
    "If progress slows, it can start another round within the same 600 iterations."
)
LOCAL_SCOPE = (
    "The starting deformation stays fixed. The pilot fits the {areas} "
    "locally, limits movement elsewhere and checks the whole surface after fitting. "
    "A rise in whole-surface P95 or P99 prevents automatic selection."
)

COMPARISONS = {
    "baseline_probe": "Starting control points",
    "cp_probe": "Additional control points",
    "motion_probe": "Narrower movement kernel",
    "radius_probe": "Adjust movement width",
    "weight_probe": "Increase weight on red areas",
    "refine_probe": "Compare red-area weights",
}


def local_scope(info):
    """Use the prepared trial's own declaration, never the current device or next offer."""
    strategy = (info or {}).get("strategy") or {}
    for key, areas in (("matched_manual_regions", "manually marked areas"),
                       ("automatic_regions", "automatically detected areas")):
        record = strategy.get(key)
        if isinstance(record, dict) and record.get("local_residual") is True:
            return LOCAL_SCOPE.format(areas=areas)
    return None


def _iterative_phase(progress):
    """Keep mark names in editor order, even when protected marks are interleaved."""
    purpose = progress["purpose"]
    phase = {
        "warm": "Initial fit",
        "continue": "Continue retained fit",
        "baseline_probe": "Reference fit",
        "cp_probe": "Additional control points",
        "motion_probe": "Test movement width",
        "radius_probe": "Adjust movement width",
        "weight_probe": "Adjust red-area weights",
        "refine_probe": "Refine red-area weights",
    }[purpose]
    parts = []
    if progress["round_index"]:
        parts.append(f"Round {progress['round_index']}")
    parts.append(phase)
    weights = progress["red_weights"]
    title = " · ".join(parts)
    areas = sorted((int(key[1:]), value) for key, value in weights.items())
    text = ", ".join(f"{area_label(index)} ×{value:g}" for index, value in areas)
    if progress.get("retained_settings"):
        retained = f"Retained fit · {progress['retained_label']}"
        return f"{title}\n{retained}" + (f" · weights {text}" if text else "")
    if any(value != 1 for value in weights.values()) or purpose in ("weight_probe", "refine_probe"):
        return f"{title} · {text}"
    return title


def adaptive_phase(progress):
    if progress.get("iterative"):
        return _iterative_phase(progress)
    purpose = progress["purpose"]
    label = str(purpose).replace("_", " ")
    if not progress.get("search"):
        return label
    phase = COMPARISONS.get(purpose) or {
        "warm": "Initial marked-area fit", "continue": "Continue retained fit",
    }.get(purpose, label)
    weight = progress.get("red_weight", 1.0)
    if weight != 1.0:
        phase += f" · red weight ×{weight:g}"
    return phase


def progress_description(progress):
    phase = adaptive_phase(progress)
    note = progress.get("strategy_note")
    return f"{phase}. {note}" if note else phase + "."


def show_search_step(layout, action):
    if not action.get("iterative"):
        return
    phase = adaptive_phase(action)
    note = action.get("strategy_note")
    text = QLabel(phase + ("\n" + note if note else ""))
    text.setObjectName("adaptiveSearchStep")
    text.setTextFormat(Qt.TextFormat.PlainText)
    text.setWordWrap(True)
    layout.addWidget(text)
    rows = action.get("area_diagnosis")
    if rows:
        from diffeoforge.desktop.info_disclosure import InfoDisclosure

        summary = QLabel(" · ".join(f"{r['area']} {r['status'].lower()}" for r in rows))
        summary.setObjectName("adaptiveAreaSummary")
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        layout.addWidget(summary)
        detail = QLabel("\n\n".join(row["text"] for row in rows))
        detail.setTextFormat(Qt.TextFormat.PlainText)
        detail.setObjectName("adaptiveAreaDetails")
        detail.setWordWrap(True)
        detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(InfoDisclosure("Retained fit by area", detail))


class CorrectionTime(QWidget):
    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.limit = QCheckBox("Limit correction time")
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 7 * 24 * 60)
        self.minutes.setSuffix(" min")
        self.minutes.setAccessibleName("Time limit in minutes")
        self.minutes.setValue(120)
        note = QLabel()
        note.setWordWrap(True)
        layout.addWidget(self.limit)
        layout.addWidget(self.minutes)
        layout.addWidget(note, 1)

        def explain(enabled):
            self.minutes.setVisible(enabled)
            note.setText("Includes preparation and checks" if enabled
                         else "Iteration limit only")

        self.limit.toggled.connect(explain)
        explain(False)

    def request(self, goal):
        """Only attach a chosen time to a copy of the outgoing preparation request."""
        if not self.limit.isChecked():
            return goal
        return dict(goal, wall_seconds=self.minutes.value() * 60)


def describe_limit(seconds):
    if seconds is None:
        return "No time limit."
    duration = f"{seconds / 60:g} min" if seconds % 3600 else f"{seconds / 3600:g} h"
    return f"{duration} deadline includes preparation and checks."
