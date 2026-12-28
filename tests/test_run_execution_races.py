"""Synchronize real execution attempts at the prepared, live and stopping boundaries."""

import hashlib
import json
import multiprocessing
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from threading import BrokenBarrierError
from unittest.mock import Mock

import pytest
import run_execution_backend as backend
from test_runs import write_run_config

import diffeoforge.runs as runs
from diffeoforge.backends import CommandSpec
from diffeoforge.config import ConfigurationError
from diffeoforge.result_report import collect_run_report

_SPAWN = multiprocessing.get_context("spawn")
_TIMEOUT = 90

# The subprocess records every launch outside the evidence directory. Bind the
# checkpoint and shutdown receipt to the exact token seen at process startup.
_BACKEND = str(Path(backend.__file__).resolve())


def test_cancel_waits_for_readable_windows_command(tmp_path, monkeypatch):
    monkeypatch.setattr(backend, "_WINDOWS", True)
    command = Mock()
    command.read_bytes.side_effect = [
        FileNotFoundError(), PermissionError(), PermissionError(),
        b'{"operation": "cancel", "token": "current"}',
    ]
    backend.wait_for_cancel(command, b"current", tmp_path / "release")
    assert command.read_bytes.call_count == 4


def test_cancel_does_not_hide_persistent_windows_denial(tmp_path, monkeypatch):
    monkeypatch.setattr(backend, "_WINDOWS", True)
    command = Mock()
    command.read_bytes.side_effect = PermissionError("locked")
    with pytest.raises(PermissionError, match="locked"):
        backend.wait_for_cancel(command, b"current", tmp_path / "release")
    assert 1 < command.read_bytes.call_count <= 11


def test_cancel_stops_waiting_on_release(tmp_path, monkeypatch):
    monkeypatch.setattr(backend, "_WINDOWS", True)
    release = tmp_path / "release"

    def locked():
        release.touch()
        raise PermissionError

    command = Mock()
    command.read_bytes.side_effect = locked
    with pytest.raises(SystemExit, match="test aborted"):
        backend.wait_for_cancel(command, b"current", release)
    command.read_bytes.assert_called_once()


def test_missing_cancel_command_keeps_publication_deadline(tmp_path, monkeypatch):
    clock = Mock()
    clock.monotonic.side_effect = [0, 0, 90]
    monkeypatch.setattr(backend, "time", clock)
    command = tmp_path / "backend-cancel.json"
    with pytest.raises(TimeoutError, match="backend-cancel"):
        backend.wait_for_cancel(command, b"current", tmp_path / "release")
    clock.sleep.assert_called_once()


@pytest.mark.parametrize("windows, error", [(False, PermissionError), (True, OSError)])
def test_cancel_propagates_other_read_errors(tmp_path, monkeypatch, windows, error):
    monkeypatch.setattr(backend, "_WINDOWS", windows)
    command = Mock()
    command.read_bytes.side_effect = error("unreadable")
    with pytest.raises(error, match="unreadable"):
        backend.wait_for_cancel(command, b"current", tmp_path / "release")
    command.read_bytes.assert_called_once()


@pytest.mark.parametrize("data", [
    b'{"operation":',
    b'{"operation": "cancel", "token": "stale"}',
    b'{"operation": "resume", "token": "current"}',
], ids=["truncated", "stale", "wrong-operation"])
def test_cancel_never_retries_invalid_command(tmp_path, monkeypatch, data):
    monkeypatch.setattr(backend, "_WINDOWS", True)
    command = Mock()
    command.read_bytes.side_effect = [PermissionError(), data]
    with pytest.raises(ValueError):
        backend.wait_for_cancel(command, b"current", tmp_path / "release")
    assert command.read_bytes.call_count == 2


def _synthetic_backend(monkeypatch, *, on_probe=None, mode="complete"):
    def probe(_config):
        if on_probe:
            on_probe()
        # Leave preparation's original CPU command preview and checks intact.
        monkeypatch.setattr(runs, "build_command", lambda config, path: CommandSpec(
            (sys.executable, _BACKEND, "engine/backend_control.py", mode), str(path), {}
        ))
        return {"probe_status": "synthetic"}

    monkeypatch.setattr(runs, "ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", probe)


def _evidence(run):
    return {path: path.read_bytes() for path in run.rglob("*") if path.is_file()}


def _assert_winner(run, *, cancelled=False):
    status = "interrupted" if cancelled else "completed"
    report = collect_run_report(run)
    assert all(check.status == "pass" for check in report.checks)
    assert report.result["return_code"] == (130 if cancelled else 0)
    events = [json.loads(line) for line in (run / "events.jsonl").read_bytes().splitlines()]
    assert [row["event"] for row in events] == ["prepared", "started", status]
    assert report.result["command"] == events[1]["command"]
    assert report.result["started_at"] == events[1]["timestamp"]
    token = (run / "logs/backend-control-token").read_bytes()
    assert events[1]["backend_token_sha256"] == hashlib.sha256(token).hexdigest()
    assert [p.read_bytes() for p in run.parent.glob(f"{run.name}-launch-*")] == [token]
    checkpoint = b"checkpoint-" + token
    assert (run / "output/deformetrica-state.p").read_bytes() == checkpoint
    assert events[2]["checkpoint"] == report.result["checkpoint"]
    assert report.result["checkpoint"]["sha256"] == hashlib.sha256(checkpoint).hexdigest()
    lines = b"running\nstopping\n" if cancelled else b"running\n"
    assert (run / "logs/process-output.log").read_bytes() == lines
    assert (run / "logs/deformetrica.log").read_bytes().endswith(lines)


@contextmanager
def _running(*processes):
    started = []
    try:
        for process in processes:
            process.start()
            started.append(process)
        yield
        deadline = time.monotonic() + _TIMEOUT
        for process in started:
            process.join(max(0, deadline - time.monotonic()))
            assert process.exitcode is not None, "execution contender timed out"
    finally:
        for process in started:
            if process.is_alive():
                process.terminate()
                process.join(5)


def _desktop(config, run, gate):
    from test_desktop_reference_execution_worker import _run

    from diffeoforge.desktop.reference_prelaunch import DesktopReferenceLaunchRequest

    request = DesktopReferenceLaunchRequest(
        request_id="desktop-race", config_path=config, run_id=run.name, destination=run,
        expected_config_sha256=hashlib.sha256(config.read_bytes()).hexdigest(),
        launcher_type="native", launcher_executable="deformetrica",
        launcher_engine=None, launcher_image=None,
    )

    def pause_in_probe():
        gate.wait()
        gate.wait()

    with pytest.MonkeyPatch.context() as patch:
        _synthetic_backend(patch, on_probe=pause_in_probe)
        code, events, stderr = _run(request)
        assert code == 0, (events[-1], stderr)
        assert events[-1].payload["outcome"] == "completed"


def test_cli_cannot_claim_run_while_desktop_worker_is_probing(tmp_path, monkeypatch, capsys):
    from diffeoforge.cli import main

    config = write_run_config(tmp_path)
    run = tmp_path / "runs" / "desktop"
    gate = _SPAWN.Barrier(2, timeout=_TIMEOUT)
    desktop = _SPAWN.Process(target=_desktop, args=(config, run, gate))
    _synthetic_backend(monkeypatch)
    with _running(desktop):
        gate.wait()
        before = _evidence(run)
        assert main(["execute", str(run)]) == 2
        assert "already in use" in capsys.readouterr().err
        assert _evidence(run) == before
        gate.wait()
    assert desktop.exitcode == 0
    _assert_winner(run)


def _contend(run, gate):
    before = _evidence(run)
    observed = []

    def probe():
        observed.append("probe")
        gate.wait()  # No started event until all other attempts have been rejected.

    with pytest.MonkeyPatch.context() as patch:
        _synthetic_backend(patch, on_probe=probe)
        gate.wait()
        try:
            code = runs.execute_run(
                run, line_callback=observed.append, resource_callback=observed.append,
                activity_callback=lambda *args: observed.append(args),
                cancel_requested=lambda: observed.append("cancel"),
            )
        except ConfigurationError as error:
            assert "already in use" in str(error)
            assert not observed
            assert _evidence(run) == before
            gate.wait()
            raise SystemExit(2) from None
        assert code == 0
        assert observed.count("probe") == observed.count("running\n") == 1


@pytest.mark.parametrize("count", (2, 10))
def test_simultaneous_starts_launch_one_backend(tmp_path, monkeypatch, count):
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "1")
    run = runs.prepare_run(write_run_config(tmp_path), run_id="contended")
    gate = _SPAWN.Barrier(count + 1, timeout=_TIMEOUT)
    contenders = [_SPAWN.Process(target=_contend, args=(run, gate)) for _ in range(count)]
    with _running(*contenders):
        gate.wait()  # Release all contenders at once.
        gate.wait()  # Let the owner proceed after the last rejection.
    assert sorted(p.exitcode for p in contenders) == [0] + [2] * (count - 1)
    _assert_winner(run)


def _cancel(run, gate):
    expected = ["running\n", "stopping\n"]
    lines = []

    def pause(line):
        lines.append(line)
        # stderr shares the output stream. Drain a traceback without treating
        # its lines as extra synchronization points.
        if lines != expected[:len(lines)]:
            return
        gate.wait()
        gate.wait()

    try:
        with pytest.MonkeyPatch.context() as patch:
            _synthetic_backend(patch, mode="cancel")
            code = runs.execute_run(run, line_callback=pause, cancel_requested=lambda: bool(lines))
            assert code == 130
            assert lines == expected
    except BaseException:
        gate.abort()
        raise


def test_cancel_traceback_does_not_advance_the_barrier(tmp_path, monkeypatch):
    def failed_backend(run, line_callback, cancel_requested):
        line_callback("running\n")
        assert cancel_requested()
        line_callback("Traceback (most recent call last):\n")
        line_callback("PermissionError: locked\n")
        raise runs.BackendShutdownUnverified("missing receipt")

    monkeypatch.setattr(runs, "execute_run", failed_backend)
    gate = Mock()
    with pytest.raises(runs.BackendShutdownUnverified, match="missing receipt"):
        _cancel(tmp_path, gate)
    assert gate.wait.call_count == 2  # Arrival and release of the running phase only.
    gate.abort.assert_called_once()


def test_active_and_cancelling_run_exclude_recovery_but_allow_other_runs(tmp_path, monkeypatch):
    config = write_run_config(tmp_path)
    run = runs.prepare_run(config, run_id="active")
    other = runs.prepare_run(config, run_id="independent")
    gate = _SPAWN.Barrier(2, timeout=_TIMEOUT)
    owner = _SPAWN.Process(target=_cancel, args=(run, gate))
    _synthetic_backend(monkeypatch)
    with _running(owner):
        try:
            for stopping in (False, True):
                gate.wait()
                assert (run / "logs/backend-cancel.json").exists() is stopping
                before = _evidence(run)
                with pytest.raises(ConfigurationError, match="already in use"):
                    runs.recover_run(run, reason="concurrent", confirm_process_stopped=True)
                with pytest.raises(ConfigurationError, match="already in use"):
                    runs.execute_run(run)
                if not stopping:
                    assert runs.execute_run(other) == 0
                    _assert_winner(other)
                assert _evidence(run) == before
                gate.wait()
        except BrokenBarrierError:
            log = run / "logs/process-output.log"
            output = log.read_text(encoding="utf-8") if log.is_file() else "No process output"
            pytest.fail(f"Cancellation synchronization failed. Backend output:\n{output}")
        finally:
            (run.parent / "release").touch()
    assert owner.exitcode == 0
    _assert_winner(run, cancelled=True)
