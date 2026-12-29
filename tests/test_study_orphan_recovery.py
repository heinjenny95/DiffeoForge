"""A completed backend can outlive its study writer. No optimizer is launched here."""

import json
import shutil
from types import SimpleNamespace

import pytest
from test_reference_validation import _calibrated_project, _completed_parent_validation
from test_reference_validation_recovery import _hashes
from test_runs import abandon_prepared_run
from test_validation_iteration_budget import study_checkpoint

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_validation_recovery as recovery
from diffeoforge import reference_validation_study as validation
from diffeoforge import runs
from diffeoforge.cli import main
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.run_ownership import claim_run


class _SyntheticBackend:
    def __init__(self, request):
        self.request = request

    def run(self, *, event_callback=None):
        request = self.request
        if request.resume_source is None:
            run = runs.prepare_run(request.config_path, run_id=request.run_id)
        else:
            assert request.additional_iterations == 0
            run = runs.prepare_resume_run(request.resume_source, run_id=request.run_id)
        assert run == request.destination
        journal = run / "events.jsonl"
        abandon_prepared_run(run)
        started = json.loads(journal.read_bytes().splitlines()[-1])
        log = run / "logs/deformetrica.log"
        log.write_text(
            "----- Iteration: 4 -----\n"
            "Log-likelihood = -5.0 [ attachment = -4.0 ; regularity = -1.0 ]\n"
            "Tolerance threshold met. Stopping the optimization process.\n",
            encoding="utf-8",
        )
        template = next((run / "input/template").glob("*.vtk"))
        shutil.copyfile(template, run / "output/test__EstimatedParameters__Template_shape.vtk")
        for path in (run / "input/subjects").glob("*.vtk"):
            output = run / f"output/test__Reconstruction__shape__subject_{path.name}.vtk"
            shutil.copyfile(template, output)
        terminal = {
            "return_code": 0, "duration_seconds": 60.0, "checkpoint": runs._checkpoint_summary(run)
        }
        result = {
            "result_version": "0.2",
            "run_id": request.run_id,
            "status": "completed",
            "started_at": started["timestamp"],
            "ended_at": "2026-07-15T10:01:00Z",
            "command": started["command"],
            "backend_environment": started["backend_environment"],
            "execution_error": None,
            "convergence_rows": runs.parse_convergence(log, run / "logs/convergence.csv"),
            "convergence_sha256": runs._convergence_hashes(run),
            "outputs": runs._inventory_outputs(run),
            **terminal,
        }
        if request.resume_source is not None:
            result["resume"] = json.loads((run / runs.RESUME_PROVENANCE_PATH).read_bytes())
        (run / "result.json").write_text(json.dumps(result), encoding="utf-8")
        runs._append_event(journal, {"event": "completed", **terminal})
        return SimpleNamespace(completed=True)


def _crash_after_backend(event):
    if event["event"] == "backend_completed":
        raise SystemExit("study writer died")


def _holdout(tmp_path, monkeypatch):
    parent = _completed_parent_validation(tmp_path, monkeypatch)

    def trained_artifacts(run):
        template = run / "trained-model/estimated-template.vtk"
        points = run / "trained-model/estimated-control-points.txt"
        return (
            template, sha256_file(template), points, sha256_file(points),
            template.name, points.name,
        )

    monkeypatch.setattr(holdout, "_trained_model_artifacts", trained_artifacts)
    return holdout.create_reference_holdout_study(parent.study_directory)


@pytest.fixture
def orphan(tmp_path, monkeypatch, request):
    if getattr(request, "param", None) == "holdout":
        snapshot = _holdout(tmp_path, monkeypatch)
        runner = holdout.ReferenceHoldoutStudyRunner
        load = holdout.load_reference_holdout_study
    else:
        snapshot = validation.create_reference_validation_study(
            _calibrated_project(tmp_path), tmp_path / "study", resample_count=1,
        )
        runner = validation.ReferenceValidationStudyRunner
        load = validation.load_reference_validation_study
    root = snapshot.study_directory

    with pytest.raises(SystemExit, match="study writer died"):
        runner(root, controller_factory=_SyntheticBackend).run_all(
            event_callback=_crash_after_backend,
        )
    state = load(root).runs[0]
    assert state.status == "orphaned" and state.backend_status == "completed"
    return root, state, runner, tmp_path / "evidence.json"


@pytest.mark.parametrize("orphan", ["validation", "holdout"], indirect=True)
def test_orphan_adoption_preserves_attempt_and_releases_only_complete_report(orphan):
    root, state, runner, output = orphan
    before = _hashes(root)
    assert main([
        "reference-validation-evidence-export", str(root), "--run-id", state.run_id,
        "--output", str(output),
    ]) == 0
    assert before == _hashes(root)
    digest = sha256_file(output)
    with pytest.raises(validation.ReferenceValidationStudyError, match="pending or active"):
        recovery.adopt_reference_validation_evidence_recovery(root, output, expected_sha256=digest)

    # Finish the other planned runs. Trying to re-prepare attempt-01 would fail.
    with pytest.raises(ConfigurationError, match="already (completed|finished)"):
        runner(root, controller_factory=_SyntheticBackend).run_all()
    events = validation._load_events(root)
    assert sum(e.get("run_id") == state.run_id for e in events) == 1
    ledger = (root / "events.jsonl").read_bytes()
    original = _hashes(state.run_directory)
    assert main([
        "reference-validation-evidence-adopt", str(root), str(output), "--expect-sha256", digest,
    ]) == 0
    assert (root / "events.jsonl").read_bytes().startswith(ledger)
    assert _hashes(state.run_directory) == original
    completion, report = validation._load_events(root)[len(events):]
    assert report["event"] == "study_completed"
    assert completion["recovered_from_started_event_hash"] == events[1]["event_hash"]
    assert completion["attempt"] == 1 and completion["recovery_sha256"] == digest
    after = _hashes(root)
    adopted = recovery.adopt_reference_validation_evidence_recovery(
        root, output, expected_sha256=digest,
    )
    assert adopted.status == "completed" and adopted.runs[0].attempts == 1
    assert adopted.runs[0].evidence.run_id == state.run_id
    assert runner(root, controller_factory=pytest.fail).run_all() == adopted
    assert _hashes(root) == after


def test_recovery_rechecks_ownership_and_result_at_adoption(orphan):
    root, state, runner, output = orphan
    with claim_run(state.run_directory), pytest.raises(ConfigurationError, match="already in use"):
        recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
    assert not output.exists()
    recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
    digest = sha256_file(output)
    with pytest.raises(SystemExit, match="study writer died"):
        runner(root, controller_factory=_SyntheticBackend).run_all(
            event_callback=_crash_after_backend,
        )
    second = validation.load_reference_validation_study(root).runs[1]
    assert second.status == "orphaned"
    with pytest.raises(ConfigurationError, match="already completed"):
        runner(root, controller_factory=_SyntheticBackend).run_all()
    ledger = (root / "events.jsonl").read_bytes()

    def adopt():
        recovery.adopt_reference_validation_evidence_recovery(root, output, expected_sha256=digest)

    for run in (state, second):
        with claim_run(run.run_directory), pytest.raises(
            ConfigurationError, match="already in use",
        ):
            adopt()
    with validation.validation_study_writer_lock(root), pytest.raises(
        ConfigurationError, match="Another validation writer",
    ):
        adopt()
    result = state.run_directory / "result.json"
    result.write_bytes(result.read_bytes() + b" ")
    with pytest.raises(ConfigurationError, match="no longer matches"):
        adopt()
    assert (root / "events.jsonl").read_bytes() == ledger
    assert not (root / "report").exists()
    result.write_bytes(result.read_bytes()[:-1])
    adopt()
    current = validation.load_reference_validation_study(root)
    assert current.runs[0].status == "completed" and current.runs[1].status == "orphaned"
    assert current.assessment is None


def test_orphan_export_rejects_mismatched_results_and_artifacts(orphan):
    root, state, _, output = orphan
    run = state.run_directory
    result_path = run / "result.json"
    result = json.loads(result_path.read_bytes())
    for update in (
        {"run_id": "attempt-02"}, {"started_at": "unrelated"},
        {"execution_error": "backend failure"}, {"return_code": 1}, {"resume": {}},
        {"status": "interrupted"}, {"outputs": dict(result["outputs"], inventory_sha256="0" * 64)},
    ):
        result_path.write_text(json.dumps({**result, **update}), encoding="utf-8")
        with pytest.raises(ConfigurationError):
            recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
        assert not output.exists()
    result_path.write_text(json.dumps(result), encoding="utf-8")
    for path in (
        run / "output-inventory.json", next((run / "output").glob("*.vtk")),
        next((run / "input/subjects").glob("*.vtk")), state.config_path,
    ):
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        with pytest.raises(ConfigurationError):
            recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
        assert not output.exists()
        path.write_bytes(original)

    journal = run / "events.jsonl"
    events = [json.loads(line) for line in journal.read_bytes().splitlines()]
    token = run / "logs/backend-control-token"
    token.write_text("a" * 64, encoding="ascii")
    (run / "logs/backend-control.json").write_text(
        json.dumps({"state": "running", "session_empty": False}), encoding="utf-8",
    )
    events[1]["backend_token_sha256"] = sha256_file(token)
    for _ in range(2):
        journal.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        with pytest.raises(ConfigurationError, match="shutdown"):
            recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
        assert not output.exists()
        events[1].pop("backend_token_sha256", None)


def test_unclosed_execution_requires_checkpoint_recovery_before_continuation(tmp_path, monkeypatch):
    root = tmp_path / "study"
    output = tmp_path / "recovered.json"
    snapshot = validation.create_reference_validation_study(
        _calibrated_project(tmp_path), root, resample_count=1, maximum_iterations=10,
    )
    state = snapshot.runs[0]
    runner = validation.ReferenceValidationStudyRunner

    class Interrupted(_SyntheticBackend):
        def run(self, **kwargs):
            run = runs.prepare_run(self.request.config_path, run_id=self.request.run_id)
            abandon_prepared_run(run, checkpoint=study_checkpoint(run, 3))
            raise SystemExit("lost backend")

    with pytest.raises(SystemExit, match="lost backend"):
        runner(root, controller_factory=Interrupted).run_all()
    before = _hashes(root)
    with pytest.raises(ConfigurationError, match="terminal result.json"):
        recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
    with pytest.raises(ConfigurationError, match="checkpoint|budget"):
        runner(root, controller_factory=pytest.fail).run_all()
    assert _hashes(root) == before
    assert not output.exists()

    run = validation.load_reference_validation_study(root).runs[0].run_directory
    monkeypatch.setattr(runs, "require_container_stopped", lambda path: None)
    runs.recover_run(run, reason="synthetic interruption", confirm_process_stopped=True)
    original = _hashes(run)

    with pytest.raises(SystemExit, match="study writer died"):
        runner(root, controller_factory=_SyntheticBackend).run_all(
            event_callback=_crash_after_backend,
        )
    successor = validation.load_reference_validation_study(root).runs[0]
    assert successor.attempts == 2 and successor.run_directory.name == "attempt-02"
    prepared = json.loads((successor.run_directory / "manifest.json").read_bytes())
    assert prepared["effective_config"]["optimization"]["max_iterations"] == 10
    recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
    assert json.loads(output.read_bytes())["source"]["attempt"] == 2
    assert _hashes(run) == original


def test_result_before_backend_terminal_event_requires_reconciliation(orphan, monkeypatch):
    root, state, _, output = orphan
    run = state.run_directory
    journal = run / "events.jsonl"
    prefix = b"".join(journal.read_bytes().splitlines(keepends=True)[:-1])
    journal.write_bytes(prefix)
    before = _hashes(root)
    with pytest.raises(ConfigurationError, match="terminal state"):
        recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
    assert _hashes(root) == before
    assert not output.exists()
    monkeypatch.setattr(runs, "require_container_stopped", lambda path: None)
    monkeypatch.setattr(runs, "wsl_stopped", lambda distribution: True)
    result = runs.recover_run(
        run, reason="synthetic result before terminal event", confirm_process_stopped=True,
    )
    assert result["status"] == "completed"
    assert journal.read_bytes().startswith(prefix)
    recovery.export_reference_validation_evidence_recovery(root, state.run_id, output)
    assert json.loads(output.read_bytes())["source"]["attempt"] == 1
    assert sha256_file(run / "result.json") == before[str((run / "result.json").relative_to(root))]
