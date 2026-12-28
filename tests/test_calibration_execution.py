"""An ordinary calibration owns its whole stage, including the last callback."""

import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_pilot_execution_recovery import lose_writer_after_native
from test_qualification_resume import cancelled_fixture
from test_reference_calibration_study import _afk_runner, _CompletedController, _metrics
from test_runs import abandon_prepared_run

from diffeoforge import pilot_execution_recovery as recovery
from diffeoforge import reference_calibration_study as study
from diffeoforge import runs
from diffeoforge.run_ownership import claim_run


def test_desktop_cannot_enter_during_start_checks_or_stage_publication(tmp_path, monkeypatch):
    from diffeoforge.desktop.reference_calibration_dialog import _CalibrationStageWorker

    owner = _afk_runner(tmp_path, monkeypatch)
    root = owner.study_directory
    factory = Mock()
    factory.return_value.run.return_value = SimpleNamespace(completed=False)
    seen = set()

    def contend(name):
        if name in seen:
            return
        seen.add(name)
        before = (root / study.STUDY_EVENTS).read_bytes()
        other = study.ReferenceCalibrationStudyRunner(root, controller_factory=factory)
        worker = _CalibrationStageWorker(other)
        worker.run()
        assert worker.is_finished and "execution lock" in (worker.error_message or "")
        assert (root / study.STUDY_EVENTS).read_bytes() == before
        factory.assert_not_called()

    collect = study.collect_reference_calibration_run_metrics

    def checks(path):
        contend("checks")
        return collect(path)

    monkeypatch.setattr(study, "collect_reference_calibration_run_metrics", checks)
    result = owner.run_current_stage(event_callback=lambda event: contend(event["event"]))
    assert result.status == "awaiting_review"
    assert seen == {"candidate_started", "checks", "candidate_completed", "stage_awaiting_review"}
    assert all(c.attempts == 1 and c.status == "completed" for c in result.candidates)
    assert not (root / recovery.LOCK).exists()


def test_cancel_releases_only_after_interruption_is_recorded(tmp_path, monkeypatch):
    class Cancel:
        def __init__(self, request):
            self.cancelled = False

        def request_cancel(self):
            self.cancelled = True

        def run(self, **kwargs):
            assert runner.request_cancel() and self.cancelled
            return SimpleNamespace(completed=False)

    runner = _afk_runner(tmp_path, monkeypatch, controller=Cancel)
    root = runner.study_directory
    held = []

    def observe(event):
        held.append((event["event"], (root / recovery.LOCK / "owner.json").is_file()))

    first = runner.run_current_stage(event_callback=observe)
    assert held == [("candidate_started", True), ("candidate_interrupted", True)]
    assert not (root / recovery.LOCK).exists()
    assert first.candidates[0].status == "interrupted"
    retry = study.ReferenceCalibrationStudyRunner(root, controller_factory=_CompletedController)
    second = retry.run_current_stage(candidate_ids={first.candidates[0].candidate_id})
    assert second.candidates[0].status == "completed" and second.candidates[0].attempts == 2


@pytest.mark.parametrize("when", ["before_request", "before_acquiring"])
def test_unresolved_start_blocks_entire_study_even_without_marker(tmp_path, monkeypatch, when):
    factory = Mock()
    runner = _afk_runner(tmp_path, monkeypatch, controller=factory)
    root = runner.study_directory
    snapshot = study.load_reference_calibration_study(root)
    first, other = snapshot.candidates[:2]
    write = recovery.writer

    def lose_owner():
        study._append_event(root, "candidate_started", dict(
            stage_id=snapshot.current_stage.stage_id, candidate_id=first.candidate_id,
            attempt=1, run_directory="runs/missing", request_id="other-window",
        ))

    @contextmanager
    def race(directory):
        if when == "before_acquiring":
            lose_owner()
        with write(directory):
            yield

    if when == "before_request":
        lose_owner()
    monkeypatch.setattr(recovery, "writer", race)
    with pytest.raises(study.ReferenceCalibrationStudyError, match="unfinished"):
        runner.run_current_stage(candidate_ids={other.candidate_id})
    factory.assert_not_called()
    events = study._load_events(root)
    assert [e["candidate_id"] for e in events if e["event"] == "candidate_started"] == [
        first.candidate_id
    ]


def test_lost_ordinary_writer_preserves_lock_and_needs_verified_native_exit(tmp_path, monkeypatch):
    source, project = tmp_path / "source", tmp_path / "ordinary"
    source.mkdir()
    project.mkdir()
    _, original, _ = cancelled_fixture(source, monkeypatch)
    factory = Mock()
    runner = _afk_runner(project, monkeypatch, controller=factory)
    root = runner.study_directory
    initial = study.load_reference_calibration_study(root)
    lost, run, offer = lose_writer_after_native(initial, original)
    before = (root / study.STUDY_EVENTS).read_bytes()
    with claim_run(run):
        # The controller is gone, but the numerical child still has its run lease.
        assert recovery.inspect(lost) is None
        with pytest.raises(ValueError, match="in use"):
            recovery.recover(root, offer)
        with pytest.raises(study.ReferenceCalibrationStudyError, match="execution lock"):
            runner.run_current_stage()
    control = run / "logs/backend-control.json"
    original_control = control.read_bytes()
    control.write_text(json.dumps({**json.loads(original_control), "session_empty": False}))
    assert recovery.inspect(lost) is None
    with pytest.raises(ValueError):
        recovery.recover(root, offer)
    assert (root / study.STUDY_EVENTS).read_bytes() == before
    control.write_bytes(original_control)
    journal = run / "events.jsonl"
    initial_journal = journal.read_bytes()
    events = [json.loads(row) for row in initial_journal.splitlines()]
    events[1]["backend_token_sha256"] = "0" * 64
    journal.write_text("\n".join(map(json.dumps, events)))
    assert recovery.inspect(lost) is None
    journal.write_bytes(initial_journal)
    from diffeoforge import result_report

    monkeypatch.setattr(result_report, "collect_run_report", lambda *_: SimpleNamespace(
        result=dict(status="completed", return_code=0), checks=[]))
    monkeypatch.setattr(study, "collect_reference_calibration_run_metrics",
                        lambda *_: _metrics(run / "atlas.vtk"))
    recovered = recovery.recover(root, offer)
    assert recovered.candidates[0].status == "interrupted"
    done = runner.run_current_stage(candidate_ids={offer["candidate"]})
    assert done.candidates[0].metrics["qualification_resumed_without_fitting"]
    assert done.candidates[0].run_directory == run
    assert not (root / recovery.LOCK).exists()
    factory.assert_not_called()


def test_worker_death_blocks_other_candidates_until_backend_stops(tmp_path, monkeypatch):
    starts = []

    class LostWorker:
        def __init__(self, request):
            self.request = request

        def run(self, **kwargs):
            run = runs.prepare_run(self.request.config_path, run_id=self.request.run_id)
            assert run == self.request.destination
            starts.append(run)
            abandon_prepared_run(run)
            raise RuntimeError("Worker pipe lost")

    runner = _afk_runner(tmp_path, monkeypatch, controller=LostWorker)
    root = runner.study_directory
    with pytest.raises(ValueError, match="backend"):
        runner.run_current_stage()
    assert len(starts) == 1
    current = study.load_reference_calibration_study(root)
    assert current.candidates[0].status == "failed"
    other = current.candidates[1]
    with pytest.raises(ValueError, match="backend"):
        runner.run_current_stage(candidate_ids={other.candidate_id})
    assert len(starts) == 1

    # A user-confirmed recovery of an abandoned native run has no return code.
    run = starts[0]
    monkeypatch.setattr(runs, "require_container_stopped", lambda path: None)
    with pytest.raises(ValueError, match="confirm-process-stopped"):
        runs.recover_run(run, reason="lost worker")
    runs.recover_run(run, reason="lost worker", confirm_process_stopped=True)
    retry = study.ReferenceCalibrationStudyRunner(root, controller_factory=_CompletedController)
    done = retry.run_current_stage(candidate_ids={current.candidates[0].candidate_id})
    assert done.candidates[0].status == "completed" and done.candidates[0].attempts == 2
    assert done.candidates[1].attempts == 0
