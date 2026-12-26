"""Expose the paused search in its current fit viewer without saving a review."""

from copy import deepcopy
from dataclasses import dataclass

from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from diffeoforge.desktop.pilot_adaptive_display import automatic_areas
from diffeoforge.desktop.pilot_inspection import InspectionScope

CONTINUE_SEARCH = 2  # A separate dialog result, never Accept or Reject.


@dataclass(frozen=True)
class Continuation:
    token: dict
    summary: str
    remaining: int
    edited: bool


def prepare(snapshot, bounded, review):
    """Resolve the actual next seed and original marks in the inspection worker."""
    if not (bounded.get("first_stage") and bounded.get("review_pause")
            and bounded.get("next_stage") and not bounded.get("closed")):
        return None
    from diffeoforge import pilot_adaptive_fit as policy
    from diffeoforge import pilot_adaptive_run as adaptive
    from diffeoforge import reference_calibration_study as study
    from diffeoforge.reference_guided_pilot import record

    marker = adaptive.marker(snapshot.attachment_comparison)
    if not marker:
        return None
    _, state, context = adaptive._context(marker)
    token = adaptive._review_successor(
        snapshot, marker, state, study._load_events(snapshot.study_directory))
    if token != bounded["next_stage"]:
        return None
    marks = context["feedback"]["regions"]
    if not marks or policy.digest(marks) != state.contract["marks_sha256"]:
        return None
    # A probe can branch from the initial field even when the visible fit improved.
    reference = policy.next_decision(state)["seed"]["reference"]
    number = next((row.get("trial_index") for row in (review or {}).get("choices", ())
                   if row["reference"] == reference), None)
    if not number:
        number = (record(adaptive._snapshot(reference)) or {}).get("screen_trials_spent")
    source = f"Test {number}" if number else "saved starting fit"
    origin = "detected" if automatic_areas(record(snapshot)) else "marked"
    areas = f"{len(marks)} {origin} area{'s' if len(marks) != 1 else ''}"
    summary = f"{areas} · From {source} · Next trial up to {token['iterations']} iterations"
    # A later saved review may contain new brushes on the refined reconstruction.
    # The paused action always keeps its own original regions.
    target = reference["target"]
    displayed = (review or {}).get("problem_regions", {}).get(target, marks)
    edited = displayed != marks or target in (review or {}).get("cleared_region_subjects", ())
    return Continuation(token, summary, state.remaining, edited)


def available(window, scope, key, offer):
    """Match the live pilot's existing Continue action, including after a modal wait."""
    if (offer is None or len(key) != 2 or not scope.view or not scope.matches(window)
            or window._view_closed or window._worker is not None or window._review_saving
            or window.study_directory != key[0] or scope.view.snapshot is not window._snapshot
            or window.start_button.isHidden() or not window.start_button.isEnabled()):
        return False
    snapshot = scope.view.snapshot
    bounded = (scope.view.guidance or {}).get("bounded_adaptive") or {}
    return (snapshot.study_directory == key[0] and len(snapshot.candidates) == 1
            and snapshot.candidates[0] == key[1] and key[1].status == "completed"
            and snapshot.visual_reviews.get(key[1].candidate_id) is not True
            and bounded.get("review_pause") and not bounded.get("closed")
            and bounded.get("next_stage") == offer.token)


def _draft(dialog):
    feedback = dialog.guided_feedback
    return (dialog.problem_regions, dialog.cleared_region_subjects, dialog.subject_decisions,
            dialog.feature_observations, dialog.anatomical_notes.text(),
            (feedback.buttons.checkedId(), feedback.symptom.currentData(), feedback.note.text())
            if feedback else None)


def _discard_confirmed(dialog):
    prompt = QMessageBox(dialog)
    prompt.setWindowTitle("Continue with the original areas?")
    prompt.setText("The search uses its original areas. Unsaved edits and feedback "
                   "in this window will be discarded.")
    cancel = prompt.addButton("Keep editing", QMessageBox.ButtonRole.RejectRole)
    discard = prompt.addButton("Discard edits and continue", QMessageBox.ButtonRole.DestructiveRole)
    prompt.setDefaultButton(cancel)
    prompt.setEscapeButton(cancel)
    prompt.exec()
    return prompt.clickedButton() is discard


def show(window, dialog, key, offer):
    """Pin the continuation beside the effort summary, outside the scrolling feedback."""
    from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis

    scope = InspectionScope.capture(window)
    if not available(window, scope, key, offer):
        return None
    initial = deepcopy(_draft(dialog))
    root = dialog.layout()
    footer = dialog._window_actions
    row = QWidget(dialog)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    summary = offer.summary
    if offer.edited:
        summary += "\nYour saved area edits stay separate."
    label = QLabel(summary)
    label.setObjectName("nextTrialSummary")
    label.setWordWrap(True)
    layout.addWidget(label, 1)
    button = QPushButton("Continue with the original areas" if offer.edited
                         else "Continue with the same areas")
    button.setAutoDefault(False)
    button.setToolTip(
        "Start the next trial without a rating or approval. Further trials may run "
        f"automatically within the remaining {offer.remaining} iterations.")
    _set_action_emphasis(button, True)
    layout.addWidget(button)
    root.insertWidget(root.indexOf(footer), row)
    dialog.mark_region_button.setText("Edit areas")
    _set_action_emphasis(dialog.mark_region_button, False)
    dialog.complete_button.setAutoDefault(False)
    footer.layout().insertWidget(footer.layout().indexOf(dialog.close_button),
                                 dialog.complete_button)
    if dialog._correction_action is not None:
        _set_action_emphasis(dialog.use_for_correction_button, False)
    if dialog.guided_feedback:
        _set_action_emphasis(dialog.guided_feedback.save, False)
        hint = dialog.guided_feedback.findChild(QLabel, "commonFitDecisionHint")
        if hint:
            hint.setText("Rate the change to save a review. Continuing needs no rating.")

    def current():
        if not dialog.isVisible() or not dialog.canvas.comparison_ready:
            return False
        if not available(window, scope, key, offer):
            label.setText("The search changed. Reopen the current fit.")
            button.setEnabled(False)
            return False
        return True

    def request():
        if not current():
            return
        if _draft(dialog) != initial and (not _discard_confirmed(dialog) or not current()):
            return
        button.setEnabled(False)
        dialog.done(CONTINUE_SEARCH)

    button.clicked.connect(request)
    dialog.continue_areas_button = button
    button.setEnabled(dialog.canvas.comparison_ready)
    return scope
