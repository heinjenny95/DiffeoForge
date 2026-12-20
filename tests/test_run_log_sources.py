"""Synthetic log deliveries at known points in the backend polling loop."""

import csv
import threading

import pytest
from test_runs import write_run_config

import diffeoforge.runs as runs
from diffeoforge.config import ConfigurationError
from diffeoforge.desktop.reference_progress import ReferenceProgressTracker


def _header(iteration):
    return f"------ Iteration: {iteration} ------\n"


def _metric(error):
    return f"Log-likelihood = -1 ; attachment = -{error} ; regularity = -0.5\n"


def _history(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return [
            (int(row["iteration"]), -float(row["attachment"])) for row in csv.DictReader(handle)
        ]


def _backend(run, monkeypatch, before, ticks, after):
    """Deliver one file fragment per poll while stdout waits for the file writer."""
    ready = threading.Event()
    finished = threading.Event()
    ticks = iter(ticks)
    live = []
    tracker = ReferenceProgressTracker(100)

    def stdout():
        yield from before.splitlines(keepends=True)
        yield "paused\n"
        assert ready.wait(10)
        yield from after.splitlines(keepends=True)
        finished.set()

    def callback(line):
        if line == "paused\n":
            process.paused = True
        point = tracker.observe(line, elapsed_seconds=len(live) + 1)
        if point:
            live.append((point.iteration, -point.attachment))

    class Process:
        paused = False

        def poll(self):
            if self.paused and not ready.is_set():
                fragment = next(ticks, None)
                if fragment is None:
                    ready.set()
                else:
                    name, text = fragment
                    with (run / "output" / name).open("ab") as handle:
                        handle.write(text.encode())
            return 0 if finished.is_set() else None

        def wait(self):
            return 0

    process = Process()
    process.stdout = stdout()
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", lambda config: {"probe_status": "ok"})
    monkeypatch.setattr(runs.subprocess, "Popen", lambda *args, **kwargs: process)
    return callback, live


def test_delayed_file_cannot_take_stdout_iteration(tmp_path, monkeypatch):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="delayed")
    before = _header(6) + _metric(0.42) + _header(7)
    after = _metric(0.31)
    prefix = "2026-07-24 15:00:00 - estimator - INFO - "
    delayed = prefix + _header(6) + prefix + _metric(0.42)
    callback, live = _backend(run, monkeypatch, before, [("late_info.log", delayed)], after)
    assert runs.execute_run(run, line_callback=callback) == 0
    expected = [(6, 0.42), (7, 0.31)]
    assert live == expected
    assert _history(run / "logs/convergence.csv") == expected
    assert (run / "logs/process-output.log").read_text() == before + "paused\n" + after
    assert (run / "output/late_info.log").read_text() == delayed


def test_legacy_timestamped_replay_keeps_pending_headers_separate(tmp_path):
    log = tmp_path / "deformetrica.log"
    csv_path = tmp_path / "convergence.csv"
    prefix = "2026-07-24 15:00:00 - estimator - INFO - "
    log.write_text(
        _metric(0.90) + _header(6) + _metric(0.42) + _header(7)
        + prefix + _header(6) + prefix + _metric(0.42) + _metric(0.31)
        + _metric(0.75) + _header(8)
    )
    assert runs.parse_convergence(log, csv_path) == 2
    assert _history(csv_path) == [(6, 0.42), (7, 0.31)]


@pytest.mark.parametrize(
    ("additional", "message"),
    [
        (_header(6) + _metric(0.59), "Conflicting.*iteration 6"),
        (_header(0) + _metric(0.67), "restarted.*iteration 0"),
    ],
)
def test_legacy_conflict_or_restart_cannot_publish_pooled_history(tmp_path, additional, message):
    log = tmp_path / "deformetrica.log"
    csv_path = tmp_path / "convergence.csv"
    log.write_text(_header(6) + _metric(0.42) + additional)
    with pytest.raises(ConfigurationError, match=message):
        runs.parse_convergence(log, csv_path)
    assert not csv_path.exists()


def test_partial_deliveries_are_paired_once_per_file(tmp_path, monkeypatch):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="fragments")
    before = _header(6) + _metric(0.42)
    ticks = [
        ("other_info.log", _metric(0.99) + _header(8)),
        ("late_info.log", _header(7) + _metric(0.42)[:-2]),
        ("late_info.log", "5\n" + _metric(0.13)),
        ("other_info.log", "2026-07-24 15:00:00 - INFO - " + _metric(0.27).rstrip()),
    ]
    callback, live = _backend(run, monkeypatch, before, ticks, _header(9))
    assert runs.execute_run(run, line_callback=callback) == 0
    expected = [(6, 0.42), (7, 0.42), (8, 0.27)]
    assert live == expected
    path = run / "logs/convergence.csv"
    assert _history(path) == expected
    assert "7,-1.0,-0.42,-0.5" in path.read_text()
    assert runs._verify_existing_convergence(run / "logs/deformetrica.log", path) == 3


def test_timestamped_and_combined_pairs_replay_without_guessing_sources(tmp_path, monkeypatch):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="timestamps")
    prefix = "2026-07-24 15:00:00 - INFO - "
    block = (
        prefix + _header(6) + _metric(0.42)
        + prefix + _header(7).rstrip() + " >> " + _metric(0.31)
        + _header(8) + _metric(0.24).rstrip() + "E-\n"
        + _metric(0.87)
        + _header(9) + _metric(0.18)
    )
    callback, live = _backend(run, monkeypatch, "", [("native_info.log", block)], "")
    assert runs.execute_run(run, line_callback=callback) == 0
    expected = [(6, 0.42), (7, 0.31), (9, 0.18)]
    assert live == expected
    assert _history(run / "logs/convergence.csv") == expected
    assert (run / "output/native_info.log").read_text() == block


def test_late_missing_iteration_is_backfilled_without_reversing_progress(tmp_path, monkeypatch):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="backfill")
    before = _header(7) + _metric(0.31)
    delayed = _header(6) + _metric(0.42) + before
    callback, live = _backend(run, monkeypatch, before, [("late_info.log", delayed)], "")
    assert runs.execute_run(run, line_callback=callback) == 0
    assert live == [(7, 0.31)]
    assert _history(run / "logs/convergence.csv") == [(6, 0.42), (7, 0.31)]
    log = (run / "logs/deformetrica.log").read_text()
    assert log.count(_header(7)) == 1
    assert log.index(_header(6)) < log.index(_header(7))


def test_conflicting_metrics_retain_diagnostic_and_terminal_result(tmp_path, monkeypatch):
    run = runs.prepare_run(write_run_config(tmp_path), run_id="conflict")
    before = _header(6) + _metric(0.42)
    delayed = _header(6) + _metric(0.55)
    callback, live = _backend(run, monkeypatch, before, [("late_info.log", delayed)], "")
    with pytest.raises(ConfigurationError, match="Conflicting.*iteration 6"):
        runs.execute_run(run, line_callback=callback)
    result = runs.run_status(run)["result"]
    assert result["status"] == "failed"
    assert result["return_code"] == 0
    assert "late_info.log" in result["execution_error"]
    assert "process output" in result["execution_error"]
    assert _history(run / "logs/convergence.csv") == live == [(6, 0.42)]
    assert (run / "output/late_info.log").read_text() == delayed
    assert result["execution_error"] in (run / "logs/deformetrica.log").read_text()
