"""A deliberate correction shortcut is separate from rating, saving and approval."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_full_review_comparisons import model, wait
from test_pilot_region_feedback import patch

from diffeoforge import pilot_regions
from diffeoforge.guided_feedback import correction_warning_reasons


@pytest.fixture
def review(tmp_path, monkeypatch, request):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
    from diffeoforge.desktop.reference_calibration_dialog import (
        CalibrationCandidateViewerDialog,
        CalibrationQcPair,
    )

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(PreviewMeshLoader, "request_paths", lambda *_a, **_kw: None)
    target = "subject.vtk"
    pair = CalibrationQcPair("current", target, tmp_path / target, tmp_path / "fit.vtk",
                             True, "0" * 64, "1" * 64)
    alternative = replace(pair, pair_id="previous", reconstruction_path=tmp_path / "previous.vtk",
                          reconstruction_sha256="2" * 64)
    other = replace(pair, pair_id="other", reconstruction_path=tmp_path / "other.vtk",
                    reconstruction_sha256="3" * 64)
    reference = dict(target=target, method="varifold", candidate_id="previous")
    marks = [patch(pair.original_sha256, version=pilot_regions.EDIT_VERSION, purpose="problem",
                   center=[x, 0.1, 0.0], radius=0.1) for x in (-0.5, 0, 0.5)]
    data = dict(comparison=reference, choices=[], problem_regions={target: marks},
                comparison_reconstruction_path=str(alternative.reconstruction_path),
                comparison_reconstruction_sha256=alternative.reconstruction_sha256)
    case = getattr(request, "param", "conflict")
    if case == "no_comparison":
        data["comparison"] = None
    quality = dict(numerical_selection_suitable=case == "clean", no_new_intersection_flags=False)
    metrics = dict(invalid_face_count=0, completed=True, subject_reconstruction_count=1,
                   attachment_comparison=dict(subjects={target: dict(regional_quality=quality)}))
    candidate = SimpleNamespace(candidate_id="current", run_directory=tmp_path, status="completed",
                                metrics=metrics)
    warnings = None if case == "ineligible" else correction_warning_reasons(candidate)
    viewer = CalibrationCandidateViewerDialog(
        tmp_path, candidate, pairs=(pair,), compact_review=True, guided_feedback_context=data,
        alternative_pairs=((False, "Starting fit", alternative), (False, "Other", other)),
        correction_warning_reasons=warnings, read_only=case == "read_only",
        common_model=case == "common", joint_transfer=case == "joint")
    viewer.problem_regions = {target: marks}
    viewer.resize(840, 620)
    viewer.show()
    original = model(pair.original_path, pair.original_sha256, True)
    current = model(pair.reconstruction_path, pair.reconstruction_sha256, True)
    viewer._pair_loaded(0, (original, current))
    wait(app, lambda: viewer.canvas.comparison_ready)
    try:
        yield SimpleNamespace(app=app, viewer=viewer, pair=pair, target=target, marks=marks,
                              original=original, current=current, warnings=warnings)
    finally:
        viewer.close()
        viewer.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("review", ["conflict", "clean"], indirect=True)
def test_three_saved_red_areas_support_explicit_selection_on_settled_preview(review):
    viewer = review.viewer
    shortcut = viewer.use_for_correction_button
    assert not shortcut.isVisible() and not viewer.use_for_correction
    viewer.guided_feedback.outcomes["better"].click()
    wait(review.app, lambda: shortcut.isEnabled() and viewer.canvas.comparison_ready)
    assert shortcut.isVisible() and shortcut.text() == "Use this fit and prepare correction"
    assert not shortcut.isDefault() and not shortcut.autoDefault()
    assert viewer.correction_warning.isVisible()
    assert "including the whole surface · Run separately" in viewer.correction_warning.text()
    assert viewer.fail_button.text() == "Save review only"
    if review.warnings:
        assert "surface-intersection" in viewer.correction_warning.text()
    else:
        assert "surface-intersection" not in viewer.correction_warning.text()
    assert not viewer.review_recorded and not viewer.use_for_correction
    shortcut.click()
    assert viewer.use_for_correction and viewer.review_recorded and not viewer.review_passed
    assert viewer.subject_decisions == {review.target: "fail"}
    decision = viewer.guided_feedback_decision
    assert decision["outcome"] == "better"
    assert decision["display_scopes"] == {review.target: "preview"}
    assert decision["problem_regions"] == {review.target: review.marks}
    assert not viewer.keep_as_plan_b and not viewer._guided_feedback_only


@pytest.mark.parametrize("action", ["fail_button", "feedback", "complete_button", "close_button"])
def test_ordinary_decisions_never_request_preparation(review, action):
    viewer = review.viewer
    viewer.guided_feedback.outcomes["better"].click()
    wait(review.app, lambda: viewer.use_for_correction_button.isEnabled())
    button = viewer.guided_feedback.save if action == "feedback" else getattr(viewer, action)
    button.click()
    assert not viewer.isVisible() and not viewer.use_for_correction
    assert viewer.review_passed == (action == "complete_button")
    assert viewer._guided_feedback_only == (action == "feedback")


def test_region_and_feedback_changes_gate_the_shortcut(review):
    viewer = review.viewer
    shortcut = viewer.use_for_correction_button
    controls = viewer.guided_feedback
    for outcome in ("same", "unsure", "worse"):
        controls.outcomes[outcome].click()
        assert not shortcut.isVisible()
    controls.outcomes["better"].click()
    wait(review.app, lambda: shortcut.isEnabled())
    for issue in ("alignment", "topology", "view", "gap", "position"):
        controls.symptom.setCurrentIndex(controls.symptom.findData(issue))
        assert not shortcut.isVisible()
    controls.symptom.setCurrentIndex(controls.symptom.findData("unsure"))
    assert shortcut.isVisible()
    for change in (dict(purpose="fixed"), dict(purpose="preserve"), dict(symptom="topology"),
                   dict(source_sha256="f" * 64)):
        viewer.problem_regions[review.target] = [*review.marks, dict(review.marks[0], **change)]
        viewer._update_review_progress()
        assert not shortcut.isVisible()
        viewer._choose_correction()
        assert not viewer.use_for_correction
    viewer._set_reviewed_regions(review.target, [])
    viewer._update_review_progress()
    assert not shortcut.isVisible() and not viewer.review_recorded


@pytest.mark.parametrize(
    "review", ["ineligible", "read_only", "common", "joint", "no_comparison"], indirect=True)
def test_unrelated_viewers_do_not_offer_an_individual_correction(review):
    assert review.viewer._correction_action is None and not review.viewer.use_for_correction


def test_only_the_rated_comparison_can_support_the_shortcut(review):
    viewer = review.viewer
    saved = viewer.saved_comparison
    saved.toggle.click()
    for index in (1, 0):
        saved.choice.setCurrentIndex(index)
        pair = saved.choice.currentData()
        saved._loaded(pair.pair_id, (review.original,
                      model(pair.reconstruction_path, pair.reconstruction_sha256, True)))
        wait(review.app, lambda: saved.full_comparison_ready and viewer.canvas.comparison_ready)
        viewer.guided_feedback.outcomes["better"].click()
        wait(review.app, lambda: saved.full_comparison_ready and viewer.canvas.comparison_ready)
        assert viewer.use_for_correction_button.isEnabled() == (index == 0)
        assert ("hide the comparison" in viewer.correction_warning.text()) == (index == 1)
    viewer.use_for_correction_button.click()
    assert viewer.use_for_correction and viewer.guided_feedback_decision["comparison_displayed"]


def test_stale_reconstruction_cannot_be_chosen_for_correction(review):
    viewer = review.viewer
    viewer._pair_loaded(0, (review.original, replace(review.current, sha256="d" * 64)))
    wait(review.app, lambda: viewer.canvas.comparison_ready)
    viewer.guided_feedback.outcomes["better"].click()
    wait(review.app, lambda: viewer.canvas.comparison_ready)
    viewer._choose_correction()
    assert not viewer.use_for_correction and not viewer.review_recorded
