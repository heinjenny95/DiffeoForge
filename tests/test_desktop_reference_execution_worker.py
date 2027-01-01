from __future__ import annotations

import io
import json
import queue
import shutil
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import diffeoforge.desktop.reference_execution_worker as execution_worker
from diffeoforge.config import load_config
from diffeoforge.desktop.reference_prelaunch import DesktopReferenceLaunchRequest
from diffeoforge.desktop.reference_worker_protocol import (
    DesktopReferenceWorkerCommand,
    DesktopReferenceWorkerEvent,
    ReferenceWorkerEventLedger,
)
from diffeoforge.desktop.worker_protocol import sha256_file

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def prepared_manifest_for_fake_workers(monkeypatch):
    # These supervisor unit fixtures stub preparation, not its protected artifact I/O.
    monkeypatch.setattr(
        execution_worker, "verify_prepared_run",
        lambda path: {"effective_config": load_config(path.parent.parent / "atlas.yaml")},
    )


class _CommandStream:
    def __init__(self, request_line: str, *commands: str) -> None:
        self._request_line = request_line
        self._read = False
        self._commands: queue.Queue[str] = queue.Queue()
        for command in commands:
            self._commands.put(command)

    def readline(self) -> str:
        if self._read:
            return ""
        self._read = True
        return self._request_line

    def __iter__(self):
        while True:
            command = self._commands.get()
            yield command


class _BufferedStartupCommandStream(_CommandStream):
    def __init__(self, request_line: str, command: str) -> None:
        super().__init__(request_line)
        self._buffered_command = command

    def pop_buffered_line(self) -> str | None:
        command = self._buffered_command
        self._buffered_command = None
        return command


def _request(tmp_path: Path) -> DesktopReferenceLaunchRequest:
    config = (tmp_path / "atlas.yaml").resolve()
    shutil.copyfile(ROOT / "examples" / "minimal-atlas-container.yaml", config)
    return DesktopReferenceLaunchRequest(
        request_id="reference-execution-test",
        config_path=config,
        destination=(tmp_path / "runs" / "pilot-001").resolve(),
        run_id="pilot-001",
        expected_config_sha256=sha256_file(config),
        launcher_engine="docker",
        launcher_image="diffeoforge-deformetrica:4.3.0-cpu",
    )


def _run(
    request: DesktopReferenceLaunchRequest,
    *commands: str,
    stream: _CommandStream | None = None,
):
    stdout = io.StringIO()
    stderr = io.StringIO()
    stream = stream or _CommandStream(json.dumps(request.as_dict()) + "\n", *commands)
    code = execution_worker.run_reference_execution_worker(
        stdin=stream,
        stdout=stdout,
        stderr=stderr,
    )
    events = tuple(
        DesktopReferenceWorkerEvent.from_dict(json.loads(line))
        for line in stdout.getvalue().splitlines()
    )
    ledger = ReferenceWorkerEventLedger(request)
    for event in events:
        ledger.accept(event)
    assert ledger.reconcile() == events[-1]
    return code, events, stderr.getvalue()


def test_failed_worker_reports_specific_guard_reason(tmp_path, monkeypatch):
    from diffeoforge import reference_guard_failure

    request = _request(tmp_path)
    monkeypatch.setattr(execution_worker, "collect_preflight", lambda *_a, **_k: object())
    monkeypatch.setattr(execution_worker, "assess_reference_production_readiness",
                        lambda _: SimpleNamespace(production_scale=False, ready=True, blockers=()))

    def prepare(*_args, **_kwargs):
        request.destination.mkdir(parents=True)
        return request.destination

    def execute(*_args, **_kwargs):
        (request.destination / "result.json").write_text('{"status":"failed"}')
        return 1

    monkeypatch.setattr(execution_worker, "prepare_run", prepare)
    monkeypatch.setattr(execution_worker, "execute_run", execute)
    monkeypatch.setattr(execution_worker, "collect_run_report",
                        lambda _: SimpleNamespace(checks=(), result={"status": "failed"}))
    monkeypatch.setattr(reference_guard_failure, "read_failure", lambda _: dict(
        message="Identical parameters produced different gradient values.",
        reason="inconsistent_FG_for_identical_parameters"))
    code, events, _stderr = _run(request)
    assert code == 1
    assert events[-1].payload["outcome"] == "failed"
    assert "inconsistent_FG_for_identical_parameters" in events[-1].payload["message"]
    assert "different gradient" in events[-1].payload["message"]


@pytest.mark.parametrize(("issue", "message"), [
    ("missing_distances", "Three consecutive distance matrices"),
    ("missing_comparisons", "An entire additional window"),
    ("unexpected", "return code 1"),
])
def test_unbounded_worker_reports_technical_measurement_failure(
    tmp_path, monkeypatch, issue, message,
):
    from diffeoforge.reference_atlas_stop import independent_policy

    request = _request(tmp_path)
    config = load_config(request.config_path)
    config["project"]["atlas_stop"] = independent_policy("morphospace_stability")
    monkeypatch.setattr(execution_worker, "verify_prepared_run",
                        lambda _: {"effective_config": config})
    monkeypatch.setattr(execution_worker, "collect_preflight", lambda *_a, **_k: object())
    monkeypatch.setattr(execution_worker, "assess_reference_production_readiness",
                        lambda _: SimpleNamespace(production_scale=False, ready=True, blockers=()))

    def prepare(*_args, **_kwargs):
        request.destination.mkdir(parents=True)
        return request.destination

    monkeypatch.setattr(execution_worker, "prepare_run", prepare)
    monkeypatch.setattr(execution_worker, "execute_run", lambda *_a, **_k: 1)
    monkeypatch.setattr(execution_worker, "collect_run_report",
                        lambda _: SimpleNamespace(checks=(), result={"status": "failed"}))
    monkeypatch.setattr(execution_worker, "read_stopping_report", lambda _: {
        "failed": True, "terminal": dict(
            monitor_error=issue, reason="backend_failure", export="not_started",
            criterion=None, iteration=75,
        ),
    })
    code, events, _stderr = _run(request)
    assert code == 1 and events[-1].payload["outcome"] == "failed"
    assert message in events[-1].payload["message"]
    if issue != "unexpected":
        assert "iteration 75" in events[-1].payload["message"]
        assert "Stability is unconfirmed" in events[-1].payload["message"]


@pytest.mark.parametrize(("mode", "unlimited_iterations", "joint"), [
    (None, False, False),
    ("optimizer_convergence", False, False),
    ("morphospace_stability", False, False),
    ("morphospace_stability", True, False),
    ("morphospace_stability", False, True),
    ("morphospace_stability", True, True),
    ("deformetrica_convergence", False, True),
    ("gradient_convergence", False, True),
    ("iteration_target", False, True),
])
def test_reference_execution_worker_runs_full_lifecycle_and_emits_eta_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str | None,
    unlimited_iterations: bool,
    joint: bool,
) -> None:
    request = _request(tmp_path)
    if mode is not None:
        from diffeoforge.reference_atlas_stop import independent_policy, stop_policy

        request = replace(
            request, run_id="desktop-ref-example",
            destination=request.destination.with_name("desktop-ref-example"),
        )
        config = load_config(request.config_path)
        factory = independent_policy if joint else stop_policy
        config["project"]["atlas_stop"] = factory(
            mode, unlimited_iterations=unlimited_iterations
        )
        monkeypatch.setattr(execution_worker, "verify_prepared_run",
                            lambda _path: {"effective_config": config})
        monkeypatch.setattr(execution_worker, "read_morphospace_stability",
                            lambda _path: {"terminal": {"export": "complete"}})
        monkeypatch.setattr(execution_worker, "read_stopping_report",
                            lambda _path: {"terminal": {"export": "complete"}})
    monkeypatch.setattr(execution_worker, "collect_preflight", lambda _path, **_kwargs: object())
    monkeypatch.setattr(
        execution_worker,
        "assess_reference_production_readiness",
        lambda _preflight: SimpleNamespace(
            production_scale=False,
            ready=True,
            blockers=(),
        ),
    )

    def prepare(_config, *, run_id, preflight, desktop_preview):
        assert desktop_preview is (mode is not None)
        assert run_id == request.run_id
        assert preflight is not None
        request.destination.mkdir(parents=True)
        return request.destination

    first_iteration = 100 if unlimited_iterations else 0
    final_iteration = first_iteration + 3

    def execute(
        run_directory,
        *,
        line_callback,
        activity_callback,
        resource_callback,
        cancel_requested,
    ):
        assert run_directory == request.destination
        assert cancel_requested() is False
        resource_callback(
            {
                "backend_process_id": 42,
                "requested_device": "cpu",
                "process_tree": {
                    "status": "observed",
                    "reason": None,
                    "process_count": 1,
                    "cpu_percent": 50.0,
                    "rss_bytes": 1024,
                    "system_memory_percent": 25.0,
                    "system_memory_available_bytes": 3072,
                    "system_memory_total_bytes": 4096,
                },
                "gpu": {
                    "status": "not_requested",
                    "scope": "none",
                    "utilization_percent": None,
                    "memory_used_bytes": None,
                    "memory_total_bytes": None,
                    "reason": "CPU execution was selected",
                },
                "boundary": "Observed process tree only.",
            }
        )
        activity_callback(
            5.0,
            "Started estimator: GradientAscent",
            "output/reference_info.log",
        )
        activity_callback(6.0, "DiffeoForge initialization: specimen 2 of 5", "process output")
        for offset in range(4):
            iteration = first_iteration + offset
            line_callback(f"---------------- Iteration: {iteration} ----------------\n")
            line_callback(
                f">> Log-likelihood = {-10 + offset:.3E} "
                "[ attachment = -8.000E+00 ; regularity = -2.000E+00 ]\n"
            )
        if mode is not None:
            preview = {
                "previous_iteration": first_iteration, "window_iterations": 3,
                "status": "measured",
                "cohort_percent": 0.45, "max_subject_percent": 0.66, "worst_subjects": ["test"],
            }
            row = dict(preview, iteration=final_iteration, weighted_fit_error=8.0,
                       long_window=preview)
            line_callback("DiffeoForge morphospace stability: invalid JSON")
            line = "INFO DiffeoForge morphospace stability: " + json.dumps(row)
            line_callback(line)
            line_callback(line)
        if joint:
            primary_id = {
                "deformetrica_convergence": "deformetrica_1e-4",
                "gradient_convergence": "gradient_1e-6",
                "iteration_target": "iteration_target_100",
                "morphospace_stability": "morphospace_stability",
            }[mode]
            row = {
                "iteration": final_iteration, "primary": mode, "primary_id": primary_id,
                "hits": {"deformetrica_1e-4": 2}, "joint_origin_iteration": 0,
                "relative_change": None, "gradient_measure": 2.0e-5,
                "tracking": dict.fromkeys((
                    "deformetrica_1e-4", "deformetrica_1e-6", "gradient_1e-6",
                    "morphospace_stability", primary_id,
                ), 0),
            }
            prefix = "INFO DiffeoForge stopping criteria: "
            line_callback(prefix + "invalid")
            line_callback(prefix + json.dumps({**row, "primary_id": "foreign"}))
            line_callback(prefix + json.dumps(row))
            line_callback(prefix + json.dumps(row))
        line_callback("DiffeoForge final mesh export started: 3 specimens\n")
        activity_callback(27.0, "Writing mesh", "output/reference_info.log")
        (request.destination / "result.json").write_text(
            '{"status":"completed"}\n', encoding="utf-8"
        )
        return 0

    monkeypatch.setattr(execution_worker, "prepare_run", prepare)
    monkeypatch.setattr(execution_worker, "execute_run", execute)
    monkeypatch.setattr(
        execution_worker,
        "collect_run_report",
        lambda _path: SimpleNamespace(checks=(), result={"status": "completed"}),
    )
    times = iter((100.0, 101.0, 110.0, 111.0, 115.0, 116.0, 121.0, 122.0, 128.0, 129.0))
    monkeypatch.setattr(execution_worker.time, "monotonic", lambda: next(times))

    code, events, stderr = _run(request)

    assert code == 0
    assert stderr == ""
    assert tuple(event.kind for event in events) == (
        "accepted",
        "phase",
        "phase",
        "phase",
        "phase",
        "resources",
        "activity",
        "activity",
        "progress",
        "progress",
        "progress",
        "progress",
        *(("morphospace_progress",) if mode == "morphospace_stability" else ()),
        *(("stopping_progress",) if joint else ()),
        "activity",
        "phase",
        "phase",
        "terminal",
    )
    progress = tuple(event for event in events if event.kind == "progress")
    first_activity, individual, export_activity = (
        event for event in events if event.kind == "activity"
    )
    assert individual.payload["latest_message"] == "DiffeoForge initialization: specimen 2 of 5"
    assert first_activity.payload["resources"]["process_tree"]["rss_bytes"] == 1024
    assert export_activity.payload["state"] == "exporting"
    assert export_activity.payload["last_iteration"] == final_iteration
    assert progress[-1].payload["iteration"] == final_iteration
    assert progress[-1].payload["seconds_per_iteration"] == pytest.approx(6)
    if unlimited_iterations:
        assert all(event.payload["maximum_iterations"] is None
                   for event in (*progress, first_activity, export_activity))
        assert progress[-1].payload["estimate_status"] == "no_iteration_limit"
        assert progress[-1].payload["eta_to_iteration_cap_seconds"] is None
    else:
        assert progress[-1].payload["estimate_status"] == "observed_rate_to_iteration_cap"
        assert progress[-1].payload["eta_to_iteration_cap_seconds"] == pytest.approx(97 * 6)
    if mode == "optimizer_convergence":
        assert all(event.payload["optimizer_convergence_tolerance"]
                   == config["optimization"]["convergence_tolerance"] for event in progress)
    else:
        assert all("optimizer_convergence_tolerance" not in event.payload for event in progress)
    if mode == "morphospace_stability":
        stability = next(event.payload for event in events if event.kind == "morphospace_progress")
        assert stability["weighted_fit_error"] == 8.0
        assert stability["long_window"]["window_iterations"] == 3
    if joint:
        live = next(event.payload for event in events if event.kind == "stopping_progress")
        assert live["iteration"] == final_iteration
        assert live["hits"] == {"deformetrica_1e-4": 2}
        assert "gradient_1e-6" in live["tracking"]
        assert live["relative_change"] is None and live["gradient_measure"] == 2e-5
        assert live["tolerance"] == config["project"]["atlas_stop"].get("tolerance")
    assert events[-1].payload["outcome"] == "completed"
    assert events[-1].payload["result_sha256"] == sha256_file(
        request.destination / "result.json"
    )


def test_small_cohort_storage_failure_stops_before_preparation(tmp_path, monkeypatch):
    request = _request(tmp_path)
    monkeypatch.setattr(execution_worker, "collect_preflight", lambda *a, **k: object())
    monkeypatch.setattr(
        execution_worker, "assess_reference_production_readiness",
        lambda _: SimpleNamespace(production_scale=False, ready=False, blockers=("Disk reserve",)),
    )
    monkeypatch.setattr(
        execution_worker, "prepare_run",
        lambda *a, **k: pytest.fail("Insufficient storage must be caught before preparation"),
    )
    code, events, _ = _run(request)
    assert code != 0
    assert events[-1].payload["outcome"] == "failed"
    assert "Disk reserve" in events[-1].payload["message"]
    assert not request.destination.exists()


def test_intermediate_review_wait_is_excluded_and_finish_reports_exporting(tmp_path, monkeypatch):
    request = _request(tmp_path)
    monkeypatch.setattr(execution_worker, "collect_preflight", lambda *a, **k: object())
    monkeypatch.setattr(execution_worker, "assess_reference_production_readiness",
                        lambda _: SimpleNamespace(production_scale=False, ready=True, blockers=()))
    config = load_config(request.config_path)
    config["project"].setdefault("parameter_provenance", {})["pilot_review"] = {
        "version": "accepted-pilot-review-v1", "interval_seconds": 600,
    }
    monkeypatch.setattr(execution_worker, "verify_prepared_run",
                        lambda _: {"effective_config": config})
    clock = [100.0]
    monkeypatch.setattr(execution_worker.time, "monotonic", lambda: clock[0])

    def prepare(*_a, **_k):
        request.destination.mkdir(parents=True)
        return request.destination

    def execute(_run, *, line_callback, activity_callback, **_kwargs):
        def line(now, value):
            clock[0] = now
            line_callback(value)

        line(101., "---------------- Iteration: 0 ----------------")
        line(105., ">> Log-likelihood = -1.000E+01 "
             "[ attachment = -8.000E+00 ; regularity = -2.000E+00 ]")
        line(110., "DF_PILOT_REVIEW waiting at accepted state 2")
        line(200., "DF_PILOT_REVIEW decision continue")
        line(201., "---------------- Iteration: 1 ----------------")
        line(205., ">> Log-likelihood = -9.000E+00 "
             "[ attachment = -7.000E+00 ; regularity = -2.000E+00 ]")
        line(210., "DF_PILOT_REVIEW waiting at accepted state 3")
        line(300., "DF_PILOT_REVIEW decision finish")
        activity_callback(200., "Writing the accepted result", "stdout")
        (request.destination / "result.json").write_text('{"status":"completed"}', encoding="utf-8")
        return 0

    monkeypatch.setattr(execution_worker, "prepare_run", prepare)
    monkeypatch.setattr(execution_worker, "execute_run", execute)
    monkeypatch.setattr(execution_worker, "collect_run_report",
                        lambda _: SimpleNamespace(checks=(), result={"status": "completed"}))
    code, events, stderr = _run(request)
    assert code == 0 and not stderr
    progress = [e.payload for e in events if e.kind == "progress"]
    assert [p["elapsed_seconds"] for p in progress] == [5., 15.]
    activity = [e.payload for e in events if e.kind == "activity"]
    assert activity[-1]["state"] == "exporting"


def test_reference_execution_worker_cancels_before_preparation_without_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request(tmp_path)
    command = json.dumps(DesktopReferenceWorkerCommand(request.request_id).as_dict()) + "\n"
    stream = _CommandStream(json.dumps(request.as_dict()) + "\n", command)
    original_verify = DesktopReferenceLaunchRequest.verify_launch_inputs
    original_command_from_dict = DesktopReferenceWorkerCommand.from_dict.__func__
    command_validated = threading.Event()

    def observe_validated_command(cls, value):
        parsed = original_command_from_dict(cls, value)
        command_validated.set()
        return parsed

    monkeypatch.setattr(
        DesktopReferenceWorkerCommand,
        "from_dict",
        classmethod(observe_validated_command),
    )

    def verify_after_command_thread(self: DesktopReferenceLaunchRequest) -> None:
        assert command_validated.wait(timeout=5)
        original_verify(self)

    monkeypatch.setattr(
        DesktopReferenceLaunchRequest,
        "verify_launch_inputs",
        verify_after_command_thread,
    )

    code, events, _stderr = _run(request, stream=stream)

    assert code == 130
    assert events[-1].payload["outcome"] == "stopped_before_prepare"
    assert not request.destination.exists()


def test_reference_execution_worker_consumes_queued_startup_cancel_synchronously(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request(tmp_path)
    command = json.dumps(DesktopReferenceWorkerCommand(request.request_id).as_dict()) + "\n"
    stream = _BufferedStartupCommandStream(
        json.dumps(request.as_dict()) + "\n",
        command,
    )
    prepared = False

    def reject_prepare(*_args, **_kwargs):
        nonlocal prepared
        prepared = True
        raise AssertionError("queued startup cancellation must prevent preparation")

    monkeypatch.setattr(execution_worker, "prepare_run", reject_prepare)

    code, events, _stderr = _run(request, stream=stream)

    assert code == 130
    assert events[-1].payload["outcome"] == "stopped_before_prepare"
    assert prepared is False
    assert not request.destination.exists()


def test_reference_execution_worker_reports_launch_validation_failure(
    tmp_path: Path,
) -> None:
    request = _request(tmp_path)
    request.config_path.write_text("changed\n", encoding="utf-8")

    code, events, _stderr = _run(request)

    assert code == 1
    assert events[-1].payload["outcome"] == "failed"
    assert "changed after" in events[-1].payload["message"]
    assert not request.destination.exists()


@pytest.mark.parametrize(("additional_iterations", "after_tolerance"), [
    (0, False), (300, False), (300, True),
])
def test_reference_execution_worker_prepares_resume_successor_without_source_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    additional_iterations: int,
    after_tolerance: bool,
) -> None:
    from diffeoforge.runs import ToleranceContinuation

    base = _request(tmp_path)
    source = (tmp_path / "runs" / "interrupted-001").resolve()
    continuation = ToleranceContinuation(301, 1000, 300, 601, 1e-6, 1e-7, "a" * 64, "b" * 64)
    plan = continuation if after_tolerance else None
    request = DesktopReferenceLaunchRequest(
        **{
            **base.__dict__,
            "destination": (tmp_path / "runs" / "resume-001").resolve(),
            "run_id": "resume-001",
            "resume_source": source,
            "additional_iterations": additional_iterations,
            "tolerance_continuation": plan,
        }
    )
    monkeypatch.setattr(
        DesktopReferenceLaunchRequest,
        "verify_launch_inputs",
        lambda _self: None,
    )
    monkeypatch.setattr(
        execution_worker,
        "collect_preflight",
        lambda _path: (_ for _ in ()).throw(AssertionError("resume must not re-read inputs")),
    )
    prepared = []

    def prepare(source_run, *, run_id, additional_iterations=0, **continuation_options):
        prepared.append((source_run, run_id, additional_iterations, continuation_options))
        request.destination.mkdir(parents=True)
        return request.destination

    def execute(run_directory, **_kwargs):
        assert run_directory == request.destination
        _kwargs["line_callback"]("------ Iteration: 301 ------")
        _kwargs["line_callback"]("Log-likelihood = -10 ; attachment = -8 ; regularity = -2")
        (request.destination / "result.json").write_text(
            '{"status":"completed"}\n', encoding="utf-8"
        )
        return 0

    if additional_iterations:
        from diffeoforge.config import load_config

        effective = load_config(request.config_path)
        effective["optimization"]["max_iterations"] = plan.maximum_iterations if plan else 600
        if plan:
            effective["optimization"]["convergence_tolerance"] = plan.tolerance
        monkeypatch.setattr(execution_worker, "verify_prepared_run", lambda _path: {
            "effective_config": effective,
        })
    monkeypatch.setattr(execution_worker, "prepare_resume_run", prepare)
    monkeypatch.setattr(execution_worker, "execute_run", execute)
    monkeypatch.setattr(
        execution_worker,
        "collect_run_report",
        lambda _path: SimpleNamespace(checks=(), result={"status": "completed"}),
    )

    code, events, _stderr = _run(request)

    assert code == 0
    expected_options = (
        {"after_tolerance": True, "expected_tolerance_continuation": plan} if plan else {}
    )
    assert prepared == [(source, "resume-001", additional_iterations, expected_options)]
    if additional_iterations:
        progress = next(event for event in events if event.kind == "progress").payload
        assert progress["maximum_iterations"] == (plan.maximum_iterations if plan else 600)
    assert events[-1].payload["outcome"] == "completed"


def test_final_export_worker_dispatches_export_adapter_without_optimizer(tmp_path, monkeypatch):
    from dataclasses import replace

    import diffeoforge.reference_final_export_recovery as recovery

    base = _request(tmp_path)
    source = (tmp_path / "runs" / "stopped-export").resolve()
    request = replace(base, resume_source=source, final_export_only=True)
    monkeypatch.setattr(DesktopReferenceLaunchRequest, "verify_launch_inputs", lambda _: None)

    def forbid(*args, **kwargs):
        raise AssertionError("An export-only request must not dispatch optimization")

    calls = []

    def prepare(saved, *, run_id):
        assert saved == source and run_id == request.run_id
        request.destination.mkdir(parents=True)
        calls.append("prepare_export")
        return request.destination

    def execute(run_directory, **callbacks):
        assert run_directory == request.destination
        assert callbacks["cancel_requested"]() is False
        callbacks["line_callback"]("DiffeoForge final mesh export started")
        callbacks["activity_callback"](5.0, "Writing specimen 1", "output/native.log")
        (run_directory / "result.json").write_text('{"status":"completed"}\n')
        calls.append("execute_export")
        return 0

    monkeypatch.setattr(execution_worker, "collect_preflight", forbid)
    monkeypatch.setattr(execution_worker, "prepare_run", forbid)
    monkeypatch.setattr(execution_worker, "prepare_resume_run", forbid)
    monkeypatch.setattr(execution_worker, "execute_run", forbid)
    monkeypatch.setattr(recovery, "prepare_final_export", prepare)
    monkeypatch.setattr(recovery, "execute_final_export", execute)
    monkeypatch.setattr(
        execution_worker, "collect_run_report",
        lambda _: SimpleNamespace(checks=(), result={"status": "completed"}),
    )
    code, events, errors = _run(request)
    assert code == 0 and not errors
    assert calls == ["prepare_export", "execute_export"]
    assert events[-1].payload["outcome"] == "completed"
    assert next(e for e in events if e.kind == "activity").payload["state"] == "exporting"
    assert not any(e.kind == "progress" for e in events)


def test_reference_worker_reuses_desktop_cached_preflight(tmp_path, monkeypatch):
    from diffeoforge.report import collect_preflight

    request = _request(tmp_path)
    config = yaml.safe_load(request.config_path.read_text())
    config["input"]["directory"] = str(ROOT / "examples/synthetic/meshes")
    config["input"]["template"] = str(ROOT / "examples/synthetic/meshes/template.vtk")
    config["input"]["subject_pattern"] = "subject-*.vtk"
    request.config_path.write_text(yaml.safe_dump(config))
    request = DesktopReferenceLaunchRequest(**{
        **request.__dict__, "expected_config_sha256": sha256_file(request.config_path),
    })
    preflight = collect_preflight(request.config_path, cache_project=request.config_path.parent)

    def forbid(*_args):
        raise AssertionError("Unchanged geometry must use the verified cached inspection")

    def prepare(_config, *, run_id, preflight, desktop_preview):
        assert desktop_preview is False
        assert len(preflight.subjects) == 5
        raise RuntimeError("safe preparation probe ended before creating a run")

    monkeypatch.setattr("diffeoforge.mesh.inspect_vtk", forbid)
    monkeypatch.setattr("diffeoforge.report._structural_quality", forbid)
    monkeypatch.setattr(execution_worker, "prepare_run", prepare)
    code, events, _stderr = _run(request)
    observed = [e.payload for e in events if e.kind == "inspection"]
    assert [e["state"] for e in observed] == ["hashing", "reused"] * 6
    assert observed[-1]["completed"] == len(preflight.subjects) + 1
    assert code == 1 and "safe preparation probe" in events[-1].payload["message"]
    assert not request.destination.exists()


def test_reference_worker_cancels_at_mesh_boundary_before_preparation(tmp_path, monkeypatch):
    from diffeoforge.report import PreflightInspectionProgress

    request = _request(tmp_path)
    stream = _CommandStream(json.dumps(request.as_dict()) + "\n")
    command_seen = threading.Event()
    original = DesktopReferenceWorkerCommand.from_dict.__func__

    def command(cls, value):
        parsed = original(cls, value)
        command_seen.set()
        return parsed

    def preflight(path, *, cache_project, progress_callback):
        assert cache_project == request.config_path.parent
        progress_callback(PreflightInspectionProgress(0, 2, "template", "template.vtk", "hashing"))
        stream._commands.put(json.dumps(DesktopReferenceWorkerCommand(request.request_id).as_dict()))
        assert command_seen.wait(timeout=5)
        progress_callback(PreflightInspectionProgress(1, 2, "template", "template.vtk", "reused"))
        raise AssertionError("Cancellation must prevent any next mesh check")

    def forbid(*_args, **_kwargs):
        raise AssertionError("Cancellation must prevent run preparation")

    monkeypatch.setattr(DesktopReferenceWorkerCommand, "from_dict", classmethod(command))
    monkeypatch.setattr(execution_worker, "collect_preflight", preflight)
    monkeypatch.setattr(execution_worker, "prepare_run", forbid)
    code, events, _stderr = _run(request, stream=stream)
    assert code == 130
    assert events[-1].payload["outcome"] == "stopped_before_prepare"
    assert not request.destination.exists()
