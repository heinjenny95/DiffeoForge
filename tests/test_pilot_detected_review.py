"""Inspection overlays show the original automatic brushes without editing a review."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_fit_preference_dialog import wait
from test_pilot_auto_regions import _mesh
from test_pilot_region_feedback import patch
from test_reference_calibration_dialog import _model

from diffeoforge import pilot_auto_correction, pilot_regions
from diffeoforge.pilot_adaptive_fit import digest
from diffeoforge.reconstruction_feedback import bind


@pytest.fixture
def review(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
    from diffeoforge.desktop.reference_calibration_dialog import CalibrationQcPair

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(PreviewMeshLoader, "request_paths", lambda *_a, **_kw: None)
    target = "specimen.vtk"
    pair = CalibrationQcPair("subject", target, tmp_path / target, tmp_path / "fit.vtk",
                             True, "0" * 64, "0" * 64)
    candidate = SimpleNamespace(candidate_id="guided-varifold", label="Varifold",
                                run_directory=tmp_path, status="completed",
                                metrics={"invalid_face_count": 0})
    seed = _mesh(n=20)
    brush = patch(pair.original_sha256, version=pilot_regions.EDIT_VERSION,
                  center=[0.25, 0.5, 0.0], radius=0.15, purpose="problem")
    brush["reconstruction"] = bind(brush, seed)
    source = dict(version=pilot_auto_correction.VERSION, source_sha256=pair.original_sha256,
                  marks_sha256=digest([brush]), reconstruction_sha256=seed.sha256)
    info = dict(target=target, screen_trials_spent=3, strategy=dict(automatic_regions=source),
                feedback=dict(target=target, regions=[brush]))
    return app, candidate, pair, info


def test_real_review_uses_snapshot_and_keeps_the_manual_editor_separate(
    review, tmp_path, monkeypatch,
):
    from PySide6.QtWidgets import QWidget

    from diffeoforge.desktop.pilot_detected_areas import DetectedArea
    from diffeoforge.desktop.reference_calibration_dialog import (
        CalibrationCandidateViewerDialog,
        ReferenceCalibrationDialog,
    )

    app, candidate, pair, info = review
    initial = deepcopy(info)
    manual = {pair.label: [patch(pair.original_sha256, center=[0.6, 0.5, 0.0])]}
    snapshot = SimpleNamespace(
        attachment_comparison={"guided": info}, visual_review_notes={}, feature_observations={},
        visual_display_scopes={}, problem_regions={}, candidates=(candidate,))
    window = QWidget()
    window._view_closed = window._review_saving = False
    window.study_directory = tmp_path
    window._individual_checkpoint = lambda: False
    models = _model(pair.original_path), _model(pair.reconstruction_path)
    seen = []

    def inspect(viewer):
        viewer.show()
        toggle = viewer.show_detected_areas
        assert toggle.isHidden()
        viewer._pair_loaded(0, models)
        wait(app, lambda: viewer.canvas.comparison_ready)
        areas = (DetectedArea((0.25, 0.5, 0.0), 0.15),)
        assert toggle.isVisible() and toggle.text() == "Show detected areas"
        assert toggle.isChecked() and viewer.canvas._detected_areas == areas
        toggle.click()
        assert not viewer.canvas._detected_areas
        viewer._pair_loaded((0, "detail"), models)
        assert not toggle.isChecked() and not viewer.canvas._detected_areas
        toggle.click()
        assert viewer.canvas._detected_areas == areas
        viewer.show_original.click()
        assert not toggle.isEnabled()
        viewer.show_original.click()
        assert toggle.isEnabled() and toggle.isChecked()
        viewer._load_selected(0)
        assert toggle.isHidden() and not viewer.canvas._detected_areas
        viewer._pair_loaded(0, models)
        assert viewer.canvas._detected_areas == areas
        assert viewer.problem_regions == manual and not viewer.review_recorded
        seen.append(True)
        viewer.reject()

    monkeypatch.setattr(CalibrationCandidateViewerDialog, "exec", inspect)
    try:
        ReferenceCalibrationDialog._candidate_prepared(
            window, (tmp_path, candidate),
            (snapshot, (pair,), {}, (), {"problem_regions": deepcopy(manual)}))
        assert seen and info == initial
    finally:
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("invalid", ["optional", "hash", "path", "changed", "manual"])
def test_unrelated_or_changed_geometry_never_gets_a_detected_overlay(review, tmp_path, invalid):
    from diffeoforge.desktop.reference_calibration_dialog import CalibrationCandidateViewerDialog

    app, candidate, pair, info = review
    original = _model(pair.original_path)
    if invalid == "optional":
        pair = replace(pair, required=False)
    elif invalid == "hash":
        original = replace(original, sha256="d" * 64)
    elif invalid == "path":
        original = replace(original, path=tmp_path / "different.vtk")
    elif invalid == "changed":
        info["feedback"]["regions"][0]["radius"] = 0.8
    elif invalid == "manual":
        info["strategy"]["matched_manual_regions"] = info["strategy"].pop("automatic_regions")
    viewer = CalibrationCandidateViewerDialog(
        tmp_path, candidate, pairs=(pair,), compact_review=True, detected_area_source=info)
    try:
        viewer.show()
        viewer._pair_loaded(0, (original, _model(pair.reconstruction_path)))
        assert viewer.show_detected_areas.isHidden()
        assert not viewer.canvas._detected_areas and not viewer.review_recorded
    finally:
        viewer.close()
        viewer.deleteLater()
        app.processEvents()
