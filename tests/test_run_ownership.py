"""Crash/restart boundaries for a single synthetic reference run."""

from __future__ import annotations

import hashlib
import json
import pickle
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_runs import abandon_prepared_run, write_run_config

import diffeoforge.runs as runs
from diffeoforge.backends import CommandSpec
from diffeoforge.config import ConfigurationError
from diffeoforge.reference_final_export_recovery import RECORD_PATH, prepare_final_export
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs


def _files(run):
    return {p.relative_to(run): p.read_bytes() for p in run.rglob("*") if p.is_file()}


def _recover(run):
    return runs.recover_run(run, reason="synthetic crash", confirm_process_stopped=True)


def _events(run):
    return [json.loads(row) for row in (run / "events.jsonl").read_text().splitlines()]


def _wait_for(path):
    deadline = time.monotonic() + 60
    while not path.exists():
        if time.monotonic() >= deadline:
            pytest.fail(f"Timed out waiting for {path.name}")
        time.sleep(0.05)


def test_driver_death_does_not_release_live_native_backend(tmp_path):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="survivor")
    # Only the small Python fixture leaves its driver. It always has a finite lifetime.
    child = """
import time
from pathlib import Path
root = Path.cwd().parent
print('ready', flush=True)
end = time.monotonic() + 90
while time.monotonic() < end and not (root/'release').exists():
    if (root/'poll').exists():
        (root/'alive').touch()
    time.sleep(.05)
(root/'done').touch()
"""
    driver = """
import os, sys
from pathlib import Path
import diffeoforge.runs as runs
from diffeoforge.backends import CommandSpec
runs.ensure_launcher_available = lambda _: None
runs._probe_backend_environment = lambda _: {}
runs.build_command = lambda cfg, p: CommandSpec(
    argv=(sys.executable, '-c', sys.argv[2]), working_directory=str(p), environment={})
runs.execute_run(Path(sys.argv[1]), line_callback=lambda line: os._exit(47))
"""
    root = run.parent
    try:
        result = subprocess.run(
            [sys.executable, "-c", driver, str(run), child],
            timeout=90, **hidden_windows_process_kwargs(),
        )
        assert result.returncode == 47
        (root / "poll").touch()
        _wait_for(root / "alive")
        before = _files(run)
        for action in (runs.inspect_abandoned_run, _recover, runs.execute_run):
            with pytest.raises(ConfigurationError, match="already in use"):
                action(run)
            assert _files(run) == before
    finally:
        (root / "release").touch()
    _wait_for(root / "done")
    deadline = time.monotonic() + 30
    while True:
        try:
            assert _recover(run)["status"] == "interrupted"
            break
        except ConfigurationError as error:
            if "already in use" not in str(error) or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)
    assert [r["event"] for r in _events(run)] == ["prepared", "started", "interrupted"]


@pytest.mark.parametrize("when", ["before", "after"])
def test_crash_at_terminal_publication_and_concurrent_recovery(tmp_path, monkeypatch, when):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="terminal")
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda _: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", lambda _: {})
    monkeypatch.setattr(
        runs, "build_command", lambda cfg, path: CommandSpec(
            argv=(sys.executable, "-c", "print('finished')"),
            working_directory=str(path), environment={},
        ),
    )
    write = runs._write_json_atomic_exclusive

    def stop(path, payload):
        if path.name != "result.json":
            return write(path, payload)
        if when == "after":
            write(path, payload)
        raise OSError("driver crashed")

    with monkeypatch.context() as patch:
        patch.setattr(runs, "_write_json_atomic_exclusive", stop)
        with pytest.raises(OSError, match="driver crashed"):
            runs.execute_run(run)
    assert (run / "result.json").exists() == (when == "after")
    append = runs._append_event

    def compete(path, record):
        before = _files(run)
        with monkeypatch.context() as patch:
            patch.setattr(runs, "_append_event", append)
            with pytest.raises(ConfigurationError, match="already in use"):
                _recover(run)
        assert _files(run) == before
        append(path, record)

    monkeypatch.setattr(runs, "_append_event", compete)
    expected = "completed" if when == "after" else "interrupted"
    assert _recover(run)["status"] == expected
    assert [r["event"] for r in _events(run)] == ["prepared", "started", expected]


def _resume_source(tmp_path):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="interrupted")
    checkpoint = pickle.dumps({"current_iteration": 2})
    abandon_prepared_run(run, checkpoint=checkpoint)
    (run / "output/example_info.log").write_text(
        "----- Iteration: 2 -----\nMaximum number of iterations reached\n"
    )
    (run / "output/Atlas__flow__surface.vtk").write_bytes(b"synthetic")
    _recover(run)
    return run


def test_overlapping_resume_attempts_are_exclusive_and_leave_source_unchanged(
    tmp_path, monkeypatch,
):
    source = _resume_source(tmp_path)
    before = _files(source)
    inspect = runs.inspect_resume_source

    def compete(*args, **kwargs):
        with monkeypatch.context() as patch:
            patch.setattr(runs, "inspect_resume_source", inspect)
            with pytest.raises(ConfigurationError, match="already in use"):
                runs.prepare_resume_run(source, run_id="other-resume")
        return inspect(*args, **kwargs)

    monkeypatch.setattr(runs, "inspect_resume_source", compete)
    successor = runs.prepare_resume_run(source, run_id="resume")
    assert runs.verify_prepared_run(successor)["run_id"] == "resume"
    assert not (source.parent / "other-resume").exists()
    assert _files(source) == before


def test_prepared_successors_cannot_use_same_source_concurrently(tmp_path, monkeypatch):
    source = _resume_source(tmp_path)
    before = _files(source)
    first = runs.prepare_resume_run(source, run_id="first")
    second = runs.prepare_resume_run(source, run_id="second")
    untouched = _files(second)
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda _: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", lambda _: {})
    monkeypatch.setattr(
        runs, "build_command", lambda cfg, p: CommandSpec(
            (sys.executable, "-c", "print('ready')"), str(p), {}
        ),
    )
    attempts = []

    def while_live(line):
        attempts.append(line)
        with pytest.raises(ConfigurationError, match="already in use"):
            runs.execute_run(second)

    assert runs.execute_run(first, line_callback=while_live) == 0
    assert attempts == ["ready\n"]
    assert [r["event"] for r in _events(first)] == ["prepared", "started", "completed"]
    assert _files(second) == untouched
    assert runs.execute_run(second) == 0
    assert _files(source) == before


@pytest.mark.parametrize("name", ["backend-control-token", "backend-control.json",
                                  "backend-cancel.json"])
def test_existing_control_evidence_is_never_reused_or_truncated(tmp_path, monkeypatch, name):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="stale")
    (run / "logs" / name).write_bytes(b"untouched")
    before = _files(run)
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda _: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", lambda _: {})
    monkeypatch.setattr(
        runs, "build_command", lambda cfg, p: CommandSpec(
            ("engine/backend_control.py",), str(p), {}
        ),
    )
    with pytest.raises(ConfigurationError, match="Existing backend control evidence"):
        runs.execute_run(run)
    assert _files(run) == before


def test_failed_export_adapter_never_exposes_executable_partial_successor(tmp_path, monkeypatch):
    source = _resume_source(tmp_path)
    before = _files(source)
    destination = source.parent / "export"
    original_open = Path.open

    def fail_record(path, *args, **kwargs):
        if path.as_posix().endswith(RECORD_PATH):
            raise OSError("simulated disk full")
        return original_open(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", fail_record)
        with pytest.raises(OSError, match="simulated disk full"):
            prepare_final_export(source, run_id="export")
    assert not destination.exists()
    assert _files(source) == before
    successor = prepare_final_export(source, run_id="export")
    manifest = runs.verify_prepared_run(successor)
    assert RECORD_PATH in [r["path"] for r in manifest["protected_artifacts"]]


@pytest.mark.parametrize(
    "change", ["running", "missing", "incomplete", "swapped", "no-boot", "boolean-time", "ok"]
)
def test_supervised_recovery_needs_proof_bound_to_this_launch(tmp_path, change):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="supervised")
    abandon_prepared_run(run)
    events = _events(run)
    token = "a" * 64
    digest = hashlib.sha256(token.encode()).hexdigest()
    events[-1]["backend_token_sha256"] = digest
    events[-1]["command"]["argv"].insert(0, "engine/backend_control.py")
    (run / "events.jsonl").write_text("".join(json.dumps(r) + "\n" for r in events))
    if change == "swapped":
        token = "b" * 64
    (run / "logs/backend-control-token").write_text(token)
    receipt = {
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
        "state": "running" if change == "running" else "completed",
        "session_empty": change != "incomplete",
        "boot_id": "" if change == "no-boot" else "synthetic",
        "identity": {"start_ticks": True if change == "boolean-time" else 23},
    }
    if change != "missing":
        (run / "logs/backend-control.json").write_text(json.dumps(receipt))
    if change == "ok":
        assert _recover(run)["status"] == "interrupted"
        return
    before = _files(run)
    with pytest.raises(ConfigurationError, match="shutdown"):
        _recover(run)
    assert _files(run) == before


def _abandoned_guest(tmp_path, monkeypatch, launcher):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="guest")
    abandon_prepared_run(run)
    manifest = runs._read_manifest(run)
    manifest["effective_config"]["runtime"]["launcher"] = launcher
    monkeypatch.setattr(runs, "_read_manifest", lambda _: manifest)
    return run


@pytest.mark.parametrize("answer", ["running", "stopped", "unavailable", "unknown"])
def test_wsl_recovery_without_receipt_needs_offline_distribution(tmp_path, monkeypatch, answer):
    import diffeoforge.reference_runtime as runtime

    run = _abandoned_guest(tmp_path, monkeypatch, {"type": "wsl", "distribution": "Guest"})
    before = _files(run)
    monkeypatch.setattr(runtime, "installed_wsl_distributions", lambda: ("Guest", "Other"))

    def query(args, **options):
        assert args == ["--list", "--running", "--quiet"]
        if answer == "unavailable":
            raise subprocess.TimeoutExpired(args, 5)
        name = {"running": "guest", "stopped": "Other", "unknown": "??"}[answer]
        return subprocess.CompletedProcess(args, 0, stdout=(name + "\r\n").encode("utf-16-le"))

    monkeypatch.setattr(runtime, "_run_wsl", query)
    if answer == "stopped":
        assert _recover(run)["status"] == "interrupted"
    else:
        with pytest.raises(ConfigurationError, match="shutdown"):
            _recover(run)
        assert _files(run) == before


@pytest.mark.parametrize("answer", ["same", "other", "none", "unavailable"])
def test_recovery_checks_docker_mount_after_client_exits(tmp_path, monkeypatch, answer):
    run = _abandoned_guest(tmp_path, monkeypatch, {"type": "container", "engine": "docker"})
    before = _files(run)
    identifier = "a" * 64

    def query(args, **options):
        assert args[0] == "docker" and options["check"]
        if answer == "unavailable":
            raise FileNotFoundError("docker")
        if args[1] == "ps":
            assert args[-1] == "volume=/work"
            payload = "" if answer == "none" else identifier
        else:
            assert args[1] == "inspect" and args[-1] == identifier
            source = run if answer == "same" else run.with_name("independent")
            payload = json.dumps([{"Destination": "/work", "Source": str(source)}])
        return subprocess.CompletedProcess(args, 0, stdout=payload.encode())

    monkeypatch.setattr(subprocess, "run", query)
    if answer in {"none", "other"}:
        assert _recover(run)["status"] == "interrupted"
    else:
        with pytest.raises(ConfigurationError, match="container shutdown"):
            _recover(run)
        assert _files(run) == before
