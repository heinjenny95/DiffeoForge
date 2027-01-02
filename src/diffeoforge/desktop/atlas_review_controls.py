"""Compact native controls for choosing an atlas start and stopping rule."""

from math import isfinite

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from diffeoforge.desktop.atlas_stop_text import RULE_LABELS
from diffeoforge.reference_atlas_stop import (
    DEFAULT_GRADIENT_TOLERANCE,
    DEFAULT_JOINT_MODE,
    DEFORMETRICA_CONVERGENCE,
    DEFORMETRICA_TOLERANCE,
    DIFFEOFORGE_TOLERANCE,
    GRADIENT_CONVERGENCE,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    MORPHOSPACE_STABILITY_UNLIMITED,
    NATIVE_PRESETS,
    OPTIMIZER_CONVERGENCE,
    UNLIMITED_CHOICES,
    base_mode,
    independent_policy,
    stop_policy,
)

DEFAULT_STABILITY_UNLIMITED = independent_policy(MORPHOSPACE_STABILITY).get(
    "unlimited_iterations", False,
)


def add_joint_rules(combo):
    for mode, name in RULE_LABELS.items():
        combo.addItem(name + (" (Recommended)" if mode == MORPHOSPACE_STABILITY else ""), mode)


def add_deformetrica_tolerances(combo):
    combo.addItem("10⁻⁴ · Deformetrica 4.3 default", 1e-4)
    combo.addItem("10⁻⁶ · Stricter tolerance", 1e-6)


def gradient_value(text):
    try:
        value = float(text)
    except ValueError:
        return None
    return value if isfinite(value) and value > 0 else None


class AtlasStartButtons(QWidget):
    """Keep the saved choice and both visible buttons in sync."""

    def __init__(self, selection: QComboBox) -> None:
        super().__init__()
        self.selection = selection
        selection.setParent(self)
        selection.hide()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.group = QButtonGroup(self)
        for direct in (True, False):
            index = selection.findData(direct)
            button = QPushButton(selection.itemText(index))
            button.setObjectName("choiceSegment")
            button.setCheckable(True)
            self.group.addButton(button, index)
            layout.addWidget(button)
        layout.addStretch()
        self.group.idClicked.connect(selection.setCurrentIndex)
        selection.currentIndexChanged.connect(self.sync)
        self.sync()

    def sync(self) -> None:
        self.group.button(self.selection.currentIndex()).setChecked(True)
        self.setEnabled(self.selection.isEnabledTo(self))


class AtlasStopFields(QWidget):
    """Project-backed policy, expressed as a rule and its applicable options."""

    tolerance_changed = Signal()

    def __init__(self, selection: QComboBox) -> None:
        super().__init__()
        self.independent = False
        self.selection = selection
        selection.setParent(self)
        selection.hide()
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.kind = QComboBox()
        self.kind.setAccessibleName("Stopping rule")
        self.form.addRow("Rule", self.kind)
        self.tolerance = QComboBox()
        self.tolerance_label = QLabel()
        self.form.addRow(self.tolerance_label, self.tolerance)
        self.gradient = QLineEdit()
        self.gradient.setAccessibleName("Gradient tolerance")
        self.gradient.setPlaceholderText("Enter a positive number")
        self.form.addRow("Gradient tolerance", self.gradient)
        quality = stop_policy(MORPHOSPACE_STABILITY)
        self.quality_values = []
        for caption, value in (
            ("Cohort change", f"< {quality['cohort_threshold_percent']:g}%"),
            ("Change in every specimen", f"< {quality['specimen_threshold_percent']:g}%"),
            (
                "Required windows",
                f"{quality['window_iterations']} and {quality['long_window_iterations']}"
                " iterations",
            ),
        ):
            field = QLabel(value)
            field.setTextFormat(Qt.TextFormat.PlainText)
            self.form.addRow(caption, field)
            self.quality_values.append(field)
        self.limit_value = QLabel()
        self.form.addRow("Reviewed joint iteration limit", self.limit_value)
        self.unlimited = QCheckBox("No joint iteration limit")
        self.form.addRow(self.unlimited)
        self.kind.currentIndexChanged.connect(self.apply)
        self.tolerance.currentIndexChanged.connect(self.apply)
        self.gradient.textChanged.connect(self.tolerance_changed)
        self.unlimited.toggled.connect(self._set_unlimited)
        selection.currentIndexChanged.connect(self.sync)
        self.configure(None)

    def configure(self, review) -> None:
        """Bind saved rules by name, including historical presets on older profiles."""
        self.independent = bool(review and review.atlas_independent)
        selected = review.atlas_stop_mode if review else None
        with (QSignalBlocker(self.kind), QSignalBlocker(self.tolerance),
              QSignalBlocker(self.unlimited), QSignalBlocker(self.gradient),
              QSignalBlocker(self.selection)):
            self.selection.clear()
            self.kind.clear()
            self.tolerance.clear()
            # Keep the safety cap independent for each rule. In particular switching
            # away from the open-ended default must not uncap a convergence test.
            self._uncapped = {MORPHOSPACE_STABILITY} if DEFAULT_STABILITY_UNLIMITED else set()
            self._choices = UNLIMITED_CHOICES if self.independent else {
                MORPHOSPACE_STABILITY: MORPHOSPACE_STABILITY_UNLIMITED,
            }
            if self.independent:
                add_joint_rules(self.kind)
                add_joint_rules(self.selection)
                add_deformetrica_tolerances(self.tolerance)
                initial = DEFAULT_JOINT_MODE
                if initial == MORPHOSPACE_STABILITY and DEFAULT_STABILITY_UNLIMITED:
                    initial = MORPHOSPACE_STABILITY_UNLIMITED
                label = "Deformetrica tolerance"
                gradient = DEFAULT_GRADIENT_TOLERANCE
                if base_mode(selected) == DEFORMETRICA_CONVERGENCE:
                    self.tolerance.setCurrentIndex(
                        self.tolerance.findData(review.atlas_joint_tolerance)
                    )
                elif base_mode(selected) == GRADIENT_CONVERGENCE:
                    gradient = review.atlas_joint_tolerance
                self.gradient.setText(str(gradient))
            else:
                self.kind.addItem("Optimizer convergence", DIFFEOFORGE_TOLERANCE)
                self.kind.addItem("Morphospace stability (Recommended)", MORPHOSPACE_STABILITY)
                self.kind.addItem("Iteration limit", ITERATION_TARGET)
                label = "Optimizer tolerance"
                self.tolerance.addItem("10⁻⁶ · Stricter tolerance", DIFFEOFORGE_TOLERANCE)
                self.tolerance.addItem("10⁻⁴ · Deformetrica 4.3 default", DEFORMETRICA_TOLERANCE)
                initial = DIFFEOFORGE_TOLERANCE
                if review and review.atlas_project_tolerance not in NATIVE_PRESETS.values():
                    initial = OPTIMIZER_CONVERGENCE
                    self.tolerance.addItem(
                        f"{review.atlas_project_tolerance} · Project setting", initial,
                    )
                for index in range(self.tolerance.count()):
                    self.selection.addItem(
                        self.tolerance.itemText(index), self.tolerance.itemData(index),
                    )
                self.selection.addItem("Morphospace stability", MORPHOSPACE_STABILITY)
                self.selection.addItem("Run to iteration limit", ITERATION_TARGET)
            self.tolerance_label.setText(label)
            self.tolerance.setAccessibleName(label)
            for mode, choice in self._choices.items():
                self.selection.addItem(f"{RULE_LABELS[mode]} · no iteration limit", choice)
            self.selection.setCurrentIndex(self.selection.findData(selected or initial))
        self.sync()

    def joint_tolerance(self):
        mode = base_mode(self.selection.currentData())
        if mode == GRADIENT_CONVERGENCE:
            return gradient_value(self.gradient.text())
        if mode == DEFORMETRICA_CONVERGENCE:
            return self.tolerance.currentData()
        return None

    def valid(self):
        return base_mode(self.selection.currentData()) not in (
            GRADIENT_CONVERGENCE, DEFORMETRICA_CONVERGENCE,
        ) or self.joint_tolerance() is not None

    def _set_unlimited(self, checked: bool) -> None:
        mode = self.kind.currentData()
        if mode in self._choices:
            if checked:
                self._uncapped.add(mode)
            else:
                self._uncapped.discard(mode)
            self.apply()

    def apply(self) -> None:
        mode = self.kind.currentData()
        if mode == DIFFEOFORGE_TOLERANCE:
            mode = self.tolerance.currentData()
        choice = self._choices[mode] if mode in self._uncapped else mode
        index = self.selection.findData(choice)
        if index >= 0:
            self.selection.setCurrentIndex(index)
        if self.independent and mode == DEFORMETRICA_CONVERGENCE:
            self.tolerance_changed.emit()

    def set_limit(self, limit: int | None) -> None:
        self.limit_value.setText(f"{limit:,}" if limit is not None else "")

    def sync(self) -> None:
        choice = self.selection.currentData()
        mode = base_mode(choice)
        quality = mode == MORPHOSPACE_STABILITY
        unlimited = mode != choice
        native = mode in (*NATIVE_PRESETS, OPTIMIZER_CONVERGENCE)
        with (
            QSignalBlocker(self.kind),
            QSignalBlocker(self.tolerance),
            QSignalBlocker(self.unlimited),
        ):
            kind = DIFFEOFORGE_TOLERANCE if native else mode
            self.kind.setCurrentIndex(self.kind.findData(kind))
            if native:
                self.tolerance.setCurrentIndex(self.tolerance.findData(mode))
            if unlimited:
                self._uncapped.add(mode)
            else:
                self._uncapped.discard(mode)
            self.unlimited.setChecked(unlimited)
            self.form.setRowVisible(self.tolerance, native or mode == DEFORMETRICA_CONVERGENCE)
            self.form.setRowVisible(self.gradient, mode == GRADIENT_CONVERGENCE)
            self.form.setRowVisible(self.unlimited, mode in self._choices)
            for field in self.quality_values:
                self.form.setRowVisible(field, quality)
            self.form.setRowVisible(
                self.limit_value,
                bool(self.limit_value.text()) and not unlimited,
            )
        self.setEnabled(self.selection.isEnabledTo(self))
