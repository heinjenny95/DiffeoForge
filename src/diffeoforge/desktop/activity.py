"""Window-scoped, signal-bound activity feedback; never invents progress or ETA."""

from __future__ import annotations

import weakref
from itertools import count

from PySide6.QtCore import QObject, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QWidget
from shiboken6 import isValid

from diffeoforge.desktop.notifications import notify
from diffeoforge.mesh_check_progress import MeshCheck

_LABELS = {
    "_ProjectWorker": "Preparing project",
    "_ResumeProjectWorker": "Opening project",
    "_QcRecalibrationWorker": "Preparing a revised calibration",
    "_PilotAtlasHandoffWorker": "Preparing the atlas starting parameters",
    "_EarlyAtlasCheckWorker": "Loading the early atlas check",
    "_EarlyAtlasDecisionWorker": "Recording the early atlas review",
    "_EarlyAtlasResumeWorker": "Preparing the reviewed atlas continuation",
    "_SavedExportWorker": "Preparing the saved atlas export",
    "_RunLookupWorker": "Finding saved runs",
    "_SetupRestoreWorker": "Restoring project setup",
    "_ExistingAlignmentVisualWorker": "Loading the existing alignment",
    "_ReviewWorker": "Checking configuration and workload",
    "_HoldoutOverlayWorker": "Measuring holdout surface differences",
    "_InputPreflightWorker": "Checking mesh inputs",
    "_TemplatePreviewWorker": "Loading template",
    "_ReferenceCalibrationOpenWorker": "Verifying saved pilot before opening",
    "_ProcrustesPreviewWorker": "Computing alignment preview",
    "_ProcrustesVisualWorker": "Loading alignment preview",
    "_ReferenceParameterWorker": "Measuring parameter starting values",
    "_ReferenceReadinessWorker": "Checking Deformetrica installation",
    "_ReferencePreparationStatusWorker": "Verifying prepared reference run",
    "_SavedReferencePreparationStatusVerificationWorker": "Verifying saved preparation",
    "_ResultReviewWorker": "Verifying atlas results",
    "_ScientificReportWorker": "Creating scientific report",
    "_PublicationBundleWorker": "Creating reproducibility bundle",
    "_PCAMetadataWorker": "Checking PCA metadata",
    "_ReferencePCADeformationWorker": "Computing PC deformation meshes",
    "_ReferenceShapeSpaceComparisonWorker": "Comparing shape-space methods",
    "_AbandonedReferenceRecoveryWorker": "Checking interrupted-run recovery",
    "_IterationExtensionWorker": "Verifying the atlas checkpoint for continuation",
    "_ArtifactWorker": "Verifying result file",
    "_ReferenceAtlasWorker": "Running Deformetrica atlas",
    "_CalibrationStageWorker": "Pilot task",
    "_PreparationWorker": "Preparing Validation Lab",
    "_ValidationWorker": "Running Validation Lab",
}


# Activity labels also cover previews, lookups, preflight and chained preparation.
# Only standalone jobs end here. Multi-step jobs announce their verified outcome.
_STANDALONE_JOBS = {
    "_ScientificReportWorker", "_PublicationBundleWorker", "_HoldoutOverlayWorker",
    "_ReferenceShapeSpaceComparisonWorker",
}
_FAILURE_ONLY = {
    "_ReferencePCADeformationWorker", "_ProjectWorker", "_QcRecalibrationWorker",
    "_PilotAtlasHandoffWorker", "_SavedExportWorker", "_IterationExtensionWorker",
    "_EarlyAtlasResumeWorker", "_AbandonedReferenceRecoveryWorker",
    "_ReviewWorker", "_ReferenceParameterWorker", "_ReferenceCalibrationOpenWorker",
    "_EarlyAtlasDecisionWorker",
}


class ActivityIndicator(QWidget):
    """Own only this window's cursor; other windows and override stacks are untouched."""

    task_finished = Signal(object)

    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner)
        self._owner = weakref.ref(owner)
        self.tasks: dict[object, str] = {}
        self._previous_cursor = None
        self._had_cursor = False
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 2, 4, 2)
        self.spinner = QProgressBar()
        self.spinner.setRange(0, 0)
        self.spinner.setTextVisible(False)
        self.spinner.setFixedSize(64, 12)
        self.spinner.setAccessibleName("Work in progress; duration unknown")
        self.mesh_progress = QProgressBar()
        self.mesh_progress.setAccessibleName("Meshes verified in this step")
        self.mesh_progress.setFixedSize(144, 12)
        self.mesh_progress.setTextVisible(False)
        self.mesh_progress.hide()
        self._checks: dict[object, MeshCheck] = {}
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        row.addWidget(self.spinner)
        row.addWidget(self.mesh_progress)
        row.addWidget(self.label, 1)
        self.hide()

    def bind_loader(self, loader: QObject, label: str) -> None:
        binding = _LoaderBinding(self, loader, label)
        loader.activity_changed.connect(binding.update)

    def mesh_checked(self, key: object, check: MeshCheck) -> None:
        if key in self.tasks and check.total > 0:
            self._checks[key] = check
            self._refresh()

    def set_task(self, key: object, label: str | None) -> None:
        owner = self._owner()
        if owner is None or not isValid(owner):
            return
        self._checks.pop(key, None)
        if label is None:
            self.tasks.pop(key, None)
        else:
            self.tasks[key] = label
        active = bool(self.tasks)
        if active and self._previous_cursor is None:
            self._had_cursor = owner.testAttribute(Qt.WidgetAttribute.WA_SetCursor)
            self._previous_cursor = owner.cursor()
            owner.setCursor(Qt.CursorShape.BusyCursor)
        elif not active and self._previous_cursor is not None:
            if self._had_cursor:
                owner.setCursor(self._previous_cursor)
            else:
                owner.unsetCursor()
            self._previous_cursor = None
        self._refresh()
        self.setVisible(active)

    def _refresh(self):
        check = next(reversed(self._checks.values()), None)
        self.mesh_progress.setVisible(check is not None)
        if check is None:
            label = next(iter(self.tasks.values()), "")
            text = label + "…" if label else ""
        else:
            self.mesh_progress.setRange(0, check.total)
            self.mesh_progress.setValue(check.completed)
            position = check.completed + int(check.checking)
            verb = "Checking" if check.checking else "Checked"
            left = check.total - position
            text = (f"{check.phase} · {verb} mesh {position} of {check.total} · "
                    f"{check.name} · {left} more to check")
        count = len(self.tasks)
        self.label.setText(text + (f" (+{count - 1} other task(s))" if count > 1 else ""))


class _Ticket(QObject):
    def __init__(self, pool: ActivityPool, key: int, worker: object) -> None:
        super().__init__(pool.indicator)
        self._pool, self.key = weakref.ref(pool), key
        # Terminal signals are queued to the GUI. Keep the Python wrapper alive
        # until that delivery, including while a completion slot starts its successor.
        self.worker: object | None = worker

    @Slot(object)
    def progress(self, value: object) -> None:
        pool = self._pool()
        if pool is None or self.key not in pool._tickets:
            return
        if isinstance(value, MeshCheck):
            pool.indicator.mesh_checked(self.key, value)
        elif (
            isinstance(value, tuple)
            and len(value) == 4
            and type(self.worker).__name__ == "_InputPreflightWorker"
        ):
            completed, total, filename, stage = value
            pool.indicator.mesh_checked(self.key, MeshCheck(
                "Validation", completed, total, filename,
                stage in {"Checking file content", "Inspecting surface geometry"},
            ))
        elif isinstance(value, tuple) and len(value) == 3:
            completed, total, message = value
            if isinstance(completed, int) and isinstance(total, int) and 0 <= completed <= total:
                count = f"{completed} of {total}: " if total else ""
                pool.indicator.set_task(self.key, count + str(message))

    @Slot()
    def succeeded(self) -> None:
        self._finish("Task finished")

    @Slot()
    def failed(self) -> None:
        self._finish("Task needs attention")

    @Slot()
    def finish(self) -> None:
        self._finish(None)

    def _finish(self, title: str | None) -> None:
        pool = self._pool()
        if pool is not None and pool._tickets.get(self.key) is self:
            pool._tickets.pop(self.key)
            pool.indicator.set_task(self.key, None)
            name = type(self.worker).__name__
            failure = title == "Task needs attention"
            if title and (name in _STANDALONE_JOBS or (failure and name in _FAILURE_ONLY)):
                notify(pool.indicator, title, _LABELS[name], warning=failure)
            pool.indicator.task_finished.emit(self.worker)
        self.worker = None
        self.deleteLater()


class _LoaderBinding(QObject):
    def __init__(self, indicator: ActivityIndicator, loader: QObject, label: str) -> None:
        super().__init__(indicator)
        self._indicator = weakref.ref(indicator)
        self.key, self.label = ("loader", id(loader)), label

    @Slot(bool)
    def update(self, active: bool) -> None:
        indicator = self._indicator()
        if indicator is not None and isValid(indicator):
            indicator.set_task(self.key, self.label if active else None)


class ActivityPool:
    """Track the existing workers without changing their execution or cancellation."""

    def __init__(self, owner: QWidget, *, pool=None) -> None:
        self.indicator = ActivityIndicator(owner)
        self._pool = pool if pool is not None else QThreadPool.globalInstance()
        self._tickets: dict[int, _Ticket] = {}
        self._keys = count()

    def describe(self, worker, text: str) -> None:
        """Retain a running task's description across overlapping view loads."""
        for key, ticket in self._tickets.items():
            if ticket.worker is worker:
                self.indicator.set_task(key, text.rstrip("…"))
                return

    def start(self, worker) -> None:
        if any(ticket.worker is worker for ticket in self._tickets.values()):
            return  # The same runnable must never be queued twice.
        # Object addresses can be reused before an older queued finish arrives.
        # A monotonically assigned ticket cannot suppress or clear another task.
        key = next(self._keys)
        ticket = _Ticket(self, key, worker)
        worker.signals.succeeded.connect(ticket.succeeded)
        worker.signals.failed.connect(ticket.failed)
        if hasattr(worker.signals, "finished"):
            worker.signals.finished.connect(ticket.finish)
        if hasattr(worker.signals, "progress"):
            worker.signals.progress.connect(ticket.progress)
        self._tickets[key] = ticket
        self.indicator.set_task(key, _LABELS.get(type(worker).__name__, "Working"))
        try:
            self._pool.start(worker)
        except Exception:
            ticket.finish()
            raise
