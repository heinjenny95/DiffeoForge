"""CLI completion depends on the sealed action, even when a child says awaiting_review."""

import json
import subprocess
import sys
from functools import partial
from types import SimpleNamespace

import pytest
from test_pilot_adaptive_run import action as action
from test_pilot_adaptive_run import prepare_real_batch
from test_reference_calibration_study import _CompletedController

from diffeoforge import cli
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

COMMAND = "reference-calibration-study-run"


@pytest.fixture
def calibration(action, monkeypatch):
    """Run the CLI, adaptive loop and durable journals with a synthetic child dispatcher."""
    first = adaptive.prepare(action.arguments)
    first.plan.qc_recalibration_source = None
    monkeypatch.setattr(cli, "load_reference_calibration_study",
                        study.load_reference_calibration_study)
    monkeypatch.setattr(study, "_mesh_filters_ready", lambda _: True)

    def runner(root):
        backend = action.Runner(root)
        command = study.ReferenceCalibrationStudyRunner(root)

        def stage(*, event_callback):
            return adaptive.run(backend, event_callback)

        command.run_current_stage = stage
        return command

    monkeypatch.setattr(cli, "ReferenceCalibrationStudyRunner", runner)
    return first


def test_real_cli_rejects_malformed_native_output(tmp_path, monkeypatch, capsys):
    """Exercise the ordinary runner, study reload, event journal and ledger on disk."""
    snapshot = prepare_real_batch(tmp_path, monkeypatch)
    root = snapshot.study_directory
    launches = []

    class Backend(_CompletedController):
        def run(self, **kwargs):
            result = super().run(**kwargs)
            launches.append(self.request.destination)
            (self.request.destination / "result.json").write_text("[]")
            return result

    monkeypatch.setattr(cli, "ReferenceCalibrationStudyRunner",
                        partial(study.ReferenceCalibrationStudyRunner, controller_factory=Backend))
    for flags in ([], ["--complete"]):
        assert cli.main([COMMAND, str(root), *flags]) == 1
        assert len(launches) == 1
        reopened = study.load_reference_calibration_study(root)
        assert reopened.status == "awaiting_review"
        assert reopened.candidates[0].status == "completed"
        finish = adaptive._current_finish(study._load_events(root))
        assert finish["completion_reason"] == "invalid_evidence"
        assert policy.load_ledger(finish["ledger"]).held == 100
        assert "result.json" in capsys.readouterr().err
    process = subprocess.run(
        [sys.executable, "-m", "diffeoforge", COMMAND, str(root), "--complete"],
        capture_output=True, timeout=90, **hidden_windows_process_kwargs(),
    )
    assert process.returncode == 1 and b"result.json" in process.stderr


@pytest.mark.parametrize("failure", ["missing", "corrupt", "preparation"])
def test_failed_action_blocks_followup_and_reopen(calibration, action, monkeypatch, capsys,
                                                 failure):
    def fail(*args):
        if failure == "missing":
            raise FileNotFoundError("missing result.json")
        if failure == "corrupt":
            raise KeyError("joint_measurements")
        raise ValueError("unavailable basis")

    if failure == "preparation":
        monkeypatch.setattr(adaptive, "_next_child", fail)
    else:
        monkeypatch.setattr(native, "stage_receipt", fail)
    root = calibration.study_directory
    followup = root.parent / "followup"
    for flags in ([], [], ["--complete"]):
        code = cli.main([COMMAND, str(root), *flags])
        if code == 0:
            followup.touch()
        assert not followup.exists()
        assert code == 1
        output = capsys.readouterr()
        assert output.err and "record visual QC" not in output.out
        assert calibration.status == "awaiting_review"
        assert action.launches == [100]
    finish = adaptive._current_finish(study._load_events(root))
    assert finish["held_iterations"] == (0 if failure == "preparation" else 100)
    assert finish["completion_reason"] == (
        "preparation_failed" if failure == "preparation" else "invalid_evidence"
    )


@pytest.mark.parametrize("pause", [True, False])
def test_verified_adaptive_review_succeeds_after_reopen(calibration, action, pause, monkeypatch):
    if pause:
        runner = action.Runner(calibration.study_directory)
        runner.pause_after_first_adaptive_stage = True
        adaptive.run(runner)
        assert adaptive.presentation(calibration)["review_pause"]
    else:
        action.errors[0] = 0.0001
        assert cli.main([COMMAND, str(calibration.study_directory)]) == 0
    assert cli.main([COMMAND, str(calibration.study_directory), "--complete"]) == 0
    assert action.launches == [100] and not calibration.visual_reviews
    inspect = native.inspect_field
    monkeypatch.setattr(native, "inspect_field", lambda *args: dict(
        inspect(*args), native_receipt_sha256="0" * 64,
    ))
    assert cli.main([COMMAND, str(calibration.study_directory), "--complete"]) == 1
    assert action.launches == [100]


def test_unsettled_completed_candidate_is_not_a_review_pause(calibration, action):
    root = calibration.study_directory
    adaptive.authorize_launch(root, study._verify_manifest(root),
                              calibration.candidates[0].candidate_id)
    calibration.status = "awaiting_review"
    calibration.candidates[0].status = "completed"
    assert cli.main([COMMAND, str(root), "--complete"]) == 1
    assert not action.launches


def test_qualified_negative_assessment_still_returns_success(calibration, action, monkeypatch):
    receipt = native.stage_receipt
    monkeypatch.setattr(native, "stage_receipt", lambda *args: dict(
        receipt(*args), outside_error=100.0,
    ))
    root = calibration.study_directory
    assert cli.main([COMMAND, str(root)]) == 0
    assert action.launches == [100] and not calibration.visual_reviews
    assert adaptive.finished_reference(calibration) == action.seed


def test_expired_before_dispatch_is_not_cancellation(calibration, action, monkeypatch):
    mark = adaptive.marker(calibration.attachment_comparison)
    monkeypatch.setattr(policy.time, "time", lambda: mark["contract"]["deadline"] + 1)
    root = calibration.study_directory
    assert cli.main([COMMAND, str(root)]) == 1
    assert not action.launches
    assert adaptive._current_finish(study._load_events(root))["completion_reason"] == "deadline"


@pytest.mark.parametrize("failure", [False, True])
def test_legacy_journals_still_distinguish_completed_policy_and_failed_preparation(
    calibration, action, monkeypatch, failure,
):
    root = calibration.study_directory
    append = study._append_event

    def legacy(root, event, payload):
        if event == "adaptive_fit_finished":
            payload = {k: v for k, v in payload.items() if k != "completion_reason"}
        return append(root, event, payload)

    def refuse(*args):
        raise ValueError("unavailable basis")

    monkeypatch.setattr(study, "_append_event", legacy)
    if failure:
        monkeypatch.setattr(adaptive, "_next_child", refuse)
    else:
        action.errors[0] = 0.0001
    adaptive.run(action.Runner(root))
    saved = (root / study.STUDY_EVENTS).read_bytes()
    assert "completion_reason" not in json.loads(saved.splitlines()[-1])
    assert cli.main([COMMAND, str(root), "--complete"]) == int(failure)
    assert (root / study.STUDY_EVENTS).read_bytes() == saved


@pytest.mark.parametrize("deadline", [False, True])
@pytest.mark.parametrize("settled", [False, True])
def test_only_user_cancellation_exits_130(calibration, action, monkeypatch, deadline, settled):
    class Timer:
        def __init__(self, _seconds, callback):
            self.fire = callback

        def start(self):
            timers.append(self)

        def cancel(self):
            pass

    timers = []
    monkeypatch.setattr(adaptive, "threading", SimpleNamespace(Timer=Timer))
    dispatch = action.Runner.run_current_stage

    def stop(runner, *, event_callback, candidate_ids):
        result = dispatch(runner, event_callback=event_callback, candidate_ids=candidate_ids)
        if deadline:
            timers[-1].fire()
        else:
            runner.request_cancel()
        if not settled:
            result.candidates[0].status = "interrupted"
            event_callback(dict(event="candidate_interrupted", error="interrupted"))
        return result

    monkeypatch.setattr(action.Runner, "run_current_stage", stop)
    root = calibration.study_directory
    assert cli.main([COMMAND, str(root)]) == (int(not settled) if deadline else 130)
    finish = adaptive._current_finish(study._load_events(root))
    assert finish["completion_reason"] == ("deadline" if deadline else "cancelled")
    assert cli.main([COMMAND, str(root), "--complete"]) == (0 if deadline and settled else 1)
    assert action.launches == [100]
    state = policy.load_ledger(finish["ledger"])
    assert state.held == (0 if settled else 100)
    assert state.spent == (100 if settled else 0)
