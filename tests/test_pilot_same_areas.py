"""First-trial review, using synthetic native receipts and the ordinary modal viewer."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_adaptive_first_review import _desktop
from test_adaptive_presentation import files
from test_fit_preference_dialog import wait
from test_paused_mark_recovery import _paused_manual_search
from test_paused_mark_recovery import calibration_ui as calibration_ui
from test_pilot_adaptive_run import action as action
from test_reference_calibration_dialog import _model

from diffeoforge import pilot_adaptive_run as adaptive


@pytest.fixture
def paused(action, monkeypatch, calibration_ui):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

    from diffeoforge.desktop import guided_feedback, saved_fit_comparison
    from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader

    ui = calibration_ui
    app = QApplication.instance() or QApplication([])
    first = _paused_manual_search(action, monkeypatch)
    root = first.study_directory
    first.visual_review_notes = first.feature_observations = first.visual_display_scopes = {}
    candidate, = first.candidates
    candidate.run_directory = root
    candidate.label = "Varifold"
    candidate.metrics = {"invalid_face_count": 0}
    target = "target.vtk"
    pair = ui.CalibrationQcPair("subject", target, root / target, root / "fit.vtk",
                                True, "0" * 64, "0" * 64)
    context = dict(comparison=action.seed, choices=[dict(reference=action.seed, label="Test 6")],
                   problem_regions={target: deepcopy(action.marks)},
                   retention_context={"saved": True})
    monkeypatch.setattr(PreviewMeshLoader, "request_paths", lambda *_a, **_kw: None)
    monkeypatch.setattr(guided_feedback, "prepare_context", lambda *_: context)
    monkeypatch.setattr(ui, "collect_calibration_qc_pairs", lambda *_: (pair,))
    monkeypatch.setattr(ui, "normalized_candidate_subject_fit", lambda *_: {})
    monkeypatch.setattr(ui, "load_reference_calibration_study", lambda *_: first)
    monkeypatch.setattr(saved_fit_comparison, "alternatives", lambda *_: ())
    monkeypatch.setattr(ui, "request_inspection", lambda w, key, fn:
                        ui.ReferenceCalibrationDialog._candidate_prepared(w, key, fn()))
    w = QWidget()
    w._snapshot = first
    w._view_loading = w._view_closed = w._review_saving = False
    w._worker = None
    w.study_directory = root
    w._individual_checkpoint = lambda: False
    w.status = QLabel(w)
    w.start_button = QPushButton("Continue adaptive search", w)
    w.start_button.show()
    launches = []
    w._start_pilot = lambda **kwargs: launches.append(kwargs)
    bounded = adaptive.presentation(first)
    w._prepared_view = SimpleNamespace(snapshot=first, guidance=dict(bounded_adaptive=bounded))
    models = _model(pair.original_path), _model(pair.reconstruction_path)

    def inspect(choice):
        def display(dialog):
            dialog.resize(780, 620)
            dialog.show()
            dialog._pair_loaded(0, models)
            wait(app, lambda: dialog.canvas.comparison_ready)
            choice(dialog)

        monkeypatch.setattr(ui.CalibrationCandidateViewerDialog, "exec", display)
        ui.ReferenceCalibrationDialog._open_candidate(w, candidate)

    try:
        yield SimpleNamespace(window=w, inspect=inspect, launches=launches, bounded=bounded,
                              snapshot=first, context=context, app=app)
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def test_review_reopen_continue_preserves_original_ledger_without_rating(paused, action):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    first = paused.snapshot
    before = files(first.study_directory.parent)
    paused.inspect(lambda d: QTest.keyClick(d, Qt.Key.Key_Escape))
    paused.inspect(lambda d: d.close_button.click())
    assert not paused.launches

    def choose(dialog):
        button = dialog.continue_areas_button
        assert button.text() == "Continue with the same areas"
        assert button.objectName() == "primary" and not button.autoDefault()
        assert dialog.mark_region_button.text() == "Edit areas"
        assert dialog.complete_button.text() == "Suitable fit · Test 7"
        for item in (button, dialog.mark_region_button, dialog.complete_button):
            assert item.isVisible() and item.isEnabled()
            assert not dialog.body_scroll.isAncestorOf(item)
            assert dialog.rect().contains(item.mapTo(dialog, item.rect().bottomRight()))
        summary = dialog.findChild(QLabel, "nextTrialSummary").text()
        assert summary == "3 marked areas · From Test 6 · Next trial up to 40 iterations"
        assert not dialog.guided_feedback.decision
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        button.click()
        assert not dialog.review_recorded

    paused.inspect(choose)
    token = paused.bounded["next_stage"]
    assert paused.launches == [dict(adaptive=False, adaptive_continuation=token)]
    assert files(first.study_directory.parent) == before
    adaptive.run(_desktop(action, first, token))
    assert action.launches == [40, 40, 40]
    assert all(call["feedback"]["regions"] == action.marks for call in action.args_seen)
    assert not first.visual_reviews


@pytest.mark.parametrize("edit", ["rating", "notes", "symptom", "resize", "clear"])
def test_changed_draft_never_discarded_implicitly(paused, monkeypatch, edit):
    from diffeoforge.desktop import pilot_same_areas as same

    def choose(dialog):
        if edit == "rating":
            dialog.guided_feedback.outcomes["better"].click()
        elif edit == "notes":
            dialog.guided_feedback.note.setText("Keep this note")
        elif edit == "symptom":
            dialog.guided_feedback.symptom.setCurrentIndex(
                (dialog.guided_feedback.symptom.currentIndex() + 1)
                % dialog.guided_feedback.symptom.count())
        elif edit == "resize":
            dialog.problem_regions["target.vtk"][0]["radius"] *= 2
        else:
            dialog.problem_regions.clear()
            dialog.cleared_region_subjects.add("target.vtk")
        changed = deepcopy(same._draft(dialog))
        asked = []
        monkeypatch.setattr(same, "_discard_confirmed", lambda _: asked.append(True))
        dialog.continue_areas_button.click()
        assert asked == [True] and same._draft(dialog) == changed
        assert dialog.isVisible() and not paused.launches
        dialog.close_button.click()

    paused.inspect(choose)
    assert not paused.launches and not paused.snapshot.visual_reviews


@pytest.mark.parametrize("change", ["study", "view", "approval", "token", "busy", "disabled"])
def test_recheck_modal_return_before_dispatch(paused, change):
    def choose(dialog):
        dialog.continue_areas_button.click()
        assert not dialog.isVisible()
        w = paused.window
        if change == "study":
            w.study_directory = w.study_directory.parent
        elif change == "view":
            w._prepared_view = None
        elif change == "approval":
            paused.snapshot.visual_reviews["guided-varifold"] = True
        elif change == "token":
            paused.bounded["next_stage"]["ledger_head"] = "0"*64
        elif change == "busy":
            w._worker = object()
        else:
            w.start_button.setEnabled(False)

    paused.inspect(choose)
    assert not paused.launches


def test_previously_saved_edits_are_distinct_from_the_original_areas(paused):
    from PySide6.QtWidgets import QLabel

    paused.context["problem_regions"]["target.vtk"].pop()

    def choose(dialog):
        assert dialog.continue_areas_button.text() == "Continue with the original areas"
        summary = dialog.findChild(QLabel, "nextTrialSummary").text()
        assert "3 marked areas" in summary and "edits stay separate" in summary
        assert len(dialog.problem_regions["target.vtk"]) == 2
        dialog.continue_areas_button.click()

    paused.inspect(choose)
    assert len(paused.launches) == 1
    assert len(paused.context["problem_regions"]["target.vtk"]) == 2


@pytest.mark.parametrize("reason", ["disabled", "hidden", "stale", "closed", "approved"])
def test_only_for_a_live_pause_with_a_valid_pilot_action(paused, reason):
    if reason == "disabled":
        paused.window.start_button.setEnabled(False)
    elif reason == "hidden":
        paused.window.start_button.hide()
    elif reason == "stale":
        paused.bounded["next_stage"]["ledger_head"] = "0"*64
    elif reason == "approved":
        paused.snapshot.visual_reviews["guided-varifold"] = True
    else:
        paused.bounded["closed"] = True

    def close(dialog):
        assert not hasattr(dialog, "continue_areas_button")
        dialog.close_button.click()

    paused.inspect(close)
    assert not paused.launches


def test_automatic_summary_uses_detected_regions_and_actual_next_cap(action):
    from diffeoforge import pilot_adaptive_fit as policy
    from diffeoforge import pilot_auto_correction
    from diffeoforge.desktop import pilot_same_areas

    action.base.attachment_comparison["guided"] = dict(screen_trials_spent=2)
    action.arguments["strategy"]["automatic_regions"] = dict(
        version=pilot_auto_correction.VERSION, trigger="needs_improvement",
        local_residual=False, marks_sha256=policy.digest(action.marks))
    first = adaptive.prepare(action.arguments)
    adaptive.run(_desktop(action, first))
    summary = pilot_same_areas.prepare(first, adaptive.presentation(first), None)
    assert "detected areas" in summary.summary
    assert f"up to {summary.token['iterations']} iterations" in summary.summary
    assert not first.visual_reviews


def test_only_explicit_discard_can_resume_after_edits(paused):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox

    choices = []

    def respond(confirm):
        prompt = paused.app.activeModalWidget()
        if not isinstance(prompt, QMessageBox):
            return
        choices.append(prompt.defaultButton().text())
        if confirm:
            next(b for b in prompt.buttons() if b.text() == "Discard edits and continue").click()
        else:
            prompt.close()

    def choose(dialog):
        dialog.guided_feedback.outcomes["better"].click()
        QTimer.singleShot(0, lambda: respond(False))
        dialog.continue_areas_button.click()
        assert dialog.isVisible() and not paused.launches
        QTimer.singleShot(0, lambda: respond(True))
        dialog.continue_areas_button.click()
        assert not dialog.review_recorded

    paused.inspect(choose)
    assert choices == ["Keep editing", "Keep editing"]
    assert len(paused.launches) == 1 and not paused.snapshot.visual_reviews


def test_stale_while_confirming_discard_keeps_viewer_open(paused, monkeypatch):
    from diffeoforge.desktop import pilot_same_areas

    def confirm(dialog):
        paused.bounded["next_stage"]["ledger_head"] = "0"*64
        return True

    def choose(dialog):
        dialog.guided_feedback.outcomes["better"].click()
        dialog.continue_areas_button.click()
        assert dialog.isVisible() and not dialog.continue_areas_button.isEnabled()
        assert dialog.guided_feedback.outcomes["better"].isChecked()
        dialog.close_button.click()

    monkeypatch.setattr(pilot_same_areas, "_discard_confirmed", confirm)
    paused.inspect(choose)
    assert not paused.launches
