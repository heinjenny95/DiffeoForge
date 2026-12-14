"""Time choices for new corrections and read-only adaptive progress."""

from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QSpinBox, QWidget

COMPARISONS = {
    "baseline_probe": "Starting control points",
    "cp_probe": "Additional control points",
    "motion_probe": "Narrower movement kernel",
    "radius_probe": "Adjust movement width",
    "weight_probe": "Increase weight on red areas",
    "refine_probe": "Compare red-area weights",
}


def adaptive_phase(progress):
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
