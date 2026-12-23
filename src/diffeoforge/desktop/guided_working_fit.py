"""Annotate a saved fit in the current workspace, with no historical QC writes."""

from copy import deepcopy
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QLabel, QPushButton


def viewer(window, origin, parent, candidate, pairs, fit, context):
    from diffeoforge.desktop.reference_calibration_dialog import (
        MARK_IMPROVEMENT,
        CalibrationCandidateViewerDialog,
    )

    pairs = tuple(p for p in pairs if p.required and p.original_path.name == context["target"])
    hint = context.get("view_hint")
    if (hint and len(pairs) == 1 and hint["reference"] == context["reference"]
            and hint["hashes"] == (pairs[0].original_sha256, pairs[0].reconstruction_sha256)):
        pairs = (replace(pairs[0], inspection_markers=hint["markers"]),)
    else:
        hint = None
    dialog = CalibrationCandidateViewerDialog(parent.study_directory, candidate, window,
        pairs=pairs,
        subject_fit=fit, read_only=True, compact_review=True,
        preview_cache=origin / "display-cache")
    dialog.setWindowTitle("Work from selected saved fit")
    dialog.findChild(QLabel, "title").setText("Selected starting fit · " + context["label"])
    dialog._comparison_intro.setText(
        "Orange: original · Blue: saved reconstruction. Use Improve on the areas that "
        "still need work and Retain on the areas that now look right. Save this fit and "
        "the marks as the starting point for your next test.")
    from diffeoforge.desktop.guided_feedback import MARK_RETENTION_HINT

    retention_hint = QLabel(MARK_RETENTION_HINT)
    retention_hint.setWordWrap(True)
    retention_hint.setObjectName("redGreenRetentionHint")
    dialog.layout().addWidget(retention_hint)
    if draft := context.get("partial_draft"):
        detail = (f" · {draft['suggested']} suggested Retain"
                  if draft["suggested"] else "")
        dialog._comparison_intro.setText(
            f"{draft['remaining']} remaining Improve{detail}. Review the proposed areas "
            "on this saved fit and edit them if needed. Green areas are suggestions only; "
            "saving confirms the displayed marks. Cancel keeps the prior instructions.")
        if overlap := draft.get("skipped_overlap", 0):
            dialog._comparison_intro.setText(
                dialog._comparison_intro.text() +
                f" {overlap} removed area(s) overlap existing instructions and were not "
                "converted to green. Mark smaller green areas if those parts should stay fixed."
            )
    if hint:
        # The normal initial pair load resets the camera before the hand-off.
        # Later full-detail loads must keep the user's new view.
        def restore_view(_key, _models):
            dialog._mesh_loader.loaded.disconnect(restore_view)
            dialog.canvas.set_linked_camera(hint["camera"])

        dialog._mesh_loader.loaded.connect(restore_view)
        if hint["markers"]:
            label = QLabel(
                "Numbered areas are visual guides. Use the marking tool to select areas."
            )
            label.setWordWrap(True)
            dialog.layout().addWidget(label)
    dialog.problem_regions = deepcopy(context["problem_regions"])
    dialog.cleared_region_subjects = set(context["cleared_region_subjects"])
    if context.get("open_editor"):
        dialog.setProperty("editingStartingFit", True)
        dialog.close_button.setText("Back")
        dialog._mark_on_open = context["target"]
        dialog.canvas.fullResolutionReadyChanged.connect(
            dialog._mark_when_presented, Qt.ConnectionType.QueuedConnection)
    edit = QPushButton(MARK_IMPROVEMENT)
    edit.setAutoDefault(False)
    edit.setToolTip("Mark or edit areas on this saved starting fit.")
    edit.setObjectName("primary")
    edit.clicked.connect(dialog._mark_region)
    dialog.layout().addWidget(edit)
    save = QPushButton("Use this fit and save marked areas → next steps")
    replacement = context.get("replace_prepared")
    if replacement:
        save.setText("Prepare interactive correction")
        retention_hint.setText("Edit red surface brushes to prepare a separate local correction. "
                               "Back keeps the existing preparation. No fit starts.")
        dialog._comparison_intro.setText("Orange: original · Blue: saved reconstruction")
    save.setObjectName("secondary")
    dialog.layout().addWidget(save)
    dialog.working_decision = None

    def ready():
        target = context["target"]
        enabled = dialog.canvas.comparison_ready and bool(dialog.display_scopes.get(target))
        edit.setEnabled(enabled)
        if replacement:
            from diffeoforge.pilot_regions import is_local_brush

            marks = dialog.problem_regions.get(target)
            checked = dialog._brush_review == (target, marks, "")
            valid = bool(marks and all(map(is_local_brush, marks)))
            enabled = bool(enabled and checked and valid
                           and marks != context["problem_regions"].get(target))
            if dialog._brush_review and not checked:
                retention_hint.setText(dialog._brush_review[2] or
                                       "Check the edited areas on both surfaces.")
            elif checked and valid:
                retention_hint.setText("Prepare a separate correction or go back to keep "
                                       "the original preparation. No fit starts.")
        save.setEnabled(enabled)

    def accept():
        ready()
        if not save.isEnabled():
            return
        target = context["target"]
        dialog.working_decision = dict(reference=context["reference"],
            problem_regions={target: deepcopy(dialog.problem_regions[target])}
                if dialog.problem_regions.get(target) else {},
            inspected_subjects=[target], display_scopes={target: dialog.display_scopes[target]})
        if context.get("expected_starting_choice") is not None:
            dialog.working_decision["expected_starting_choice"] = deepcopy(
                context["expected_starting_choice"])
        if replacement:
            dialog.working_decision["replace_prepared"] = deepcopy(replacement)
        dialog.accept()

    save.clicked.connect(accept)
    timer = QTimer(dialog)
    timer.setInterval(100)
    timer.timeout.connect(ready)
    timer.start()
    dialog.finished.connect(timer.stop)
    ready()
    return dialog


def show(window, key, prepared):
    parent, pairs, fit, candidate, context = prepared
    dialog = viewer(window, key[1], parent, candidate, pairs, fit, context)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.working_decision:
            action = "adaptive_working_start"
            if context.get("replace_prepared"):
                if (window.study_directory != key[1] or window._view_closed or window._view_loading
                        or window._review_saving or window._worker or window._restoring_search):
                    return
                action = "adaptive_edit_prepared"
            window._start_pilot(adaptive=False,
                guided_action=(action, key[3], dialog.working_decision))
    finally:
        dialog.deleteLater()
