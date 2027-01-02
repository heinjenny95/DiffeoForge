"""Select the stopping rule and budget for a successor to a completed atlas."""

from math import isfinite

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from diffeoforge.desktop.atlas_review_controls import (
    DEFAULT_STABILITY_UNLIMITED,
    add_deformetrica_tolerances,
    add_joint_rules,
)
from diffeoforge.desktop.atlas_stop_text import (
    OLDER_SEARCH_ADVICE,
    RULE_DETAILS,
    STABILITY_CHECK,
    reason_label,
)
from diffeoforge.reference_atlas_stop import (
    DEFAULT_GRADIENT_TOLERANCE,
    DEFORMETRICA_CONVERGENCE,
    GRADIENT_CONVERGENCE,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    MORPHOSPACE_STABILITY_UNLIMITED,
    OPTIMIZER_CONVERGENCE,
    UNLIMITED_CHOICES,
    independent,
    independent_policy,
)


class AtlasContinuationDialog(QDialog):
    def __init__(self, source, parent=None, *, source_policy=None):
        super().__init__(parent)
        self.source = source
        self.source_policy = source_policy
        self.setWindowTitle("Continue from this atlas checkpoint")
        self.setMinimumWidth(470)
        layout = QVBoxLayout(self)
        previous_mode = source.source_mode
        if source_policy is not None and previous_mode == OPTIMIZER_CONVERGENCE:
            previous_mode = GRADIENT_CONVERGENCE
        reason = reason_label(source.source_reason, previous_mode)
        previous_limit = source.source_maximum_iterations
        summary = QLabel(
            f"{reason} at accepted iteration {source.checkpoint_iteration}."
            + (f" Previous iteration limit {previous_limit}." if previous_limit else "")
        )
        summary.setWordWrap(True)
        if source.source_reason == "line_search_exhausted":
            summary.setObjectName("statusWarning")
            summary.setText(
                summary.text()
                + " Continuing from this checkpoint can repeat the failed search. "
                + OLDER_SEARCH_ADVICE
            )
        layout.addWidget(summary)

        form = QFormLayout()
        self.rule = QComboBox()
        if source_policy is not None:
            add_joint_rules(self.rule)
        else:
            self.rule.addItem("Optimizer convergence", OPTIMIZER_CONVERGENCE)
            self.rule.addItem("Run to iteration number", ITERATION_TARGET)
            self.rule.addItem("Morphospace stability (Recommended)", MORPHOSPACE_STABILITY)
        self.rule.setCurrentIndex(self.rule.findData(previous_mode))
        form.addRow("Stopping rule", self.rule)
        self.tolerance = QComboBox()
        self.tolerance.setEditable(True)
        previous = source.source_tolerance
        if source_policy is None:
            self.tolerance.addItems(["1e-6", "1e-4"])
        else:
            previous = (source_policy.get("tolerance", previous)
                        if previous_mode == GRADIENT_CONVERGENCE else DEFAULT_GRADIENT_TOLERANCE)
            self.tolerance.addItem(str(DEFAULT_GRADIENT_TOLERANCE))
        self.tolerance.setCurrentText(str(previous))
        self.tolerance_label = QLabel(
            "Gradient tolerance" if source_policy is not None else "Optimizer tolerance"
        )
        form.addRow(self.tolerance_label, self.tolerance)
        self.deformetrica = QComboBox()
        add_deformetrica_tolerances(self.deformetrica)
        if previous_mode == DEFORMETRICA_CONVERGENCE:
            self.deformetrica.setCurrentIndex(
                self.deformetrica.findData(source_policy["tolerance"])
            )
        self.deformetrica_label = QLabel("Deformetrica tolerance")
        form.addRow(self.deformetrica_label, self.deformetrica)
        default_limit = previous_limit
        if default_limit is None or default_limit <= source.checkpoint_iteration:
            default_limit = source.checkpoint_iteration + 300
        self.limit = QLineEdit(str(default_limit))
        self.limit_label = QLabel("New total iteration limit")
        form.addRow(self.limit_label, self.limit)
        self.unlimited = QCheckBox("No joint iteration limit")
        self._uncapped = {MORPHOSPACE_STABILITY} if DEFAULT_STABILITY_UNLIMITED else set()
        if previous_limit is None:
            self._uncapped.add(previous_mode)
        else:
            self._uncapped.discard(previous_mode)
        form.addRow(self.unlimited)
        layout.addLayout(form)

        self.detail = QLabel()
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.review = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.review.setText("Review continuation")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.rule.currentIndexChanged.connect(self._update)
        self.tolerance.currentTextChanged.connect(self._update)
        self.deformetrica.currentIndexChanged.connect(self._update)
        self.limit.textChanged.connect(self._update)
        self.unlimited.toggled.connect(self._set_unlimited)
        self._update()

    def _can_uncap(self, mode):
        return mode == MORPHOSPACE_STABILITY or (
            self.source_policy is not None and mode in UNLIMITED_CHOICES
        )

    def _set_unlimited(self, checked):
        mode = self.rule.currentData()
        if checked and self._can_uncap(mode):
            self._uncapped.add(mode)
        else:
            self._uncapped.discard(mode)
        self._update()

    def options(self):
        mode = self.rule.currentData()
        unlimited = self._can_uncap(mode) and mode in self._uncapped
        if self.source_policy is not None:
            limit = None if unlimited else int(self.limit.text())
            if limit is not None and limit <= self.source.checkpoint_iteration:
                raise ValueError("Enter a total iteration limit above the saved checkpoint.")
            tolerance = None
            if mode == DEFORMETRICA_CONVERGENCE:
                tolerance = self.deformetrica.currentData()
            elif mode == GRADIENT_CONVERGENCE:
                tolerance = float(self.tolerance.currentText())
            return {
                "iteration_limit": limit,
                "joint_policy": independent_policy(
                    mode, tolerance=tolerance, unlimited_iterations=unlimited,
                    monitor=self.source_policy.get("monitor", True),
                ),
            }
        if unlimited:
            return {"quality_stop": MORPHOSPACE_STABILITY_UNLIMITED}
        limit = int(self.limit.text())
        extra = limit - self.source.checkpoint_iteration
        if extra <= 0:
            raise ValueError("Enter a total iteration limit above the saved checkpoint.")
        if mode == ITERATION_TARGET:
            return {"iteration_limit": limit}
        if mode == MORPHOSPACE_STABILITY:
            return {"quality_stop": MORPHOSPACE_STABILITY, "quality_iterations": extra}
        tolerance = float(self.tolerance.currentText())
        if not isfinite(tolerance) or tolerance <= 0:
            raise ValueError("Enter a positive, finite optimizer tolerance.")
        return {"optimizer_tolerance": tolerance, "iteration_limit": limit}

    def _update(self):
        mode = self.rule.currentData()
        native = mode in (OPTIMIZER_CONVERGENCE, GRADIENT_CONVERGENCE)
        quality = self.rule.currentData() == MORPHOSPACE_STABILITY
        self.tolerance.setVisible(native)
        self.tolerance_label.setVisible(native)
        self.deformetrica.setVisible(mode == DEFORMETRICA_CONVERGENCE)
        self.deformetrica_label.setVisible(mode == DEFORMETRICA_CONVERGENCE)
        self.unlimited.setVisible(self._can_uncap(mode))
        with QSignalBlocker(self.unlimited):
            self.unlimited.setChecked(self._can_uncap(mode) and mode in self._uncapped)
        capped = not self.unlimited.isChecked()
        self.limit.setEnabled(capped)
        self.limit_label.setEnabled(capped)
        self.limit.setVisible(capped)
        self.limit_label.setVisible(capped)
        try:
            options = self.options()
        except (ValueError, OverflowError):
            self.review.setEnabled(False)
            needed = []
            if capped:
                needed.append(f"a whole-number limit above {self.source.checkpoint_iteration}")
            if native:
                needed.append("a positive, finite tolerance")
            self.detail.setText("Enter " + " and ".join(needed) + ".")
            return
        self.review.setEnabled(True)
        budget = (f"Up to {int(self.limit.text()) - self.source.checkpoint_iteration} more "
                  "joint iterations. " if capped else "No joint iteration limit. ")
        if self.source_policy is not None:
            detail = STABILITY_CHECK if quality else RULE_DETAILS[mode]
            if not independent(self.source_policy):
                detail += " First hits before monitoring began are unknown."
        elif native:
            detail = (
                f"Source tolerance {self.source.source_tolerance:g}. The optimizer can stop "
                "as soon as the selected tolerance is met, even with a higher iteration limit."
            )
        elif quality:
            detail = STABILITY_CHECK + " Earlier verified measurements count towards both windows."
            if capped and options["quality_iterations"] < 400:
                detail += (
                    " Without saved measurements this budget ends before the first full comparison"
                    " over both windows."
                )
        else:
            detail = (
                "Continue to the chosen iteration even if an objective or morphospace "
                "threshold is met earlier. Cancellation or a technical stop can end the run."
            )
        self.detail.setText(budget + detail)
