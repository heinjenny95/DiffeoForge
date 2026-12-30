"""Only measurements of the frozen local attempt may enter a study decision."""

import json
import shutil

import pytest
from test_holdout_journal_integrity import _replay
from test_reference_validation import _calibrated_project
from test_study_orphan_recovery import _SyntheticBackend
from test_width_manual_handoff import _train

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_validation_study as training
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_study_report import StudyEvidenceError


@pytest.fixture(scope="module", params=["training", "holdout"])
def partial(tmp_path_factory, request):
    root = tmp_path_factory.mktemp(request.param)
    study = training.create_reference_validation_study(
        _calibrated_project(root), root / "lab", resample_count=1,
    )
    load = training.load_reference_validation_study
    runner = training.ReferenceValidationStudyRunner
    if request.param == "holdout":
        parent = _train(study.study_directory)
        study = holdout.create_reference_holdout_study(parent.study_directory)
        load = holdout.load_reference_holdout_study
        runner = holdout.ReferenceHoldoutStudyRunner

    instance = runner(study.study_directory, controller_factory=_SyntheticBackend)

    def stop(event):
        if event["event"] == "run_completed":
            instance.request_cancel()

    snapshot = instance.run_all(event_callback=stop)
    assert snapshot.completed_run_count == 1
    assert snapshot.runs[0].evidence.external_residual_p95 > 0
    return snapshot, load, runner


@pytest.mark.parametrize("field", [
    "external_residual_p95", "subject_residual_p95", "distortion_p95",
    "converged", "invalid_face_count", "runtime_seconds", "legacy", "bool_as_count",
    "metric_version", "missing_metric",
])
def test_resealed_measurements_must_match_local_outputs(partial, field):
    snapshot, load, runner = partial
    root = snapshot.study_directory
    journal = root / training.VALIDATION_EVENTS
    original = journal.read_bytes()
    events = training._load_events(root)
    evidence = events[-1]["evidence"]
    if field == "metric_version":
        evidence["metric_version"] = "0.2"
    elif field == "missing_metric":
        del evidence["metric_version"]
    elif field == "legacy":
        events[-1].pop("core_artifact_sha256", None)
        evidence["external_residual_p95"] = 0.0
    elif field == "bool_as_count":
        evidence["invalid_face_count"] = False
    elif field == "subject_residual_p95":
        evidence[field] = dict.fromkeys(evidence[field], 0.0)
    elif field == "converged":
        evidence[field] = not evidence[field]
    else:
        evidence[field] += 1
    try:
        _replay(root, events)
        before = journal.read_bytes()
        with pytest.raises(StudyEvidenceError):
            load(root)
        with pytest.raises(StudyEvidenceError):
            runner(root, controller_factory=pytest.fail).run_all()
        assert journal.read_bytes() == before
        assert not (root / "report").exists()
    finally:
        journal.write_bytes(original)
    assert load(root) == snapshot


def test_changed_local_outputs_invalidate_prior_measurements(partial):
    from test_calibration_atlas_reference import _seal

    snapshot, load, _ = partial
    root = snapshot.study_directory
    run = snapshot.runs[0].run_directory
    assert load(root) == snapshot
    paths = [
        root / training.VALIDATION_EVENTS, run / "result.json", run / "output-inventory.json",
        *(run / "output").glob("*__Reconstruction__*.vtk"),
    ]
    originals = {path: path.read_bytes() for path in paths}
    try:
        # Keep the old residuals while supplying fully inventoried, exact reconstructions.
        for path in paths[3:]:
            name = path.name.split("__subject_")[1].removesuffix(".vtk")
            shutil.copyfile(run / "input/subjects" / name, path)
        _seal(run)
        events = training._load_events(root)
        events[-1]["core_artifact_sha256"] = training._run_core_artifact_hashes(run)
        _replay(root, events)
        with pytest.raises(StudyEvidenceError, match="measurement"):
            load(root)
    finally:
        for path, content in originals.items():
            path.write_bytes(content)
    assert load(root) == snapshot


def test_recovery_rechecks_measurements_before_appending(tmp_path):
    from diffeoforge import reference_validation_recovery as recovery

    root = tmp_path / "study"
    training.create_reference_validation_study(
        _calibrated_project(tmp_path), root, resample_count=1,
    )
    complete = training.ReferenceValidationStudyRunner(
        root, controller_factory=_SyntheticBackend,
    ).run_all()
    _replay(root, training._load_events(root)[:-2])
    journal = root / training.VALIDATION_EVENTS
    original = journal.read_bytes()
    receipt = recovery.export_reference_validation_evidence_recovery(
        root, complete.runs[-1].run_id, tmp_path / "recovery.json",
    )
    data = json.loads(receipt.read_bytes())
    assert data["metric_version"] == data["evidence"]["metric_version"] == "0.3"
    for level in (data, data["evidence"]):
        level["metric_version"] = "0.2"
        receipt.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(training.ReferenceValidationStudyError, match="version"):
            recovery.adopt_reference_validation_evidence_recovery(
                root, receipt, expected_sha256=sha256_file(receipt),
            )
        assert journal.read_bytes() == original
        level["metric_version"] = "0.3"
    data["evidence"]["external_residual_p95"] += 1.0
    receipt.write_text(json.dumps(data), encoding="utf-8")
    digest = sha256_file(receipt)
    receipt.with_suffix(".json.sha256").write_text(digest, encoding="ascii")
    with pytest.raises(training.ReferenceValidationStudyError, match="measurement"):
        recovery.adopt_reference_validation_evidence_recovery(
            root, receipt, expected_sha256=digest,
        )
    assert journal.read_bytes() == original
