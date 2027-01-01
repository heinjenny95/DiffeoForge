"""Run-scoped device captions shared by the pilot and atlas progress views."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from diffeoforge.desktop.compute_device import clean_text
from diffeoforge.mesh import sha256_file


@dataclass(frozen=True)
class DeviceChoice:
    mode: str
    fallback: str = ""

    @classmethod
    def from_project(cls, result, mode, settings):
        # Keep the original setup explanation local to this configuration.
        # It is never an input to a fit or proof of a running device.
        reason = clean_text(result.acceleration_fallback, 220)
        if mode == "cpu":
            try:
                path = result.config_path
                identity = str(path.resolve()) + "\n" + sha256_file(path)
                key = "deviceFallback/" + sha256(identity.encode("utf-8")).hexdigest()
                if result.reopened:
                    reason = clean_text(settings.value(key, ""), 220)
                elif reason:
                    settings.setValue(key, reason)
                elif settings.contains(key):
                    settings.remove(key)
            except (OSError, RuntimeError, TypeError, ValueError):
                pass
        return cls(mode, reason)

    def label(self):
        if self.mode == "cuda":
            return "GPU kernels selected · hardware checked again at launch"
        if self.fallback:
            return f"CPU selected automatically · {self.fallback}"
        return "CPU only"


class ComputeStatus(QLabel):
    """Show the verified kernel mode for the current worker, never global GPU load."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("computeStatus")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAccessibleName("Computation device")
        font = self.font()
        font.setBold(True)
        self.setFont(font)
        self.choice = None
        self.request = None
        self.reset()

    def _display(self, text, tip=""):
        if self.text() != text:
            self.setText(text)
            self.setAccessibleDescription(text)
        self.setToolTip(tip)
        self.setVisible(bool(text))

    def reset(self, choice=None):
        self.choice = choice
        self.request = None
        self._display("Project · " + choice.label() if choice else "")

    def begin(self, request_id):
        self.request = request_id
        self._display("Checking compute device…")

    def finish(self):
        self.reset(self.choice)

    def worker(self, request_id, kind, payload):
        if not self.request or request_id != self.request:
            return
        if kind == "terminal" or (kind == "phase" and payload.get("phase") in {
            "finalize", "verify_result",
        }):
            self.finish()
            return
        if kind == "phase" and payload.get("phase") == "execute":
            mode = payload.get("configured_device")
            if mode:
                self._display("Checking GPU kernels…" if mode == "cuda" else "Checking CPU…")
            return
        if kind not in {"activity", "progress"}:
            return
        if payload.get("state") == "exporting":
            self._display("Exporting results · fitting stopped")
            return
        evidence = payload.get("execution_device")
        if not evidence:
            self._display("Compute device unconfirmed")
            return
        active = kind == "progress" or payload.get("last_iteration") is not None
        tip = ("The launch check and optimizer output identify the compute mode for this fit. "
               "This is not a measurement of overall device load.")
        if evidence["mode"] == "cuda":
            name = clean_text(evidence.get("name")) or "NVIDIA"
            caption = "GPU kernels" if active else "GPU verified · starting"
            self._display(f"{caption} · {name} · model on CPU", tip)
        else:
            caption = "CPU only" if active else "CPU verified · starting"
            if self.choice and self.choice.mode == "cpu" and self.choice.fallback:
                caption += " · Automatic fallback · " + self.choice.fallback
            self._display(caption, tip)

    def pilot(self, event):
        if event["event"] == "screen_progress":
            event = event.get("probe_event") or {}
        kind = event.get("event")
        if kind == "candidate_started":
            if event.get("qualification_only"):
                self.finish()
            else:
                self.begin(event.get("request_id"))
        elif kind == "candidate_worker_event":
            worker = event["worker_event"]
            self.worker(worker.get("request_id"), worker["kind"], worker["payload"])
        elif kind in {"candidate_completed", "candidate_failed", "candidate_interrupted",
                      "qualification_phase", "qualification_progress", "time_resolution_preview"}:
            self.finish()
