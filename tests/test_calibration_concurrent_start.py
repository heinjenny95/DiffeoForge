"""Exercise ordinary calibration dispatch in separate processes with synthetic controllers."""

import multiprocessing
import os
import re
from contextlib import contextmanager
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_reference_calibration_study import _project

from diffeoforge import cli
from diffeoforge import reference_calibration_study as study

_SPAWN = multiprocessing.get_context("spawn")
_TIMEOUT = 90
_BUSY = "execution lock|already active|in progress"


def _run_desktop(root, entered, release):
    from diffeoforge.desktop.reference_calibration_dialog import _CalibrationStageWorker

    class Controller:
        def __init__(self, request):
            self.request = request

        def run(self, *, event_callback=None):
            entered.send(self.request.request_id)
            if not release.wait(_TIMEOUT):
                raise SystemExit("Parent did not release the synthetic controller")
            return SimpleNamespace(completed=False)

    with entered:
        runner = study.ReferenceCalibrationStudyRunner(root, controller_factory=Controller)
        worker = _CalibrationStageWorker(runner)
        worker.run()
        assert worker.error_message is None, worker.error_message


@contextmanager
def _active_desktop(root):
    parent, entered = _SPAWN.Pipe(duplex=False)
    release = _SPAWN.Event()
    process = _SPAWN.Process(target=_run_desktop, args=(root, entered, release))
    process.start()
    entered.close()
    try:
        assert parent.poll(_TIMEOUT), "Desktop controller did not start"
        request_id = parent.recv()
        start = study._load_events(root)[-1]
        assert start["event"] == "candidate_started" and start["request_id"] == request_id
        yield
    finally:
        release.set()
        parent.close()
        process.join(_TIMEOUT)
        if process.is_alive():
            process.kill()
            process.join(_TIMEOUT)
        assert process.exitcode == 0
    previous, terminal = study._load_events(root)[-2:]
    assert previous == start
    assert terminal["event"] == "candidate_interrupted"
    assert terminal["attempt"] == start["attempt"] == 1


@pytest.fixture
def controller_factory():
    factory = Mock()
    factory.return_value.run.return_value = SimpleNamespace(completed=False)
    return factory


def test_second_starter_cannot_launch_or_append(tmp_path, controller_factory, monkeypatch, capsys):
    from diffeoforge.desktop.reference_calibration_dialog import _CalibrationStageWorker

    root = tmp_path / "study"
    study.create_reference_calibration_study(_project(tmp_path), root, pilot_max_iterations=50)
    runner = partial(study.ReferenceCalibrationStudyRunner, controller_factory=controller_factory)
    monkeypatch.setattr(cli, "ReferenceCalibrationStudyRunner", runner)
    repeats = int(os.environ.get("DIFFEOFORGE_CALIBRATION_START_ATTEMPTS", "1"))
    assert repeats >= 1
    with _active_desktop(root):
        path = root / study.STUDY_EVENTS
        before = path.read_bytes()
        for _ in range(repeats):
            with pytest.raises(ValueError, match=_BUSY):
                runner(root).run_current_stage()
            controller_factory.assert_not_called()
            assert path.read_bytes() == before

        other_window = _CalibrationStageWorker(runner(root))
        other_window.run()
        assert other_window.is_finished and re.search(_BUSY, other_window.error_message or "")
        assert cli.main(["reference-calibration-study-run", str(root)]) == 2
        assert re.search(_BUSY, capsys.readouterr().err)
        controller_factory.assert_not_called()
        assert path.read_bytes() == before


def test_independent_study_can_start_while_first_is_running(tmp_path, controller_factory):
    config = _project(tmp_path)
    root, other = tmp_path / "study", tmp_path / "other"
    for directory in (root, other):
        study.create_reference_calibration_study(config, directory, pilot_max_iterations=50)
    with _active_desktop(root):
        runner = study.ReferenceCalibrationStudyRunner(other, controller_factory=controller_factory)
        result = runner.run_current_stage()
        controller_factory.assert_called_once()
        assert result.candidates[0].status == "interrupted"
        assert study._load_events(root)[-1]["event"] == "candidate_started"


def _race_starts(root, rendezvous, repeats):
    class Controller:
        def __init__(self, request):
            self.request = request

        def run(self, *, event_callback=None):
            # Keep ownership until the other starter either loses or also launches.
            rendezvous.wait()
            return SimpleNamespace(completed=False)

    try:
        for _ in range(repeats):
            runner = study.ReferenceCalibrationStudyRunner(root, controller_factory=Controller)
            rendezvous.wait()
            try:
                runner.run_current_stage()
            except ValueError as error:
                assert re.search(_BUSY, str(error)), error
                rendezvous.wait()
            rendezvous.wait()  # No next race until the previous owner released its lease.
    except BaseException:
        rendezvous.abort()
        raise


def test_simultaneous_starts_have_exactly_one_owner_per_round(tmp_path):
    root = tmp_path / "study"
    initial = study.create_reference_calibration_study(
        _project(tmp_path), root, pilot_max_iterations=50
    )
    repeats = int(os.environ.get("DIFFEOFORGE_CALIBRATION_START_ATTEMPTS", "1"))
    assert repeats >= 1
    rendezvous = _SPAWN.Barrier(2, timeout=_TIMEOUT)
    args = root, rendezvous, repeats
    contender = _SPAWN.Process(target=_race_starts, args=args)
    contender.start()
    try:
        _race_starts(*args)
    finally:
        contender.join(_TIMEOUT)
        if contender.is_alive():
            contender.kill()
            contender.join(_TIMEOUT)
    assert contender.exitcode == 0
    events = study._load_events(root)[initial.event_count:]
    assert [(e["event"], e["candidate_id"], e["attempt"]) for e in events] == [
        (kind, initial.candidates[0].candidate_id, attempt)
        for attempt in range(1, repeats + 1)
        for kind in ("candidate_started", "candidate_interrupted")
    ]
