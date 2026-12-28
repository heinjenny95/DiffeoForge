"""Journal identity and result verification for fixed-template holdout studies."""

import json
import shutil

import pytest
from test_reference_validation import _completed_parent_validation
from test_study_orphan_recovery import _SyntheticBackend
from test_study_report_recovery import _trained_artifacts

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_validation_recovery as recovery
from diffeoforge.mesh import sha256_file

LEDGER = "events.jsonl"


@pytest.fixture(scope="module")
def studies(tmp_path_factory):
    # Two designs share the training evidence, held-out meshes and run IDs.
    root = tmp_path_factory.mktemp("held")
    with pytest.MonkeyPatch.context() as patch:
        parent = _completed_parent_validation(root, patch).study_directory
        patch.setattr(holdout, "_trained_model_artifacts", _trained_artifacts)
        first = holdout.create_reference_holdout_study(parent, maximum_iterations=10)
        source = first.study_directory.rename(root / "first")
        second = holdout.create_reference_holdout_study(parent, maximum_iterations=20)
    assert first.study_id != second.study_id
    assert [r.run_id for r in first.runs] == [r.run_id for r in second.runs]
    return source, second.study_directory


def _partial(root):
    runner = holdout.ReferenceHoldoutStudyRunner(root, controller_factory=_SyntheticBackend)

    def stop_after_one(event):
        if event["event"] == "run_completed":
            runner.request_cancel()

    snapshot = runner.run_all(event_callback=stop_after_one)
    assert snapshot.completed_run_count == 1
    return snapshot.runs[0].run_directory


def _replay(root, events):
    # Rebuild an internally consistent chain, as in a restoration from backup.
    (root / LEDGER).unlink()
    for item in events:
        holdout._append_event(root, item["event"], {
            key: value for key, value in item.items()
            if key not in {"event", "sequence", "previous_hash", "event_hash", "recorded_at"}
        })
    assert len(holdout._load_events(root)) == len(events)


def test_swapped_valid_ledger_cannot_skip_a_holdout_run(studies, tmp_path):
    a, b = [shutil.copytree(source, tmp_path / source.name) for source in studies]
    _partial(a)
    shutil.copyfile(a / LEDGER, b / LEDGER)
    before = (b / LEDGER).read_bytes()
    assert holdout._load_events(a) == holdout._load_events(b)
    with pytest.raises(holdout.ReferenceHoldoutStudyError, match="ledger"):
        holdout.load_reference_holdout_study(b)
    with pytest.raises(holdout.ReferenceHoldoutStudyError, match="ledger"):
        holdout.ReferenceHoldoutStudyRunner(b, controller_factory=pytest.fail).run_all()
    assert not (b / "report").exists()
    assert (b / LEDGER).read_bytes() == before


@pytest.mark.parametrize("key", ["study_id", "parent_study_id", "manifest_sha256"])
def test_holdout_requires_every_creation_binding(studies, tmp_path, key):
    root = shutil.copytree(studies[0], tmp_path / "study")
    events = holdout._load_events(root)
    events[0][key] = "0" * 64
    _replay(root, events)
    with pytest.raises(holdout.ReferenceHoldoutStudyError, match="ledger"):
        holdout.load_reference_holdout_study(root)


@pytest.mark.parametrize("damage", ["missing", "result", "inventory", "output", "input"])
def test_completed_holdout_needs_the_local_immutable_results(studies, tmp_path, damage):
    root = shutil.copytree(studies[0], tmp_path / "study")
    run = _partial(root)
    if damage == "missing":
        run.rename(tmp_path / "elsewhere")
    elif damage == "result":
        # Still valid JSON with the same lifecycle and inventory.
        path = run / "result.json"
        path.write_bytes(path.read_bytes() + b"\n")
    elif damage == "inventory":
        (run / "output-inventory.json").unlink()
    elif damage == "output":
        next((run / "output").glob("*Reconstruction*")).write_bytes(b"edited")
    else:
        next((run / "input/control-points").glob("*.txt")).write_bytes(b"0 0 0\n")
    before = (root / LEDGER).read_bytes()
    with pytest.raises(holdout.ReferenceHoldoutStudyError):
        holdout.ReferenceHoldoutStudyRunner(root, controller_factory=pytest.fail).run_all()
    assert before == (root / LEDGER).read_bytes()


@pytest.mark.parametrize("field", ["run_id", "attempt", "run_directory", "evidence", "atlas"])
def test_holdout_completion_must_match_declared_attempt(studies, tmp_path, field):
    root = shutil.copytree(studies[0], tmp_path / "study")
    _partial(root)
    events = holdout._load_events(root)
    finish = events[-1]
    if field == "evidence":
        finish[field]["finalist_id"] = "other"
    elif field == "atlas":
        finish["evidence"]["atlas_path"] = str(root / "foreign.vtk")
    else:
        finish[field] = 2 if field == "attempt" else "other"
    _replay(root, events)
    with pytest.raises(holdout.ReferenceHoldoutStudyError):
        holdout.load_reference_holdout_study(root)


def test_legacy_holdout_rejects_another_configuration_under_the_same_run_id(studies, tmp_path):
    a, b = [shutil.copytree(source, tmp_path / source.name) for source in studies]
    run_a = _partial(a)
    run_b = _partial(b)
    events = holdout._load_events(b)
    events[-1].pop("core_artifact_sha256", None)
    _replay(b, events)
    assert holdout.load_reference_holdout_study(b).completed_run_count == 1
    run_b.rename(tmp_path / "original")
    shutil.copytree(run_a, run_b)
    with pytest.raises(holdout.ReferenceHoldoutStudyError):
        holdout.load_reference_holdout_study(b)


def test_verified_completed_archive_remains_readable_without_new_digests(studies, tmp_path):
    root = shutil.copytree(studies[0], tmp_path / "study")
    _partial(root)
    snapshot = holdout.ReferenceHoldoutStudyRunner(
        root, controller_factory=_SyntheticBackend,
    ).run_all()
    assert snapshot.status == "completed" and all(r.attempts == 1 for r in snapshot.runs)
    events = holdout._load_events(root)
    for event in events:
        event.pop("core_artifact_sha256", None)
    _replay(root, events)
    before = (root / LEDGER).read_bytes()
    assert holdout.ReferenceHoldoutStudyRunner(
        root, controller_factory=pytest.fail,
    ).run_all().status == "completed"
    assert (root / LEDGER).read_bytes() == before


def test_recovered_completion_rechecks_local_artifacts(studies, tmp_path):
    root = shutil.copytree(studies[0], tmp_path / "study")
    snapshot = holdout.ReferenceHoldoutStudyRunner(
        root, controller_factory=_SyntheticBackend,
    ).run_all()
    run = snapshot.runs[-1]
    _replay(root, holdout._load_events(root)[:-2])
    output = recovery.export_reference_validation_evidence_recovery(
        root, run.run_id, tmp_path / "recovery.json",
    )
    recovered = recovery.adopt_reference_validation_evidence_recovery(
        root, output, expected_sha256=sha256_file(output),
    )
    assert recovered.status == "completed"
    path = run.run_directory / "result.json"
    assert json.loads(path.read_bytes())["status"] == "completed"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(holdout.ReferenceHoldoutStudyError):
        holdout.load_reference_holdout_study(root)
