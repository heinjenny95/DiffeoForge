"""Compact native controls for choosing an atlas start and stopping rule."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from diffeoforge.reference_atlas_stop import (
    DEFORMETRICA_TOLERANCE,
    DIFFEOFORGE_TOLERANCE,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    MORPHOSPACE_STABILITY_UNLIMITED,
    OPTIMIZER_CONVERGENCE,
    stop_policy,
)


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

    def __init__(self, selection: QComboBox) -> None:
        super().__init__()
        self.selection = selection
        selection.setParent(self)
        selection.hide()
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.kind = QComboBox()
        self.kind.setAccessibleName("Stopping rule")
        self.kind.addItem("Optimizer convergence", DIFFEOFORGE_TOLERANCE)
        self.kind.addItem("Morphospace stability", MORPHOSPACE_STABILITY)
        self.kind.addItem("Iteration limit", ITERATION_TARGET)
        self.form.addRow("Rule", self.kind)
        self.tolerance = QComboBox()
        self.tolerance.setAccessibleName("Objective-change tolerance")
        self.form.addRow("Objective-change tolerance", self.tolerance)
        quality = stop_policy(MORPHOSPACE_STABILITY)
        self.quality_values = []
        for caption, value in (
            ("Cohort change", f"< {quality['cohort_threshold_percent']:g}%"),
            ("Change in every specimen", f"< {quality['specimen_threshold_percent']:g}%"),
            (
                "Comparison windows",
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
        self.unlimited.toggled.connect(self.apply)
        selection.currentIndexChanged.connect(self.sync)
        self.sync()

    def apply(self) -> None:
        mode = self.kind.currentData()
        if mode == DIFFEOFORGE_TOLERANCE:
            mode = self.tolerance.currentData()
        elif mode == MORPHOSPACE_STABILITY and self.unlimited.isChecked():
            mode = MORPHOSPACE_STABILITY_UNLIMITED
        index = self.selection.findData(mode)
        if index >= 0:
            self.selection.setCurrentIndex(index)

    def set_limit(self, limit: int | None) -> None:
        self.limit_value.setText(f"{limit:,}" if limit is not None else "")

    def sync(self) -> None:
        mode = self.selection.currentData()
        quality = mode in (MORPHOSPACE_STABILITY, MORPHOSPACE_STABILITY_UNLIMITED)
        native = mode not in (
            MORPHOSPACE_STABILITY,
            MORPHOSPACE_STABILITY_UNLIMITED,
            ITERATION_TARGET,
        )
        with (
            QSignalBlocker(self.kind),
            QSignalBlocker(self.tolerance),
            QSignalBlocker(self.unlimited),
        ):
            self.kind.setCurrentIndex(0 if native else 1 if quality else 2)
            previous = self.tolerance.currentData()
            self.tolerance.clear()
            self.tolerance.addItem("10⁻⁶ · DiffeoForge default", DIFFEOFORGE_TOLERANCE)
            self.tolerance.addItem("10⁻⁴ · Deformetrica default", DEFORMETRICA_TOLERANCE)
            custom = self.selection.findData(OPTIMIZER_CONVERGENCE)
            if custom >= 0:
                self.tolerance.addItem(self.selection.itemText(custom), OPTIMIZER_CONVERGENCE)
            self.tolerance.setCurrentIndex(
                max(0, self.tolerance.findData(mode if native else previous))
            )
            if quality:
                self.unlimited.setChecked(mode == MORPHOSPACE_STABILITY_UNLIMITED)
            self.form.setRowVisible(self.tolerance, native)
            self.form.setRowVisible(self.unlimited, quality)
            for field in self.quality_values:
                self.form.setRowVisible(field, quality)
            self.form.setRowVisible(
                self.limit_value,
                bool(self.limit_value.text()) and mode != MORPHOSPACE_STABILITY_UNLIMITED,
            )
        self.setEnabled(self.selection.isEnabledTo(self))
