"""One live header for the final joint-fit and fixed-model checks."""

from dataclasses import dataclass


def reset_status(label):
    if label.objectName() != "status":
        label.setObjectName("status")
        label.style().unpolish(label)
        label.style().polish(label)


def announce(window, title):
    """Update the tracked task as well as the visible activity line."""
    pool = window._thread_pool
    if hasattr(pool, "describe"):
        pool.describe(window._worker, title)
    pool.indicator.label.setText(title)


@dataclass
class FinalPilotProgress:
    title: str
    detail: str = ""
    start: int | None = None
    limit: int | None = None
    total: int | None = None
    refining: bool = False
    exporting: bool = False
    clock: str = ""

    def check(self, event, title, detail):
        self.title, self.detail = title, detail
        self.total = None
        self.clock = ""
        self.refining = event.get("phase") == "optimizer_continuation"
        if self.refining:
            # The worker reports cumulative iterations on native resume, including
            # when resuming an existing declaration after a restart.
            self.start = event["initial_iteration"]
            self.limit = event["maximum_iterations"]
            self.title = "Preparing to refine the joint fit"

    def begin(self, identifier, checks_only):
        self.refining = identifier.startswith("continue-") and not checks_only
        self.exporting = False
        self.clock = ""
        self.total = None
        if checks_only:
            self.title = "Checking the saved joint fit"
        elif self.refining:
            self.title = "Preparing to refine the joint fit"
            return
        else:
            self.title = "Preparing the joint fit"
        self.detail = ""

    def update(self, kind, payload):
        if kind == "activity":
            self.clock = f" · {float(payload['elapsed_seconds']) / 60:.1f} min"
        if (kind == "activity" and payload.get("state") == "exporting"
                or kind == "phase" and payload.get("phase") in {"finalize", "verify_result"}):
            self.exporting = True
            self.title = "Saving and verifying the joint fit"
            self.detail = "Optimization has stopped. The saved fit still needs to be checked."
            self.total = None
        elif kind == "progress" and not self.exporting:
            self.title = "Refining the joint fit" if self.refining else "Optimizing the joint fit"
            self.total = payload["iteration"]
            self.limit = payload["maximum_iterations"]
            self.detail = "Updating the template, control points and specimen deformations."
        elif kind == "phase" and not self.exporting and self.total is None:
            self.detail = str(payload["message"])

    def display(self, window):
        reset_status(window.status)
        title = self.title
        bar = window.progress
        if self.total is not None:
            start = self.start if self.refining else None
            if start is not None and 0 <= start <= self.total <= self.limit and start < self.limit:
                title += f" · {self.total:,} of {self.limit:,} total iterations"
                bar.setRange(0, self.limit - start)
                bar.setValue(self.total - start)
                bar.setFormat("%v of %m additional iterations")
            else:
                bar.setRange(0, self.limit)
                bar.setValue(self.total)
                bar.setFormat("%v of %m total iterations")
        bar.setVisible(self.total is not None)
        announce(window, title + self.clock)
        window.status.setText(self.detail)
        window.status.setVisible(bool(self.detail))
        window.final_check_summary.hide()
        window.resolution_result.hide()
