"""The interactive correction is an inspection of the selected fit, never an optimizer."""

from copy import deepcopy

import pytest
from pilot_view_helpers import close_pilot_dialog
from test_guided_pilot import run_batch
from test_interactive_pilot import geometry_receipt, initial
from test_pilot_dead_end_journeys import dialog_for
from test_pilot_region_feedback import patch
from test_pilot_route_journeys import _click_and_wait, _forbid_optimizer, _wait_for
from test_provisional_method_compare import _bind_previews

from diffeoforge import (
    pilot_adaptive_native,
    pilot_auto_correction,
    pilot_auto_regions,
    pilot_regions,
)
from diffeoforge import reference_calibration_study as study


@pytest.mark.parametrize("method", ["Current", "Varifold"])
@pytest.mark.parametrize("save", [False, True])
def test_interactive_opens_selected_arm_and_only_saves_explicit_corrections(
    tmp_path, monkeypatch, method, save,
):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog, QLabel, QPushButton

    from diffeoforge.desktop.reference_calibration_dialog import CalibrationCandidateViewerDialog
    from diffeoforge.desktop.region_feedback_dialog import RegionFeedbackDialog

    snapshot = run_batch(initial(tmp_path), monkeypatch)
    identifier = "guided-" + method.lower()
    geometry_receipt(snapshot, identifier, monkeypatch)
    _bind_previews(snapshot, tmp_path, monkeypatch)
    _forbid_optimizer(monkeypatch)
    monkeypatch.setattr(pilot_auto_correction, "_local_runtime",
                        lambda _seed, ref: ref["method"] == "varifold")
    monkeypatch.setattr(pilot_adaptive_native, "ordinary_start", lambda *_a, **_kw: True)
    monkeypatch.setattr(pilot_auto_regions, "detect", lambda *_a, **_kw: pytest.fail(
        "Interactive selection must not run detection"))
    app, window = dialog_for(snapshot, monkeypatch)
    try:
        button = next(b for b in window.content.findChildren(QPushButton)
                      if b.text() == "Use " + method and b.isVisible())
        _wait_for(app, window, button.isEnabled)
        _click_and_wait(app, window, button)
        ref = window._prepared_view.guidance["feedback"][identifier]["selected"]
        journal = window.study_directory / study.STUDY_EVENTS
        before = journal.read_bytes()
        visited, marked, navigation = [], [], []
        show = CalibrationCandidateViewerDialog.exec

        def inspect(viewer):
            # Bound a failed entry so an offscreen regression cannot block the suite.
            timeout = QTimer(viewer)
            timeout.setSingleShot(True)
            timeout.timeout.connect(viewer.reject)
            timeout.start(5000)
            result = show(viewer)
            visited.append((viewer._marking_candidate.candidate_id, viewer.review_recorded))
            return result

        def edit(editor):
            viewer = editor.parent()
            navigation.append((editor.cancel.text(), viewer.close_button.text()))
            marked.append((viewer._marking_candidate.candidate_id, viewer.canvas.comparison_ready,
                           editor.model.path.name, viewer.display_scopes.get(ref["target"])))
            viewer.canvas.fullResolutionReadyChanged.emit()
            if save:
                editor.regions = [patch(editor.model.sha256, version=pilot_regions.EDIT_VERSION,
                                        purpose="problem")]
                ready = QTimer(viewer)

                def save_when_settled():
                    if (viewer.problem_regions and viewer.canvas.comparison_ready
                            and viewer.fail_button.isEnabled()):
                        ready.stop()
                        viewer.fail_button.click()

                ready.timeout.connect(save_when_settled)
                ready.start(20)
                return QDialog.DialogCode.Accepted
            QTimer.singleShot(25, viewer.reject)
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr(CalibrationCandidateViewerDialog, "exec", inspect)
        monkeypatch.setattr(RegionFeedbackDialog, "exec", edit)
        assert window.interactive_button.isVisible() and window.interactive_button.isEnabled()
        window.interactive_button.click()
        window.interactive_button.click()
        _wait_for(app, window, lambda: bool(visited))
        assert visited == [(identifier, save)]
        assert len(marked) == 1
        assert navigation == [("Back", "Back")]
        assert marked[0][:3] == (identifier, True, ref["target"])
        assert marked[0][3] in {"preview", "original"}
        if save:
            _wait_for(app, window, lambda: not window._review_saving and not window._view_loading)
            assert window.snapshot.visual_reviews == {identifier: False}
            assert window.snapshot.problem_regions[identifier][ref["target"]]
            guidance = window._prepared_view.guidance
            assert not guidance["automatic_correction"]
            matched = guidance["matched_manual_correction"]
            if method == "Varifold":
                assert matched["reference"] == ref and matched["local_residual"]
                assert window._guided_footer_action[1] == "adaptive_auto_correction"
                assert window._guided_footer_goal == matched
                assert window.next_step_button.text() == "Prepare interactive correction"
                assert window.next_step_button.objectName() == "primary"
            else:
                assert not matched
                assert any("whole surface" in n.text() and n.isVisible()
                           for n in window.content.findChildren(QLabel))
        else:
            assert journal.read_bytes() == before and not window.snapshot.visual_reviews
        assert not (window.study_directory / "fit-search-latest.json").exists()
    finally:
        close_pilot_dialog(app, window)


def test_interactive_retained_and_stale_references_are_never_redirected(tmp_path, monkeypatch):
    from test_pilot_auto_correction import _rejected

    snapshot = _rejected(tmp_path, monkeypatch)
    app, window = dialog_for(snapshot, monkeypatch)
    try:
        identifier = "guided-varifold"
        row = window._prepared_view.guidance["feedback"][identifier]
        ref = deepcopy(row["selected"])
        calls = []
        monkeypatch.setattr(window, "_open_candidate", lambda *a, **kw: calls.append((a, kw)))
        monkeypatch.setattr(window, "_open_guided_working_fit",
                            lambda *a, **kw: calls.append((a, kw)))
        for key in ("_view_loading", "_review_saving", "_restoring_search", "_view_closed"):
            setattr(window, key, True)
            window._open_interactive_correction(identifier, ref)
            setattr(window, key, False)
        window._open_interactive_correction(identifier, dict(ref, manifest_sha256="a" * 64))
        window._open_interactive_correction("guided-current", ref)
        assert not calls
        earlier = dict(ref, directory=str(tmp_path / "earlier"))
        row["selected"] = earlier
        window._open_interactive_correction(identifier, ref)
        window._open_interactive_correction(identifier, earlier)
        assert calls == [((identifier, earlier), {"require_selected": True})]
    finally:
        close_pilot_dialog(app, window)
