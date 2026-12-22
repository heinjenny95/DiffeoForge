"""Exercise saved pilot decisions and immutable recovery with synthetic runs only."""

import hashlib
import json
import multiprocessing
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_run_execution_races import _running
from test_run_ownership import _events, _files
from test_runs import write_run_config

from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge import runs
from diffeoforge.cli import main
from diffeoforge.desktop.reference_prelaunch import DesktopReferenceLaunchRequest
from diffeoforge.mesh import sha256_file
from diffeoforge.result_report import collect_run_report


@pytest.mark.parametrize("during_checks", [False, True], ids=["fit", "checks"])
def test_cancel_reopen_and_resume_only_unfinished_work(tmp_path, monkeypatch, during_checks):
    pytest.importorskip("PySide6")
    from pilot_view_helpers import wait_pilot_view
    from test_guided_pilot import run_batch
    from test_pilot_dead_end_journeys import dialog_for
    from test_pilot_shared_first import new_pilot
    from test_reference_calibration_study import _CompletedController

    # Save the Current decision before the other method starts.
    runner = study.ReferenceCalibrationStudyRunner
    run_stage = runner.run_current_stage

    def current_only(self, **kwargs):
        return run_stage(self, **dict(kwargs, candidate_ids={"guided-current"}))

    with monkeypatch.context() as first:
        first.setattr(runner, "run_current_stage", current_only)
        pilot = run_batch(new_pilot(tmp_path), monkeypatch)
    root = pilot.study_directory
    current, varifold = pilot.candidates
    subject = guided.record(pilot)["target"]
    reviewed = study.record_reference_calibration_candidate_review(
        root, candidate_id=current.candidate_id, approved=False, reviewed_subjects=(subject,),
        subject_decisions={subject: "fail"}, display_scopes={subject: "preview"},
        anatomical_notes="Synthetic projection missing.",
    )
    saved = _files(current.run_directory)
    attempts = []
    cancelled = []
    slot_errors = []
    measure = study.collect_reference_calibration_run_metrics

    def collect(run):
        if during_checks and not cancelled:
            dialog.cancel_button.click()
        return measure(run)

    monkeypatch.setattr(study, "collect_reference_calibration_run_metrics", collect)

    class Controller(_CompletedController):
        def request_cancel(self):
            cancelled.append(self.request.destination)
            return True

        def run(self, *, event_callback=None):
            attempts.append(self.request.destination)
            assert self.request.config_path == varifold.config_path
            if not during_checks and len(attempts) == 1:
                self.request.destination.mkdir(parents=True)
                (self.request.destination / "partial.log").write_bytes(b"partial output")
                dialog.cancel_button.click()
                return SimpleNamespace(completed=False)
            with monkeypatch.context() as patch:
                _use_synthetic_backend(patch)
                run = runs.prepare_run(self.request.config_path, run_id=self.request.run_id)
                assert run == self.request.destination
                assert runs.execute_run(run) == 0
            return SimpleNamespace(completed=True)

    for attempt, expected in enumerate(("interrupted", "completed"), start=1):
        previous = (root / study.STUDY_EVENTS).read_bytes()
        app, dialog = dialog_for(reviewed, monkeypatch)
        try:
            assert (root / study.STUDY_EVENTS).read_bytes() == previous
            assert dialog.snapshot.candidates[1].attempts == attempt - 1
            assert dialog.snapshot.visual_reviews == {current.candidate_id: False}
            assert dialog.start_button.isVisible() and dialog.start_button.isEnabled()
            if attempt == 2:
                label = "Resume checks on saved fit" if during_checks else "Retry Varifold"
                assert label in dialog.start_button.text()
            queued = []
            monkeypatch.setattr(dialog._thread_pool, "start", queued.append)
            dialog.start_button.click()
            dialog.start_button.click()
            assert len(queued) == 1
            worker = queued[0]
            worker.runner._controller_factory = Controller
            # PySide reports slot exceptions through sys.excepthook even if the
            # worker itself succeeds and the persisted result looks correct.
            with monkeypatch.context() as signals:
                signals.setattr(sys, "excepthook", lambda _, error, tb: slot_errors.append(error))
                worker.run()
                wait_pilot_view(dialog, timeout=40)
            if slot_errors:
                raise slot_errors[0]
            latest = dialog.snapshot.candidates[1]
            assert latest.status == expected, latest.error
            assert (root / study.STUDY_EVENTS).read_bytes().startswith(previous)
            assert len(attempts) == (1 if during_checks else attempt)
            assert cancelled == attempts[:1]
            if attempt == 1:
                stopped = _files(attempts[0])
        finally:
            dialog._worker = None
            dialog.close()
            app.processEvents()

    reopened = study.load_reference_calibration_study(root)
    completed, retried = reopened.candidates
    assert completed.run_directory == current.run_directory and completed.attempts == 1
    assert _files(current.run_directory) == saved
    assert retried.attempts == 2 and retried.run_directory == attempts[-1]
    assert _files(attempts[0]) == stopped
    launches = retried.run_directory.parent / "launches"
    assert launches.read_text().splitlines() == [retried.run_directory.name]
    starts = [event for event in study._load_events(root) if event["event"] == "candidate_started"]
    assert [(e["candidate_id"], e["attempt"], e["qualification_only"]) for e in starts] == [
        (current.candidate_id, 1, False),
        (varifold.candidate_id, 1, False),
        (varifold.candidate_id, 2, during_checks),
    ]
    if during_checks:
        assert retried.metrics["qualification_resumed_without_fitting"] is True
        assert "pipeline_wall_seconds" not in retried.metrics
    else:
        assert attempts[0] != attempts[1]
        assert "qualification_resumed_without_fitting" not in retried.metrics
    assert reopened.status == "awaiting_review"
    assert reopened.visual_reviews == {current.candidate_id: False}
    assert reopened.subject_decisions == {current.candidate_id: {subject: "fail"}}
    assert reopened.visual_display_scopes == {current.candidate_id: {subject: "preview"}}
    assert reopened.visual_review_notes == {current.candidate_id: "Synthetic projection missing."}
    assert reopened.review_journal_hashes == reviewed.review_journal_hashes
    assert not reopened.selected_candidate_ids


_BACKEND = """
import hashlib, json, sys
from pathlib import Path

run = Path(sys.argv[1])
with (run.parent / "launches").open("a") as audit:
    print(run.name, file=audit)
state = run / "output" / "deformetrica-state.p"
previous = state.read_bytes() if state.exists() else b""
state.write_bytes(previous + run.name.encode("ascii"))
print("------ Iteration: 1 ------")
print("Log-likelihood = -10 ; attachment = -8 ; regularity = -2")
token = (run / "logs/backend-control-token").read_bytes()
(run / "logs/backend-control.json").write_text(json.dumps({
    "state": "completed", "session_empty": True, "backend_return_code": 0,
    "token_sha256": hashlib.sha256(token).hexdigest(),
    "boot_id": "synthetic", "identity": {"start_ticks": 1}
}))
"""


def _use_synthetic_backend(patch):
    build = runs.build_command

    def command(config, path):
        argv = (sys.executable, "-I", "-c", _BACKEND, str(path), "engine/backend_control.py")
        return replace(build(config, path), argv=argv)

    def probe(_config):
        # Preserve the native preparation and CPU settings. Replace only the executable.
        patch.setattr(runs, "build_command", command)
        return {
            "probe_status": "synthetic",
            "packages": {"deformetrica": "4.3.0"},
            "probe_numerical_environment": {"MKL_DEBUG_CPU_TYPE": None},
        }

    patch.setattr(runs, "ensure_launcher_available", lambda config: None)
    patch.setattr(runs, "_probe_backend_environment", probe)


def _desktop_loses_result(request, gate):
    from test_desktop_reference_execution_worker import _run

    publish = runs._write_json_atomic_exclusive

    def fail_result(path, payload):
        if path.name == "result.json":
            # The child has exited, but the desktop still owns the run and its inventory.
            gate.wait()
            gate.wait()
            raise OSError("synthetic result publication failure")
        return publish(path, payload)

    with pytest.MonkeyPatch.context() as patch:
        _use_synthetic_backend(patch)
        patch.setattr(runs, "_write_json_atomic_exclusive", fail_result)
        code, events, stderr = _run(request)
        assert code == 1, (events[-1], stderr)
        assert events[-1].payload["outcome"] == "failed"
        assert "synthetic result publication failure" in events[-1].payload["message"]
        assert events[-1].payload["result_sha256"] is None


def test_cli_rejects_busy_desktop_run_then_recovers_and_resumes(tmp_path, monkeypatch, capsys):
    config = write_run_config(tmp_path)
    source = tmp_path / "runs" / "desktop"
    successor = source.with_name("successor")
    request = DesktopReferenceLaunchRequest(
        request_id="synthetic-desktop", config_path=config, run_id=source.name,
        destination=source, expected_config_sha256=sha256_file(config),
        launcher_type="native", launcher_executable="deformetrica",
        launcher_engine=None, launcher_image=None,
    )
    recover = ["recover", str(source), "--reason", "lost terminal publication"]
    confirmed = [*recover, "--confirm-process-stopped"]
    resume = ["resume", str(source), "--run-id", successor.name, "--prepare-only"]
    launches = source.parent / "launches"
    _use_synthetic_backend(monkeypatch)
    spawn = multiprocessing.get_context("spawn")
    gate = spawn.Barrier(2, timeout=90)
    worker = spawn.Process(target=_desktop_loses_result, args=(request, gate))
    with _running(worker):
        gate.wait()
        assert [row["event"] for row in _events(source)] == ["prepared", "started"]
        assert not (source / "result.json").exists()
        inventory = (source / "output-inventory.json").read_bytes()
        partial = _files(source)
        for action in (["execute", str(source)], confirmed, resume):
            assert main(action) == 2
            assert "already in use" in capsys.readouterr().err
            assert _files(source) == partial and not successor.exists()
        gate.wait()
    assert worker.exitcode == 0
    assert main(recover) == 2
    assert "--confirm-process-stopped" in capsys.readouterr().err
    assert _files(source) == partial
    assert main(confirmed) == 0
    assert (source / "output-inventory.json").read_bytes() == inventory
    assert [row["event"] for row in _events(source)] == ["prepared", "started", "interrupted"]
    recovered = collect_run_report(source)
    assert all(check.status == "pass" for check in recovered.checks)
    assert recovered.result["return_code"] is None
    assert recovered.result["recovery"]["process_stopped_confirmed"] is True
    assert recovered.result["recovery"]["reason"] == "lost terminal publication"
    assert recovered.result["convergence_rows"] == 1
    assert recovered.result["checkpoint"]["sha256"] == hashlib.sha256(b"desktop").hexdigest()

    frozen = _files(source)
    assert main(confirmed) == 2
    assert main(["execute", str(source)]) == 2
    assert main(resume) == 0
    assert launches.read_text().splitlines() == ["desktop"]
    assert not (successor / runs.EXECUTION_CHECKPOINT_PATH).exists()
    assert main(["execute", str(successor)]) == 0
    assert launches.read_text().splitlines() == ["desktop", "successor"]
    assert [row["event"] for row in _events(successor)] == ["prepared", "started", "completed"]
    report = collect_run_report(successor)
    assert all(check.status == "pass" for check in report.checks)
    link = report.result["resume"]
    assert link == json.loads((successor / runs.RESUME_PROVENANCE_PATH).read_bytes())
    assert link["source_run"]["run_id"] == source.name
    for key in ("source_manifest", "source_result", "source_output_inventory"):
        assert link[key]["sha256"] == sha256_file(source / link[key]["path"])
    assert link["checkpoint"]["sha256"] == recovered.result["checkpoint"]["sha256"]
    assert (successor / runs.RESUME_CHECKPOINT_PATH).read_bytes() == b"desktop"
    assert (successor / runs.EXECUTION_CHECKPOINT_PATH).read_bytes() == b"desktopsuccessor"
    assert _files(source) == frozen
