"""Synchronize real execution attempts at the prepared, live and stopping boundaries."""

import hashlib
import json
import multiprocessing
import sys
import time
from contextlib import contextmanager

import pytest
from test_runs import write_run_config

import diffeoforge.runs as runs
from diffeoforge.backends import CommandSpec
from diffeoforge.config import ConfigurationError
from diffeoforge.result_report import collect_run_report

_SPAWN = multiprocessing.get_context("spawn")
_TIMEOUT = 90

# The subprocess records every launch outside the evidence directory. Bind the
# checkpoint and shutdown receipt to the exact token seen at process startup.
_BACKEND = """
import hashlib, json, os, sys, time
from pathlib import Path

run = Path.cwd()
token = Path("logs/backend-control-token").read_bytes()
(run.parent / f"{run.name}-launch-{os.getpid()}").write_bytes(token)
Path("output/deformetrica-state.p").write_bytes(b"checkpoint-" + token)
print("running", flush=True)

def await_file(path):
    deadline = time.monotonic() + 90
    while not path.exists():
        if path.name != "release" and (run.parent / "release").exists():
            sys.exit("test aborted")
        if time.monotonic() >= deadline:
            raise TimeoutError(path)
        time.sleep(0.02)

stop = sys.argv[2] == "cancel"
if stop:
    command = Path("logs/backend-cancel.json")
    await_file(command)
    assert json.loads(command.read_bytes()) == {"operation": "cancel", "token": token.decode()}
    print("stopping", flush=True)
    await_file(run.parent / "release")
Path("logs/backend-control.json").write_text(json.dumps({
    "state": "stopped" if stop else "completed", "session_empty": True,
    "token_sha256": hashlib.sha256(token).hexdigest(), "boot_id": "synthetic",
    "identity": {"start_ticks": 1}, "command_received": stop,
}))
"""


def _synthetic_backend(monkeypatch, *, on_probe=None, mode="complete"):
    def probe(_config):
        if on_probe:
            on_probe()
        # Leave preparation's original CPU command preview and checks intact.
        monkeypatch.setattr(runs, "build_command", lambda config, path: CommandSpec(
            (sys.executable, "-c", _BACKEND, "engine/backend_control.py", mode), str(path), {}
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
    lines = []

    def pause(line):
        lines.append(line)
        gate.wait()
        gate.wait()

    with pytest.MonkeyPatch.context() as patch:
        _synthetic_backend(patch, mode="cancel")
        code = runs.execute_run(run, line_callback=pause, cancel_requested=lambda: bool(lines))
        assert code == 130
        assert lines == ["running\n", "stopping\n"]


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
        finally:
            (run.parent / "release").touch()
    assert owner.exitcode == 0
    _assert_winner(run, cancelled=True)
