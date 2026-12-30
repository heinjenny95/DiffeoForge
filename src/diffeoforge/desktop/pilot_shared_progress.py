"""Display effort in the current shared fit separately from earlier work and approvals."""

from dataclasses import dataclass
from pathlib import Path

from diffeoforge.pilot_form_progress import is_common_check


def shared_specimen(snapshot):
    record = getattr(snapshot, "attachment_comparison", None) or {}
    info = record.get("guided") or {}
    if (info.get("target") and info.get("phase") != "joint"
            and len(snapshot.candidates) == 1 and is_common_check(info)
            and getattr(getattr(snapshot, "current_stage", None), "order", 1) == 1):
        return info
    return None


def trial_purpose(info):
    strategy = info.get("strategy") or {}
    if strategy.get("common_capacity_request"):
        return "Can more control points reproduce the approved shape?"
    if strategy.get("common_candidate_step") or strategy.get("common_diagnosis_test"):
        return "Do the new settings improve the shared fit?"
    if info.get("goal") == "common_continue" or strategy.get("common_model_step"):
        return "Does more fitting improve the shared result?"
    return "Do the shared settings preserve the approved shape?"


@dataclass
class SharedProgress:
    directory: Path
    candidate: str
    target: str
    action: str
    offset: int
    capture: bool
    iteration: int | None = None
    limit: int | None = None
    elapsed: str = ""
    checking: tuple[str, str] | None = None

    @classmethod
    def begin(cls, snapshot, event):
        info = shared_specimen(snapshot)
        if not info or event.get("candidate_id") != snapshot.candidates[0].candidate_id:
            return None
        record = snapshot.attachment_comparison
        strategy = info.get("strategy") or {}
        count = (record.get("controls") or {}).get("count")
        action = "Fitting the original"
        if type(count) is int and count > 0:
            action += f" with {count:,} control points"
        capture = (strategy.get("common_multiscale") or {}).get("stage") == "capture"
        progress = cls(snapshot.study_directory, event["candidate_id"], info["target"],
                       action, event.get("iteration_offset", 0), capture)
        if event.get("qualification_only"):
            progress.checking = "Checking the saved fit", "No further fitting"
        return progress

    @property
    def next_step(self):
        return ("Surface checks, then detail fitting" if self.capture
                else "Surface checks, then your review")

    def update(self, kind, payload):
        if kind == "progress":
            self.iteration = payload["iteration"]
            self.limit = payload["maximum_iterations"]
            self.checking = None
        elif kind == "activity":
            self.elapsed = f"{float(payload['elapsed_seconds']) / 60:.1f} min"
            if payload.get("state") == "exporting":
                self.checking = "Saving the shared fit", self.next_step
        elif kind == "phase":
            phase = payload.get("phase")
            if phase == "execute":
                self.checking = None
            elif phase in {"finalize", "verify_result"}:
                self.checking = "Saving and verifying the shared fit", self.next_step
            else:
                self.checking = str(payload["message"]), self.action + " next"

    def qualify(self, activity, detail):
        if self.iteration is None and self.checking is None:
            self.checking = activity, detail
            return
        following = ("Detail fitting follows if checks pass"
                     if self.capture else "Your review follows")
        self.checking = activity, " · ".join(filter(None, (detail, following)))

    def display(self, window):
        """Reapply after a slow view load without restarting the counter."""
        bar = window.progress
        visible = self.iteration is not None and not self.checking
        bar.setVisible(visible)
        if visible:
            bar.setRange(0, self.limit)
            bar.setValue(self.iteration)
            bar.setFormat("%v of %m new iterations" if self.offset else "%v of %m iterations")
        action, detail = self.checking or (self.action, self.next_step)
        if visible and self.offset:
            total = self.offset + self.iteration
            detail = f"{self.offset:,} previous iterations · {total:,} total   |   {detail}"
        title = f"{self.target} · {action}"
        if self.elapsed and not self.checking:
            title += f" · {self.elapsed}"
        window._thread_pool.indicator.label.setText(title)
        window.status.setText(detail)
        window.status.show()
