import json
import sys
from pathlib import Path

import pytest
from test_runs import write_run_config

import diffeoforge.runs as runs
from diffeoforge.backends import CommandSpec
from diffeoforge.config import ConfigurationError


def _crash_after_result(tmp_path, monkeypatch, start, later) -> Path:
    run = runs.prepare_run(write_run_config(tmp_path), run_id="orphan")
    command = CommandSpec(
        argv=(sys.executable, "-c", "print('completed')"),
        working_directory=str(run),
        environment={},
    )
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(
        runs, "_probe_backend_environment", lambda config: {"probe_status": "verified"}
    )
    monkeypatch.setattr(runs, "build_command", lambda config, run_path: command)
    clock = iter((start, later))
    monkeypatch.setattr(runs, "utc_now", lambda: next(clock, later))
    append = runs._append_event

    def stop_before_completion(path, event):
        if event["event"] == "completed":
            raise OSError("power loss before terminal event")
        append(path, event)

    with monkeypatch.context() as crash:
        crash.setattr(runs, "_append_event", stop_before_completion)
        with pytest.raises(OSError, match="power loss"):
            runs.execute_run(run)
    assert runs.run_status(run)["status"] == "started"
    return run


@pytest.mark.parametrize(
    ("start", "later"),
    [
        ("2026-12-20T12:00:00Z", "2026-12-20T12:00:01Z"),
        ("2026-12-20T23:59:59Z", "2026-12-21T00:00:00Z"),
    ],
)
def test_recover_completed_run_across_clock_tick(tmp_path, monkeypatch, start, later):
    run = _crash_after_result(tmp_path, monkeypatch, start, later)
    result_path = run / "result.json"
    events_path = run / "events.jsonl"
    original_result = result_path.read_bytes()

    result = runs.recover_run(run, reason="power loss", confirm_process_stopped=True)

    assert result == json.loads(original_result)
    assert result["status"] == "completed"
    events = events_path.read_bytes()
    records = [json.loads(line) for line in events.splitlines()]
    assert [record["event"] for record in records] == ["prepared", "started", "completed"]
    assert records[1]["timestamp"] == result["started_at"] == start
    assert result["ended_at"] == later
    with pytest.raises(ConfigurationError, match="latest event is 'completed'"):
        runs.recover_run(run, reason="retry", confirm_process_stopped=True)
    assert events_path.read_bytes() == events
    assert result_path.read_bytes() == original_result


def test_recovery_rejects_changed_start_time(tmp_path, monkeypatch):
    start = "2026-12-20T12:00:00Z"
    run = _crash_after_result(tmp_path, monkeypatch, start, start)
    result_path = run / "result.json"
    result = json.loads(result_path.read_bytes())
    result["started_at"] = "2026-12-20T11:59:59Z"
    result_path.write_text(json.dumps(result), encoding="utf-8")
    tampered_result = result_path.read_bytes()
    events = (run / "events.jsonl").read_bytes()

    with pytest.raises(ConfigurationError, match="Partial terminal result does not match"):
        runs.recover_run(run, reason="power loss", confirm_process_stopped=True)
    assert (run / "events.jsonl").read_bytes() == events
    assert result_path.read_bytes() == tampered_result
