"""Candidate decisions must still match the inspection shown by the desktop."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
from pilot_view_helpers import wait_pilot_view
from PySide6.QtWidgets import QApplication
from test_fit_preference_dialog import wait
from test_reference_calibration_study import _review_ready_stage

from diffeoforge import guided_feedback, reference_fit_preferences
from diffeoforge import reference_calibration_study as study
from diffeoforge.desktop import reference_calibration_dialog as ui
from diffeoforge.desktop.common_projection_dialog import CommonProjectionDialog


@pytest.fixture
def inspection(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    _, snapshot = _review_ready_stage(tmp_path, monkeypatch)
    subjects = tuple(s.filename for s in snapshot.plan.selected_pilot_subjects)
    target = subjects[0]
    pair = SimpleNamespace(original_path=tmp_path / target, required=True, pair_id="fixture")

    class Viewer:
        outcome = "better"

        def __init__(self, *args, **kwargs):
            self.anatomical_notes = SimpleNamespace(setText=lambda s: None, text=lambda: "local")
            self._pairs = (pair,)
            self._reviewed_pair_ids = set()
            self.display_scopes = {target: "preview"}
            self.feature_observations = {}
            self.problem_regions = {}
            self.cleared_region_subjects = set()
            self.mesh_combo = SimpleNamespace(currentData=lambda: None)
            self.review_recorded, self.review_passed, self.keep_as_plan_b = True, False, False
            self.fit_preferences = True
            self.preference_decision = (self.outcome, "synthetic", {})
            self.guided_feedback_decision = {"outcome": self.outcome}

        def exec(self):
            self.subject_decisions = {target: "fail"}
            self._reviewed_pair_ids.add("fixture")

        def _update_review_progress(self):
            pass

        def setWindowTitle(self, title):
            pass

        def deleteLater(self):
            pass

    def approve(candidate):
        return study.record_reference_calibration_candidate_review(
            snapshot.study_directory, candidate_id=candidate.candidate_id,
            approved=True, reviewed_subjects=subjects, anatomical_notes="other window",
            subject_decisions={name: "pass" for name in subjects},
            display_scopes={name: "preview" for name in subjects},
        )

    monkeypatch.setattr(ui, "CalibrationCandidateViewerDialog", Viewer)
    return app, snapshot, pair, approve


@pytest.mark.parametrize("same_candidate", [True, False])
def test_review_checks_revision_before_related_writes(inspection, monkeypatch, same_candidate):
    app, displayed, pair, approve = inspection
    root = displayed.study_directory
    first, second = displayed.candidates[:2]
    feedback, preference, warning = Mock(), Mock(), Mock()
    monkeypatch.setattr(guided_feedback, "save_feedback", feedback)
    monkeypatch.setattr(reference_fit_preferences, "save_inspection_preference", preference)
    monkeypatch.setattr(ui.QMessageBox, "warning", warning)
    # A background refresh already saw the other writer. The inspection about
    # to be submitted was prepared earlier and still shows the old revision.
    concurrent = approve(first if same_candidate else second)
    window = ui.ReferenceCalibrationDialog(root, verified_snapshot=concurrent)

    def save(snapshot):
        window._candidate_prepared((root, first), (snapshot, (pair,), {}))
        wait(app, lambda: not window._review_saving)
        wait_pilot_view(window)
        assert window.content.isEnabled()

    try:
        wait_pilot_view(window)
        save(displayed)
        if same_candidate:
            warning.assert_called_once()
            assert "reload" in warning.call_args.args[2].lower()
            feedback.assert_not_called()
            preference.assert_not_called()
            assert window.snapshot.visual_review_notes == concurrent.visual_review_notes
            # Explicitly re-reviewing the updated result remains possible.
            save(window.snapshot)
            warning.assert_called_once()
        else:
            warning.assert_not_called()
            assert window.snapshot.visual_reviews[second.candidate_id] is True
        assert window.snapshot.visual_review_notes[first.candidate_id] == "local"
        feedback.assert_called_once()
        preference.assert_called_once()
        if same_candidate:
            # A fresh comparison can change the relative ranking even though
            # the anatomical decision has not changed.
            records = study._read_review_journal(root)
            assert len(records) == 2
            monkeypatch.setattr(ui.CalibrationCandidateViewerDialog, "outcome", "worse")
            save(window.snapshot)
            warning.assert_called_once()
            assert feedback.call_args.args[-1] == {"outcome": "worse"}
            assert study._read_review_journal(root) == records
    finally:
        window.close()


def test_shared_fit_cannot_replace_a_concurrent_review(inspection):
    _, displayed, pair, approve = inspection
    candidate = displayed.candidates[0]
    pending = []
    page = SimpleNamespace(_start=lambda step, message, operation: pending.append(operation))
    CommonProjectionDialog._review(page, (displayed, candidate, (pair,)))
    concurrent = approve(candidate)
    with pytest.raises(study.ReferenceCalibrationStudyError, match="(?i)review"):
        pending.pop()()
    latest = study.load_reference_calibration_study(displayed.study_directory)
    assert latest.visual_review_notes == concurrent.visual_review_notes
