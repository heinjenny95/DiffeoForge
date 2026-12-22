"""Time choices for new corrections and read-only adaptive progress."""

import re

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


def automatic_areas(info):
    """Use the current action's provenance, including its later control/width tests."""
    return bool(((info or {}).get("strategy") or {}).get("automatic_regions"))


def correction_label(info, action, scope, *, inherited=False):
    if inherited or automatic_areas(info):
        trial = info["strategy"].get("adaptive_fit") or {}
        areas = ((trial.get("contract") or {}).get("red_tolerances")
                 or (info.get("feedback") or {}).get("regions")
                 or (scope or {}).get("active") or action.get("red_weights"))
        label = "Standard correction · detected areas" if inherited else "Automatic"
        if areas:
            unit = "area" if len(areas) == 1 else "areas"
            label = (f"Standard correction · {len(areas)} detected {unit}" if inherited
                     else f"Automatic · {len(areas)} {unit}")
    else:
        label = ("Interactive · local fit" if local_scope(info)
                 else "Interactive · includes whole surface" if scope
                 else "Adaptive correction")
    if action.get("round_index"):
        label += f" · Round {action['round_index']}"
    return label


def _iterative_phase(progress, *, automatic=False, compact=False):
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
    title = " · ".join(parts)
    if automatic:
        title = title.replace("red-area", "area")
    if compact:
        return title
    weights = progress["red_weights"]
    areas = sorted((int(key[1:]), value) for key, value in weights.items())
    text = ", ".join(f"{index + 1 if automatic else area_label(index)} ×{value:g}"
                     for index, value in areas)
    if progress.get("retained_settings"):
        retained = f"Retained fit · {progress['retained_label']}"
        return f"{title}\n{retained}" + (f" · weights {text}" if text else "")
    if any(value != 1 for value in weights.values()) or purpose in ("weight_probe", "refine_probe"):
        return f"{title} · {text}"
    return title


def _automatic_progress(progress):
    record = getattr(progress.get("snapshot"), "attachment_comparison", None) or {}
    return bool(progress.get("inherited_detection") or automatic_areas(record.get("guided")))


def adaptive_phase(progress):
    if progress.get("iterative"):
        automatic = _automatic_progress(progress)
        return _iterative_phase(progress, compact=automatic, automatic=automatic)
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
    note = None if _automatic_progress(progress) else progress.get("strategy_note")
    return f"{phase}. {note}" if note else phase + "."


def _detected_labels(text):
    """Translate editor IDs in generated metric rows and conflict lists, never free text."""
    def label(match):
        area = ord(match[1]) - ord("A") + 1
        return f"{area} =" if match[2] else str(area)

    return re.sub(r"\b([A-Z])(?=( [0-9])| · |[,.])", label, text)


def show_search_step(layout, action, *, automatic=False):
    """Technical settings for the trial and measurements on the retained field."""
    limits = QLabel(f"{action['stage_iterations']} maximum in this stage. "
                    f"{describe_limit(action['wall_seconds'])}")
    limits.setObjectName("adaptiveLimits")
    limits.setWordWrap(True)
    layout.addWidget(limits)
    status = action.get("joint_status")
    if status:
        settings, _, errors = status.partition("\n")
        role = "Retained fit" if action.get("retained_settings") else "Current trial"
        if automatic:
            errors = _detected_labels(errors.replace("by mark", "by detected area"))
        detail = QLabel(f"{role} · {settings}" + (f"\n{errors}" if errors else ""))
        detail.setObjectName("adaptiveSettings")
        detail.setTextFormat(Qt.TextFormat.PlainText)
        detail.setWordWrap(True)
        layout.addWidget(detail)
    if not action.get("iterative"):
        return
    phase = _iterative_phase(action, automatic=automatic)
    note = action.get("strategy_note")
    if note and automatic:
        # Older plans refer to editor letters that never existed on this surface.
        # Keep the actual setting and measurements, omit ambiguous suggestions.
        if re.search(r"\b[A-Z]\b", note):
            note = None
        else:
            note = note.replace("marked surface", "detected area").replace(
                "red areas", "detected areas")
    text = QLabel(phase + ("\n" + note if note else ""))
    text.setObjectName("adaptiveSearchStep")
    text.setTextFormat(Qt.TextFormat.PlainText)
    text.setWordWrap(True)
    layout.addWidget(text)
    rows = action.get("area_diagnosis")
    if rows:
        parts = [f"{row['area']} · {row['status'].lower()}" for row in rows]
        if automatic:
            parts = [_detected_labels(part) for part in parts]
        summary = QLabel("Retained fit · " + " · ".join(parts))
        summary.setObjectName("adaptiveAreaSummary")
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        layout.addWidget(summary)
        diagnostics = "\n\n".join(row["text"] for row in rows)
        detail = QLabel(_detected_labels(diagnostics) if automatic else diagnostics)
        detail.setTextFormat(Qt.TextFormat.PlainText)
        detail.setObjectName("adaptiveAreaDetails")
        detail.setWordWrap(True)
        detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(detail)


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
