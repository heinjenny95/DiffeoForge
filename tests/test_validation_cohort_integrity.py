"""A frozen Validation Lab must never absorb later additions to a mesh glob."""

import shutil
from types import SimpleNamespace

import pytest
from test_reference_validation import (
    _calibrated_project,
    _completed_parent_validation,
    _CompletedController,
)

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_validation_metrics as metrics
from diffeoforge import reference_validation_study as study
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_validation import ValidationRunEvidence
from diffeoforge.scientific_csv import ordered_labels


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    return _calibrated_project(tmp_path_factory.mktemp("cohort-source"))


@pytest.fixture
def snapshot(source, tmp_path):
    return study.create_reference_validation_study(source, tmp_path / "study", resample_count=1)


def _holdout_mesh(snapshot):
    return snapshot.study_directory / "inputs" / "subjects" / snapshot.plan.heldout_subjects[0]


def test_cohort_name_comparison_is_reproducible_without_losing_spelling_or_count():
    names = ["Z.vtk", "a.vtk", "x2.vtk", "x10.vtk", "Straße.vtk", "STRASSE.vtk", "Ä.vtk"]
    expected = ["a.vtk", "STRASSE.vtk", "Straße.vtk", "x10.vtk", "x2.vtk", "Z.vtk", "Ä.vtk"]
    assert ordered_labels(names) == ordered_labels(reversed(names)) == expected
    assert ordered_labels([*names, "a.vtk"]) != expected
    assert ordered_labels(["z.vtk", *names[1:]]) != expected


@pytest.mark.parametrize("change", ["extra", "heldout", "missing", "changed"])
def test_frozen_resample_requires_exact_files_and_bytes(snapshot, change):
    root = snapshot.study_directory
    cohort = snapshot.plan.cohorts[-1]
    directory = root / "cohorts" / cohort.cohort_id
    mesh = directory / cohort.subject_filenames[0]
    if change == "extra":
        shutil.copyfile(mesh, directory / "extra.vtk")
    elif change == "heldout":
        shutil.copyfile(_holdout_mesh(snapshot), directory / _holdout_mesh(snapshot).name)
    else:
        # A normal study may hardlink cohort files to the master copies.
        mesh.unlink()
        if change == "changed":
            shutil.copyfile(_holdout_mesh(snapshot), mesh)
    with pytest.raises(study.ReferenceValidationStudyError, match="cohort"):
        study.load_reference_validation_study(root)


def test_cohort_tolerates_nonmesh_files(snapshot):
    root = snapshot.study_directory
    (root / "cohorts" / snapshot.runs[0].cohort_id / "note.log").write_text("ok")
    assert study.load_reference_validation_study(root) == snapshot


@pytest.mark.parametrize("when", ["run_started", "backend_completed"])
def test_cohort_rechecked_at_launch_and_before_metrics(snapshot, monkeypatch, when):
    root = snapshot.study_directory
    directory = root / "cohorts" / snapshot.runs[0].cohort_id
    launched = []

    def callback(event):
        if event["event"] == when:
            shutil.copyfile(_holdout_mesh(snapshot), directory / "added.vtk")

    class Controller(_CompletedController):
        def run(self, **kwargs):
            launched.append(self.request.run_id)
            return super().run(**kwargs)

    def forbid_collection(*args, **kwargs):
        pytest.fail("Changed cohort reached metric collection")

    monkeypatch.setattr(study, "collect_reference_validation_run_evidence", forbid_collection)
    runner = study.ReferenceValidationStudyRunner(root, controller_factory=Controller)
    with pytest.raises(study.ReferenceValidationStudyError, match="cohort"):
        runner.run_all(event_callback=callback)
    assert len(launched) == (0 if when == "run_started" else 1)
    assert not (root / study.VALIDATION_REPORT_JSON).exists()
    assert study._load_events(root)[-1]["event"] == "run_failed"
    with pytest.raises(study.ReferenceValidationStudyError, match="cohort"):
        runner.run_all()


def test_report_cannot_publish_after_cohort_changes(snapshot, monkeypatch):
    root = snapshot.study_directory
    directory = root / "cohorts" / snapshot.runs[0].cohort_id
    finished = []

    def collect(path, *, run_id, finalist_id, cohort_id, expected_subjects):
        return ValidationRunEvidence(
            run_id,
            finalist_id,
            cohort_id,
            True,
            True,
            0,
            0.1,
            0.1,
            1.0,
            subject_residual_p95=tuple((name, 0.1) for name in expected_subjects),
        )

    def callback(event):
        if event["event"] == "run_completed":
            finished.append(event["run_id"])
            if len(finished) == len(snapshot.runs):
                shutil.copyfile(_holdout_mesh(snapshot), directory / "extra.vtk")

    monkeypatch.setattr(study, "collect_reference_validation_run_evidence", collect)
    runner = study.ReferenceValidationStudyRunner(root, controller_factory=_CompletedController)
    with pytest.raises(study.ReferenceValidationStudyError, match="cohort"):
        runner.run_all(event_callback=callback)
    assert len(finished) == len(snapshot.runs)
    assert not (root / study.VALIDATION_REPORT_JSON).exists()
    (directory / "extra.vtk").unlink()
    assert runner.run_all(event_callback=callback).status == "completed"
    assert len(finished) == len(snapshot.runs)


def test_resumed_validation_rejects_foreign_subject_evidence(snapshot):
    root = snapshot.study_directory
    run = snapshot.runs[0]
    evidence = ValidationRunEvidence(
        run.run_id,
        run.finalist_id,
        run.cohort_id,
        True,
        True,
        0,
        0.1,
        0.1,
        1.0,
        subject_residual_p95=((_holdout_mesh(snapshot).name, 0.1),),
    )
    study._append_event(
        root,
        "run_completed",
        {
            "run_id": run.run_id,
            "run_directory": "fake-run",
            "evidence": evidence.as_manifest(),
        },
    )
    with pytest.raises(study.ReferenceValidationStudyError, match="cohort"):
        study.load_reference_validation_study(root)


def test_fixed_template_holdout_rejects_added_training_subject(tmp_path, monkeypatch):
    parent = _completed_parent_validation(tmp_path, monkeypatch)

    def trained(run_directory):
        directory = run_directory / "trained-model"
        mesh = directory / "estimated-template.vtk"
        points = directory / "estimated-control-points.txt"
        return mesh, sha256_file(mesh), points, sha256_file(points), mesh.name, points.name

    monkeypatch.setattr(holdout, "_trained_model_artifacts", trained)
    root = holdout.create_reference_holdout_study(parent.study_directory).study_directory
    name = parent.plan.training_subjects[0]
    shutil.copyfile(
        parent.study_directory / "inputs" / "subjects" / name,
        root / "inputs" / "heldout-subjects" / name,
    )
    with pytest.raises(holdout.ReferenceHoldoutStudyError, match="cohort"):
        holdout.load_reference_holdout_study(root)


def test_metrics_bind_staged_meshes_to_frozen_design(snapshot, monkeypatch):
    root = snapshot.study_directory
    cohort = snapshot.plan.cohorts[0]
    directory = root / "cohorts" / cohort.cohort_id
    name = cohort.subject_filenames[0]
    source = directory / name
    run = root / "attempt"
    staged = run / "input" / name
    staged.parent.mkdir(parents=True)
    shutil.copyfile(source, staged)
    output = run / "output" / f"atlas__Reconstruction__surface__subject_{name}.vtk"
    output.parent.mkdir()
    shutil.copyfile(source, output)
    record = {
        "role": "subject",
        "source_path": str(source),
        "staged_path": f"input/{name}",
        "geometry": {"bytes": staged.stat().st_size, "sha256": sha256_file(staged)},
    }
    report = SimpleNamespace(
        manifest={
            "inputs": [record],
            "effective_config": {
                "input": {
                    "directory": str(directory),
                    "template": str(root / "inputs" / "template" / snapshot.plan.template_filename),
                    "subject_pattern": "*.vtk",
                }
            },
        },
        inventory=[{"path": output.name}],
    )
    monkeypatch.setattr(metrics, "collect_run_report", lambda _: report)
    monkeypatch.setattr(
        metrics,
        "collect_reference_calibration_run_metrics",
        lambda _: SimpleNamespace(
            completed=True,
            converged=True,
            invalid_face_count=0,
            distortion_p95=0.1,
            runtime_seconds=1.0,
            atlas_path=None,
        ),
    )
    keys = dict(run_id="r", finalist_id="f", cohort_id="c")
    with pytest.raises(ConfigurationError, match="Missing reconstruction identity"):
        metrics.collect_reference_validation_run_evidence(run, **keys)
    evidence = report.inventory[0]
    evidence.update(sha256="0" * 64, bytes=output.stat().st_size)
    with pytest.raises(ConfigurationError, match="Surface changed"):
        metrics.collect_reference_validation_run_evidence(run, **keys)
    evidence["sha256"] = sha256_file(output)
    # The source glob contains other files. Only the staged inventory was registered.
    actual = metrics.collect_reference_validation_run_evidence(
        run, expected_subjects={name: sha256_file(staged)}, **keys
    )
    assert actual.subject_residual_p95[0][0] == name
    for expected in (
        {name: sha256_file(_holdout_mesh(snapshot))},
        {"another.vtk": sha256_file(staged)},
        {name: sha256_file(staged), "extra.vtk": sha256_file(staged)},
    ):
        with pytest.raises(ConfigurationError, match="cohort"):
            metrics.collect_reference_validation_run_evidence(
                run, expected_subjects=expected, **keys
            )
    report.manifest["inputs"].append(record)
    with pytest.raises(ConfigurationError, match="duplicate"):
        metrics.collect_reference_validation_run_evidence(run, **keys)
