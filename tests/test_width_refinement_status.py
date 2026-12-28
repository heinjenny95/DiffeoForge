"""An archived decision cannot approve new widths. Only the new pilot can."""

import json

import pytest
import yaml
from test_width_manual_handoff import (
    CHOICE,
    _review,
    _select,
    _SyntheticFit,
    boundary,
    pilot,
    seven_fits,
)

from diffeoforge import cli
from diffeoforge import reference_calibration_study as calibration
from diffeoforge.config import load_config
from diffeoforge.desktop.project_review import DesktopEngine, review_project
from diffeoforge.reference_validation import build_reference_validation_plan
from diffeoforge.reference_width_refinement import create_reference_width_refinement_study

# The synthetic, file-backed pilot is shared with the handoff contract.
__all__ = ["boundary", "pilot", "seven_fits"]


def _recommendation(path):
    return load_config(path)["project"]["parameter_provenance"]["recommendation"]


def _status(snapshot, capsys, expected):
    root = snapshot.study_directory
    reopened = calibration.load_reference_calibration_study(root)
    assert reopened.width_refinement == snapshot.width_refinement
    assert reopened.width_refinement["status"] == expected
    for option, parse in (("--json", json.loads), ("--yaml", yaml.safe_load)):
        capsys.readouterr()
        assert cli.main(["reference-calibration-study-status", str(root), option]) == 0
        assert parse(capsys.readouterr().out)["width_refinement"] == snapshot.width_refinement


def test_new_configs_keep_the_decision_only_as_history(boundary, tmp_path, capsys):
    parent, sensitivity = boundary
    bundle = tmp_path / "width"
    planned = create_reference_width_refinement_study(
        parent.study_directory, sensitivity, bundle, pilot_max_iterations=7,
    )
    old = _recommendation(bundle / "seed/atlas-width-refinement.yaml")["calibration_result"]
    for path in (bundle / "seed/pilot/atlas.yaml", *(c.config_path for c in planned.candidates)):
        recommendation = _recommendation(path)
        assert recommendation["calibration_plan"]["status"] == "planned_not_executed"
        assert "calibration_result" not in recommendation
    reviewed = review_project(
        planned.candidates[0].config_path, DesktopEngine.DEFORMETRICA_REFERENCE,
    )
    assert any("not executed" in item.value for item in reviewed.parameters)
    assert not any("researcher-selected" in item.value for item in reviewed.parameters)
    assert "planned — not executed" in reviewed.report_path.read_text(encoding="utf-8")
    # Earlier bundles accidentally retained a decision bound to the old plan.
    config = load_config(reviewed.config_path)
    config["project"]["parameter_provenance"]["recommendation"]["calibration_result"] = old
    legacy = reviewed.config_path.with_name("legacy.yaml")
    legacy.write_text(yaml.safe_dump(config), encoding="utf-8")
    previous = review_project(legacy, DesktopEngine.DEFORMETRICA_REFERENCE)
    assert not any("researcher-selected" in item.value for item in previous.parameters)
    assert "planned — not executed" in previous.report_path.read_text(encoding="utf-8")
    _status(planned, capsys, "planned_not_executed")
    history = planned.width_refinement["history"]
    assert history["decision_event_hash"] == old["decision_event_hash"]
    assert planned.width_refinement["selected_candidate_id"] is None
    candidate = planned.candidates[0].candidate_id
    event = {"stage_id": "attachment", "candidate_id": candidate, "attempt": 1}
    calibration._append_event(planned.study_directory, "candidate_started", event)
    running = calibration.load_reference_calibration_study(planned.study_directory)
    _status(running, capsys, "running")
    calibration._append_event(planned.study_directory, "candidate_interrupted", event)
    interrupted = calibration.load_reference_calibration_study(planned.study_directory)
    _status(interrupted, capsys, "interrupted")
    assert interrupted.width_refinement["selected_candidate_id"] is None


def test_only_new_manual_choice_reaches_width_summary_and_report(pilot, capsys):
    _status(pilot, capsys, "awaiting_visual_review")
    rejected = _review(pilot, CHOICE, approved=False)
    assert rejected.width_refinement["visual_reviews"] == {CHOICE: False}
    assert rejected.width_refinement["selected_candidate_id"] is None
    approved = _review(pilot, CHOICE)
    _status(approved, capsys, "awaiting_selection")
    assert approved.width_refinement["selected_candidate_id"] is None
    advanced, _ = _select(pilot, CHOICE)
    _status(advanced, capsys, "confirmed")
    assert advanced.width_refinement["selected_candidate_id"] == CHOICE
    for _ in range(3):
        stage = calibration.ReferenceCalibrationStudyRunner(
            pilot.study_directory, controller_factory=_SyntheticFit,
        ).run_current_stage()
        candidate = stage.candidates[0].candidate_id
        _review(stage, candidate)
        advanced, _ = _select(stage, candidate)
    assert advanced.status == "completed"
    _status(advanced, capsys, "confirmed")
    current = advanced.width_refinement
    decision = _recommendation(advanced.final_config_path)["calibration_result"]
    assert decision["decision_event_hash"] != current["history"]["decision_event_hash"]
    assert decision["selected_candidate_ids"]["attachment"] == current["selected_candidate_id"]
    downstream = build_reference_validation_plan(advanced.final_config_path, resample_count=1)
    # The YAML binds the declared plan, the next Lab replays all later overlays.
    assert decision["plan_fingerprint"] == pilot.plan.fingerprint
    assert downstream.calibration_plan_fingerprint == advanced.plan.fingerprint
    assert json.loads(advanced.report_json_path.read_bytes())["width_refinement"] == current
    assert current["summary"] in advanced.report_html_path.read_text(encoding="utf-8")
    reviewed = review_project(advanced.final_config_path, DesktopEngine.DEFORMETRICA_REFERENCE)
    assert any("researcher-selected" in item.value for item in reviewed.parameters)
    html = reviewed.report_path.read_text(encoding="utf-8").split("<pre>")[0]
    assert f"pilot completed — decision {decision['decision_event_hash'][:12]}" in html


def test_pilot_dialog_shows_the_same_review_status(pilot, monkeypatch):
    pytest.importorskip("PySide6")
    from pilot_view_helpers import wait_pilot_view
    from PySide6.QtWidgets import QApplication, QLabel

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = ReferenceCalibrationDialog(pilot.study_directory)
    try:
        window.show()
        wait_pilot_view(window)
        assert pilot.width_refinement["summary"] in {
            label.text() for label in window.findChildren(QLabel) if label.isVisible()
        }
    finally:
        window.close()
        app.processEvents()
