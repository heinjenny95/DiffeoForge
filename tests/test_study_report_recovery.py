"""Interrupted publication must preserve both the frozen evidence and existing reports."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from test_reference_validation import (
    _calibrated_project,
    _completed_parent_validation,
    _CompletedController,
)

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_study_report as reports
from diffeoforge import reference_template_robustness as template
from diffeoforge import reference_validation_study as validation
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_validation import ValidationRunEvidence


def _trained_artifacts(run_directory):
    directory = run_directory / "trained-model"
    mesh = directory / "estimated-template.vtk"
    points = directory / "estimated-control-points.txt"
    return mesh, sha256_file(mesh), points, sha256_file(points), mesh.name, points.name


def _collect(directory, *, run_id, finalist_id, cohort_id, expected_subjects=()):
    return ValidationRunEvidence(
        run_id=run_id,
        finalist_id=finalist_id,
        cohort_id=cohort_id,
        completed=True,
        converged=True,
        invalid_face_count=0,
        external_residual_p95=0.1,
        distortion_p95=0.1,
        runtime_seconds=1.0,
        atlas_path=str(directory / "atlas.vtk"),
        subject_residual_p95=tuple((name, 0.1) for name in expected_subjects),
    )


def _study(module, tmp_path, monkeypatch):
    if module is validation:
        study = validation.create_reference_validation_study(
            _calibrated_project(tmp_path),
            tmp_path / "study",
            resample_count=1,
        )
        runner = validation.ReferenceValidationStudyRunner
    elif module is holdout:
        parent = _completed_parent_validation(tmp_path, monkeypatch)
        monkeypatch.setattr(holdout, "_trained_model_artifacts", _trained_artifacts)
        study = holdout.create_reference_holdout_study(parent.study_directory)
        runner = holdout.ReferenceHoldoutStudyRunner
    else:
        study = template.create_reference_template_robustness_study(
            Path(__file__).parents[1] / "examples/minimal-atlas.yaml",
            tmp_path / "study",
            start_count=2,
        )
        runner = template.ReferenceTemplateRobustnessRunner
        # Substitute the numerical comparison only. Keep report rendering and readback real.
        monkeypatch.setattr(
            template,
            "_assess",
            lambda *_: {
                "status": "failed_validity_gate",
                "pairwise_comparisons": [],
                "warnings": ["Synthetic comparison"],
                "next_step": "Inspect the arms.",
            },
        )
    monkeypatch.setattr(module, "collect_reference_validation_run_evidence", _collect)
    return runner(study.study_directory, controller_factory=_CompletedController)


def _assert_resume_once(module, runner):
    root = runner.study_directory
    previous = module._load_events(root)
    assert previous[-1]["event"] == "run_completed"
    completed = runner.run_all()
    assert completed.status == "completed"
    assert runner.run_all() == completed
    events = module._load_events(root)
    assert events[:-1] == previous
    assert events[-1]["event"] == "study_completed"
    for kind in ("report_json", "report_html"):
        assert sha256_file(root / events[-1][kind]) == events[-1][f"{kind}_sha256"]


@pytest.mark.parametrize(
    ("module", "missing"),
    [(validation, None), (holdout, ".html"), (template, ".json")],
    ids=["both-present", "json-only", "html-only"],
)
def test_retry_interrupted_completion(tmp_path, monkeypatch, module, missing):
    runner = _study(module, tmp_path, monkeypatch)
    append = module._append_event

    def interrupt(root, event, payload):
        if event == "study_completed":
            raise PermissionError("ledger unavailable")
        return append(root, event, payload)

    with monkeypatch.context() as patch:
        patch.setattr(module, "_append_event", interrupt)
        with pytest.raises(PermissionError, match="ledger unavailable"):
            runner.run_all()
    directory = runner.study_directory / "report"
    original = {path: path.read_bytes() for path in directory.iterdir()}
    assert {path.suffix for path in original} == {".json", ".html"}
    for path in original:
        if path.suffix == missing:
            path.unlink()
        else:
            os.utime(path, (1_500_000_000, 1_500_000_000))
    timestamps = {p: p.stat().st_mtime_ns for p in original if p.exists()}
    _assert_resume_once(module, runner)
    assert {p: p.read_bytes() for p in original} == original
    assert {p: p.stat().st_mtime_ns for p in timestamps} == timestamps


@pytest.mark.parametrize(
    "name", [validation.VALIDATION_REPORT_JSON, validation.VALIDATION_REPORT_HTML]
)
def test_conflicting_component_blocks_both_reports(tmp_path, monkeypatch, name):
    runner = _study(validation, tmp_path, monkeypatch)
    root = runner.study_directory
    conflict = root / name
    conflict.parent.mkdir(exist_ok=True)
    conflict.write_bytes(b"partial or foreign report")
    with pytest.raises(validation.ReferenceValidationStudyError, match="conflict"):
        runner.run_all()
    assert list(conflict.parent.iterdir()) == [conflict]
    assert conflict.read_bytes() == b"partial or foreign report"
    assert validation.load_reference_validation_study(root).status == "awaiting_report"


@pytest.mark.parametrize("denied", [".json", ".html"])
def test_access_denied_before_publication_is_retryable(tmp_path, monkeypatch, denied):
    runner = _study(template, tmp_path, monkeypatch)
    directory = runner.study_directory / "report"
    publish = reports._publish_exclusive

    def deny(source, destination):
        if destination.suffix == denied:
            raise PermissionError("report unavailable")
        publish(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(reports, "_publish_exclusive", deny)
        with pytest.raises(PermissionError, match="report unavailable"):
            runner.run_all()
    expected = [] if denied == ".json" else [".json"]
    assert [path.suffix for path in directory.iterdir()] == expected
    _assert_resume_once(template, runner)


@pytest.mark.parametrize("when", ["before-json", "after-html"])
def test_changes_during_publication_block_completion(tmp_path, monkeypatch, when):
    runner = _study(template, tmp_path, monkeypatch)
    root = runner.study_directory
    json_path = root / template.TEMPLATE_ROBUSTNESS_REPORT_JSON
    publish = reports._publish_exclusive

    def change_report(source, destination):
        if when == "before-json" and destination == json_path:
            json_path.write_bytes(b"other writer")
        publish(source, destination)
        if when == "after-html" and destination.suffix == ".html":
            json_path.write_bytes(b"other writer")

    monkeypatch.setattr(reports, "_publish_exclusive", change_report)
    with pytest.raises(template.ReferenceTemplateRobustnessError, match="conflict"):
        runner.run_all()
    assert json_path.read_bytes() == b"other writer"
    assert template._load_events(root)[-1]["event"] == "run_completed"


def test_bad_staged_html_does_not_publish_either_file(tmp_path, monkeypatch):
    runner = _study(template, tmp_path, monkeypatch)
    write = reports.write_text_safely

    def truncate(path, text, *, overwrite):
        write(path, text[:-1] if path.suffix == ".html" else text, overwrite=overwrite)

    with monkeypatch.context() as patch:
        patch.setattr(reports, "write_text_safely", truncate)
        with pytest.raises(template.ReferenceTemplateRobustnessError, match="conflict"):
            runner.run_all()
    assert not list((runner.study_directory / "report").iterdir())
    _assert_resume_once(template, runner)
