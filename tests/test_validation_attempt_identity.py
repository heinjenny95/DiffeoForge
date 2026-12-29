"""Training attempts must agree with the frozen design and their local results."""

import json
import shutil

import pytest
from test_holdout_journal_integrity import _replay
from test_reference_validation import _calibrated_project
from test_reference_validation_recovery import _hashes
from test_study_orphan_recovery import _SyntheticBackend

from diffeoforge import reference_validation_study as validation
from diffeoforge.mesh import sha256_file


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    return _calibrated_project(tmp_path_factory.mktemp("source"))


def _partial(source, root, limit=10):
    validation.create_reference_validation_study(
        source, root, resample_count=1, maximum_iterations=limit,
    )
    runner = validation.ReferenceValidationStudyRunner(root, controller_factory=_SyntheticBackend)

    def stop_after_one(event):
        if event["event"] == "run_completed":
            runner.request_cancel()

    snapshot = runner.run_all(event_callback=stop_after_one)
    assert snapshot.completed_run_count == 1
    assert validation.load_reference_validation_study(root) == snapshot
    return snapshot.runs[0]


def _assert_blocked(root):
    before = _hashes(root)
    with pytest.raises(validation.ReferenceValidationStudyError):
        validation.load_reference_validation_study(root)
    with pytest.raises(validation.ReferenceValidationStudyError):
        validation.ReferenceValidationStudyRunner(root, controller_factory=pytest.fail).run_all(
            event_callback=pytest.fail,
        )
    assert _hashes(root) == before


@pytest.fixture(scope="module")
def partial_study(source, tmp_path_factory):
    root = tmp_path_factory.mktemp("training") / "study"
    _partial(source, root, limit=20)
    return root


@pytest.fixture
def journal(partial_study):
    # Keep the original absolute paths and restore the ledger after each replay.
    path = partial_study / validation.VALIDATION_EVENTS
    original = path.read_bytes()
    try:
        yield validation._load_events(partial_study)
    finally:
        path.write_bytes(original)


@pytest.mark.parametrize(("section", "field", "value"), [
    ("start", "run_id", "unknown"),
    ("start", "attempt", 2),
    ("start", "run_directory", "other/runs/attempt-01"),
    ("start", "finalist_id", "other"),
    ("start", "cohort_id", "other"),
    ("finish", "run_id", "unknown"),
    ("finish", "attempt", True),
    ("finish", "run_directory", "other/runs/attempt-01"),
    ("finish", "finalist_id", "other"),
    ("finish", "cohort_id", "other"),
    ("evidence", "run_id", "unknown"),
    ("evidence", "finalist_id", "other"),
    ("evidence", "cohort_id", "other"),
    ("evidence", "completed", False),
    ("evidence", "atlas_path", "other.vtk"),
])
def test_training_attempt_identity(partial_study, journal, section, field, value):
    _, start, finish = journal
    target = {"start": start, "finish": finish, "evidence": finish["evidence"]}[section]
    target[field] = value
    _replay(partial_study, journal)
    _assert_blocked(partial_study)


@pytest.mark.parametrize("order", [
    pytest.param((2,), id="completion-without-start"),
    pytest.param((2, 1), id="completion-before-start"),
    pytest.param((1, 1, 2), id="duplicate-start"),
    pytest.param((1, 2, 2), id="duplicate-completion"),
])
def test_training_attempt_order(partial_study, journal, order):
    _replay(partial_study, [journal[0], *(journal[index] for index in order)])
    _assert_blocked(partial_study)


def test_training_cannot_restart_a_completed_run(partial_study, journal):
    start = journal[1]
    successor = dict(
        start, attempt=2,
        run_directory=start["run_directory"].replace("attempt-01", "attempt-02"),
    )
    _replay(partial_study, [*journal, successor])
    _assert_blocked(partial_study)


@pytest.mark.parametrize("legacy", [False, True], ids=["intact-ledger", "archived"])
def test_training_rejects_another_budget_under_the_same_run_id(
    source, partial_study, tmp_path, legacy,
):
    root = tmp_path / "study"
    local = _partial(source, root, limit=10)
    donor = validation.load_reference_validation_study(partial_study).runs[0]
    assert local.run_id == donor.run_id
    if legacy:
        events = validation._load_events(root)
        events[-1].pop("core_artifact_sha256", None)
        _replay(root, events)
        assert validation.load_reference_validation_study(root).runs[0] == local
    local.run_directory.rename(tmp_path / "original")
    shutil.copytree(donor.run_directory, local.run_directory)
    _assert_blocked(root)


@pytest.mark.parametrize("field", ["model", "budget", "digest"])
def test_training_rejects_resealed_run_in_place(source, tmp_path, field):
    root = tmp_path / "study"
    run = _partial(source, root).run_directory
    path = run / "manifest.json"
    manifest = json.loads(path.read_bytes())
    config = manifest["effective_config"]
    if field == "model":
        config["model"]["noise_std"] *= 2
    elif field == "budget":
        config["optimization"]["max_iterations"] += 1
    else:
        manifest["source_config"]["sha256"] = "0" * 64
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (run / "manifest.sha256").write_text(sha256_file(path), encoding="ascii")
    events = validation._load_events(root)
    events[-1]["core_artifact_sha256"]["manifest.json"] = sha256_file(path)
    _replay(root, events)
    _assert_blocked(root)


def test_new_training_completion_binds_core_artifacts(source, tmp_path):
    root = tmp_path / "study"
    run = _partial(source, root).run_directory
    completion = validation._load_events(root)[-1]
    assert completion["core_artifact_sha256"] == {
        name: sha256_file(run / name)
        for name in ("manifest.json", "result.json", "output-inventory.json")
    }
    result = run / "result.json"
    result.write_bytes(result.read_bytes() + b"\n")
    _assert_blocked(root)
