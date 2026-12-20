"""An explicit, cancellable comparison before changing a shared pilot setting."""

from copy import deepcopy
from math import isfinite
from threading import Event

from PySide6.QtCore import QElapsedTimer, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.desktop.notifications import notify
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.desktop.reference_calibration_dialog import (
    _FullscreenPilotDialog,
    _set_action_emphasis,
)


def _label(text="", role=""):
    widget = QLabel(objectName=role)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    widget.setText(text)
    return widget


def _measured(value):
    return type(value) in (float, int) and isfinite(value) and value >= 0


def _distance(value):
    return f"{value:.4g}%" if _measured(value) else "—"


def _run(plan, cancel, progress):
    from diffeoforge.pilot_cohort_screen import run

    return run(plan, cancel=cancel, progress=progress)


class CohortDialog(_FullscreenPilotDialog):
    """The owner keeps its current settings until a separate, explicit decision."""

    progress = Signal(object, object)

    def __init__(self, parent, plan):
        super().__init__(parent)
        self.setWindowTitle("Compare shared settings")
        self.resize(1040, 545)
        self.plan = deepcopy(plan)
        self.operation = None
        self.decision = None
        self._manual = False
        self._recommended = False
        self._compare_remaining = False
        self._rows = None
        self.loader = PreviewMeshLoader(self)
        self.loader.loaded.connect(self._loaded)
        self.loader.failed.connect(self._failed)
        self.progress.connect(self._progress)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)

        layout = QVBoxLayout(self)
        heading = QHBoxLayout()
        heading.addWidget(_label(plan["change"], "sectionTitle"), 1)
        heading.addWidget(self.full_screen_button)
        layout.addLayout(heading)
        self.effort = _label(
            f"{len(plan['targets'])} specimens · up to {plan['steps']} iterations per setting "
            f"per specimen · {plan['total']} total"
        )
        layout.addWidget(self.effort)
        line = QHBoxLayout()
        self.status = _label()
        line.addWidget(self.status, 1)
        self.elapsed = QLabel()
        line.addWidget(self.elapsed)
        layout.addLayout(line)
        self.bar = QProgressBar()
        self.bar.setAccessibleName("Shared settings comparison progress")
        self.bar.hide()
        layout.addWidget(self.bar)

        self.table = QTableWidget(len(plan["targets"]), 7)
        self.table.setAccessibleName("Distance from the original surface by specimen")
        self.table.setHorizontalHeaderLabels(
            ("Specimen", "Approved", "Current", "Proposed", "Saved areas", "Checks", "Outcome")
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setStyleSheet("QTableWidget::item { padding: 0 8px; }")
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(39)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(90)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        layout.addWidget(_label(
            "Whole-surface P95 as % of the original diagonal. Lower is closer. "
            "Approved shows the individual fit.", "muted"))
        self.detail = _label()
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.detail)
        self.table.currentCellChanged.connect(self._details)
        preview = plan.get("summary")
        self._display(preview["rows"] if preview else [])
        self.table.setCurrentCell(plan["targets"].index(plan["target"]), 0)

        self.next_label = "Use proposed settings" if plan["adopt"] else "Prepare full fit"
        checked = plan["checked"]
        self.consequence = (
            f"Changing settings would reopen {checked} shared "
            f"{'check' if checked == 1 else 'checks'}. Your individual approvals stay saved."
            if plan["adopt"] and checked else
            "The comparison does not grant anatomical approval."
        )
        layout.addWidget(_label(self.consequence))
        self.override = QPushButton(self.next_label + " anyway")
        self.override.clicked.connect(self._override)
        self.advanced = InfoDisclosure("Manual choice", self.override)
        self.advanced.hide()
        layout.addWidget(self.advanced)
        footer = QHBoxLayout()
        self.cancel_run = QPushButton("Cancel safely")
        self.cancel_run.clicked.connect(self._cancel)
        self.cancel_run.hide()
        footer.addWidget(self.cancel_run)
        self.inspect = QPushButton("Inspect pilot fit")
        self.inspect.setToolTip(plan["target"])
        self.inspect.clicked.connect(lambda: self._choose("inspect"))
        footer.addWidget(self.inspect)
        footer.addStretch()
        self.back = QPushButton("Keep current settings")
        self.back.clicked.connect(self.reject)
        footer.addWidget(self.back)
        self.primary = QPushButton(objectName="primary")
        self.primary.clicked.connect(self._dispatch)
        footer.addWidget(self.primary)
        layout.addLayout(footer)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        if preview and preview.get("paused"):
            self.status.setText(preview["message"])
            self._compare_remaining = True
            self.primary.setText("Compare remaining specimens")
            _set_action_emphasis(self.back, True)
            _set_action_emphasis(self.primary, False)
        elif preview and plan["ready"]:
            # Saved receipts are a display shortcut only. Verification enables decisions.
            self.effort.setText(f"Saved comparison · {self.effort.text()} · no new fits")
            self.status.setText(preview["message"])
            self.primary.setText(
                "Verify for model change" if plan["adopt"] else "Verify for full fit")
            positive = (preview["recommend"] is True and preview["conflict"] is False
                        and self._complete(preview))
            _set_action_emphasis(self.back, not positive)
            _set_action_emphasis(self.primary, positive)
        elif plan["ready"]:
            self.status.setText("Saved comparison available. Verification starts no fits.")
            self.primary.setText("Verify saved comparison")
        elif plan["remaining"] < 2 * len(plan["targets"]):
            self._resume(f"{plan['remaining']} short fits left.")
        else:
            self.status.setText("Test both settings on every specimen before changing the model.")
            self.primary.setText("Run comparison")

    def _complete(self, result):
        return (result["complete"] is True and len(result["rows"]) == len(self._rows)
                and set(self._rows) == set(self.plan["targets"])
                and all(row.get("status") != "Incomplete"
                        and all(_measured(row.get(k)) for k in ("approved", "current", "trial"))
                        for row in self._rows.values()))

    def _display(self, rows):
        latest = {r["target"]: r for r in rows}
        if self._rows == latest:
            return
        self._rows = deepcopy(latest)
        for i, name in enumerate(self.plan["targets"]):
            row = self._rows.get(name, {})
            values = [name, *(_distance(row.get(k)) for k in ("approved", "current", "trial")),
                      row.get("marked"), row.get("qc"), row.get("status", "Pending")]
            for j, value in enumerate(values):
                item = QTableWidgetItem(value or "—")
                item.setToolTip(name if not j else row.get("detail", ""))
                if j:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(i, j, item)
        self._details()

    def _details(self):
        index = self.table.currentRow()
        if index >= 0:
            name = self.plan["targets"][index]
            note = self._rows.get(name, {}).get("detail")
            self.detail.setText(f"{name} · {note}" if note else name)

    def _tick(self):
        seconds = self.clock.elapsed() // 1000
        self.elapsed.setText(f"Elapsed  {seconds // 60:02d}:{seconds % 60:02d}")

    def _dispatch(self):
        if self.operation is not None or not self.primary.isEnabled():
            return
        if self._recommended:
            self._choose("proceed")
            return
        cancel = self.operation = Event()
        self.status.setText("Verifying saved results…" if self.plan["ready"] else
                            "Checking saved results and starting the comparison…")
        self.clock.start()
        self._tick()
        self.timer.start()
        self.bar.setRange(0, 0)
        self.bar.show()
        self.primary.setEnabled(False)
        self.primary.hide()
        self.inspect.hide()
        self.back.setEnabled(False)
        self.cancel_run.setEnabled(True)
        self.cancel_run.show()
        publish, plan = self.progress.emit, self.plan
        if self._compare_remaining:
            plan = dict(plan, finish_all=True)
        self.loader.request_operation(
            cancel, lambda: _run(plan, cancel, lambda data: publish(cancel, data))
        )

    def _progress(self, token, update):
        if self.operation is not token or token.is_set():
            return
        self.status.setText(update["message"])
        if update["done"]:
            self.bar.setRange(0, update["total"])
            self.bar.setValue(update["done"])
            self.bar.setFormat("%v of %m short fits checked")
        if len(update["rows"]) >= len(self._rows):
            self._display(update["rows"])

    def _cancel(self):
        if self.operation is not None:
            self.operation.set()
            self.cancel_run.setEnabled(False)
            self.status.setText("Stopping safely. No further fit will start.")

    def _idle(self):
        self.operation = None
        self.timer.stop()
        self.bar.hide()
        self.cancel_run.hide()
        self.inspect.show()
        self.back.setEnabled(True)

    def _resume(self, reason="Stopped."):
        self.status.setText(f"{reason} Resume to verify and reuse completed fits.")
        self.primary.setText("Resume comparison")
        _set_action_emphasis(self.primary, True)
        _set_action_emphasis(self.back, False)
        self.primary.setEnabled(True)
        self.primary.show()

    def _failed(self, token, message):
        if self.operation is token:
            self._idle()
            self.status.setText(message)
            _set_action_emphasis(self.back, True)
            if not token.is_set() and not self.plan["ready"]:
                notify(self, "Shared settings need attention", "Review the comparison.",
                       warning=True)

    def _loaded(self, token, result):
        if self.operation is not token:
            return
        self._idle()
        if token.is_set() or result["stopped"]:
            if self.plan["ready"]:
                self.status.setText("Verification stopped. Your settings are unchanged.")
                self.primary.setEnabled(True)
                self.primary.show()
            else:
                self._display(result["rows"])
                self._resume()
            return
        self._display(result["rows"])
        self.status.setText(result["message"])
        if result.get("paused"):
            # A conflict stops the remaining checks unless the researcher continues.
            self._compare_remaining = True
            _set_action_emphasis(self.back, True)
            _set_action_emphasis(self.primary, False)
            self.primary.setText("Compare remaining specimens")
            self.primary.setEnabled(True)
            self.primary.show()
            if not self.plan["ready"]:
                notify(self, "Shared settings comparison paused", "Review the results so far.")
            return
        complete = self._complete(result)
        if result["complete"] and not complete:
            self.status.setText("Some results are missing or mismatched. Keep current settings.")
        self._recommended = (complete and not self._compare_remaining
                             and result["recommend"] is True and result["conflict"] is False)
        self._manual = complete and not self._recommended
        self.advanced.setVisible(self._manual)
        _set_action_emphasis(self.back, not self._recommended)
        if self._recommended:
            _set_action_emphasis(self.primary, True)
            self.primary.setText(self.next_label)
            self.primary.setEnabled(True)
            self.primary.show()
        if not self.plan["ready"]:
            notify(self, "Shared settings compared", "Review the specimen results.")

    def _override(self):
        if (not self._manual or self.operation is not None
                or not self.advanced.toggle_button.isChecked()):
            return
        answer = QMessageBox.warning(
            self, self.next_label + "?",
            "The comparison does not support a change for the whole group. "
            f"{self.consequence}\n\n{self.next_label} anyway?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._choose("proceed")

    def _choose(self, action):
        if self.operation is None:
            self.decision = action
            self.accept()

    def done(self, result):
        if self.operation is None:
            super().done(result)

    def closeEvent(self, event):
        if self.operation is not None:
            event.ignore()
        else:
            super().closeEvent(event)


def _available(window):
    return (getattr(window, "_projection_page", None) is None
            and getattr(window, "_worker", None) is None
            and not any(getattr(window, name, False) for name in (
                "_view_loading", "_review_saving", "_restoring_search", "_view_closed")))


def open_cohort(window, plan, proceed, inspect):
    """Restore the pilot before opening a review or preparing the chosen candidate."""
    if not _available(window):
        return
    snapshot = getattr(window, "snapshot", None)
    dialog = CohortDialog(window, plan)
    window._projection_page = dialog
    try:
        accepted = dialog.exec() == dialog.DialogCode.Accepted
    finally:
        window._projection_page = None
        dialog.deleteLater()
    if (accepted and dialog.plan == plan and getattr(window, "snapshot", None) is snapshot
            and _available(window)):
        if dialog.decision == "proceed":
            proceed()
        elif dialog.decision == "inspect":
            inspect()
