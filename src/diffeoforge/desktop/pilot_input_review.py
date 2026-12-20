"""Input alignment feedback on a settled overlay, separate from fit review."""

from dataclasses import dataclass

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QPushButton

from diffeoforge.desktop.reference_calibration_dialog import CalibrationQcPair


@dataclass(frozen=True)
class InputPair(CalibrationQcPair):
    input_offer: dict | None = None


def ask(dialog, pair):
    offer = getattr(pair, "input_offer", None)
    if not offer:
        dialog.exec()
        return None
    target = pair.original_path.name
    binding = offer["binding"]
    if (binding["target"] != target or binding["original_sha256"] != pair.original_sha256
            or binding["template_sha256"] != pair.reconstruction_sha256):
        raise ValueError("The template or specimen changed. Reopen the input check.")
    actions = QHBoxLayout()
    actions.addStretch()
    buttons = []
    result = None

    def ready():
        return (dialog.canvas.comparison_ready
                and dialog.display_scopes.get(target) in ("preview", "original"))

    def choose(decision):
        nonlocal result
        if ready():
            result = dict(offer, decision=decision, display_scope=dialog.display_scopes[target])
            dialog.accept()

    def update():
        enabled = ready()
        for button in buttons:
            button.setEnabled(enabled)

    for label, decision in (("Inputs need correction", "needs_correction"),
                            ("Alignment looks right", "aligned")):
        button = QPushButton(label, dialog)
        button.setAutoDefault(False)
        button.clicked.connect(lambda checked=False, value=decision: choose(value))
        actions.addWidget(button)
        buttons.append(button)
    dialog.layout().addLayout(actions)
    timer = QTimer(dialog)
    timer.timeout.connect(update)
    update()
    timer.start(100)
    try:
        dialog.exec()
    finally:
        timer.stop()
    return result
