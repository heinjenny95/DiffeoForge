"""Contained Deformetrica preparation/execution worker for the desktop app."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from typing import Protocol, TextIO

from diffeoforge.desktop.compute_device import launch_evidence
from diffeoforge.desktop.pipe_input import (
    UnbufferedUtf8LineInput as _UnbufferedUtf8LineInput,
)
from diffeoforge.desktop.reference_prelaunch import DesktopReferenceLaunchRequest
from diffeoforge.desktop.reference_production_readiness import (
    assess_reference_production_readiness,
)
from diffeoforge.desktop.reference_progress import ReferenceProgressTracker
from diffeoforge.desktop.reference_worker_protocol import (
    DesktopReferenceWorkerCommand,
    DesktopReferenceWorkerEvent,
    DesktopReferenceWorkerProtocolError,
)
from diffeoforge.desktop.worker_protocol import parse_json_object, sha256_file
from diffeoforge.reference_atlas_stop import (
    MORPHOSPACE_STABILITY,
    OPTIMIZER_CONVERGENCE,
    atlas_iteration_limit,
    independent,
)
from diffeoforge.reference_morphospace_native import LIVE_PREFIX
from diffeoforge.reference_morphospace_stopping import read_morphospace_stability
from diffeoforge.reference_stopping import read_stopping_report
from diffeoforge.reference_stopping_native import LIVE_PREFIX as STOPPING_PREFIX
from diffeoforge.reference_stopping_native import criteria
from diffeoforge.report import PreflightInspectionProgress, collect_preflight
from diffeoforge.result_report import collect_run_report
from diffeoforge.runs import execute_run, prepare_resume_run, prepare_run, verify_prepared_run


class _PreflightCancelled(Exception):
    """Cooperative cancellation at a mesh inspection boundary."""


class _LineInput(Protocol):
    def readline(self) -> str: ...

    def __iter__(self) -> Iterator[str]: ...


def _request_from_stream(stream: _LineInput) -> DesktopReferenceLaunchRequest:
    line = stream.readline()
    if not line:
        raise ValueError("Reference execution worker requires one request JSON line")
    return DesktopReferenceLaunchRequest.from_dict(
        parse_json_object(line, "Reference execution worker request")
    )


def run_reference_execution_worker(
    *,
    stdin: _LineInput,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    """Prepare, execute, and verify one hash-bound Deformetrica run."""

    try:
        request = _request_from_stream(stdin)
    except (OSError, RuntimeError, TypeError, UnicodeError, ValueError) as error:
        print(f"REFERENCE_EXECUTION_PROTOCOL_ERROR: {error}", file=stderr, flush=True)
        return 2

    sequence = 0

    def emit(kind, payload) -> None:
        nonlocal sequence
        event = DesktopReferenceWorkerEvent(
            request_id=request.request_id,
            sequence=sequence,
            kind=kind,
            payload=payload,
        )
        stdout.write(event.to_json_line() + "\n")
        stdout.flush()
        sequence += 1

    def terminal(outcome: str, message: str) -> int:
        result_path = request.destination / "result.json"
        result_sha256 = sha256_file(result_path) if result_path.is_file() else None
        emit(
            "terminal",
            {
                "outcome": outcome,
                "destination": str(request.destination),
                "destination_exists": request.destination.exists(),
                "result_sha256": result_sha256,
                "message": message,
            },
        )
        return {
            "completed": 0,
            "stopped_before_prepare": 130,
            "prepared_not_executed": 130,
            "interrupted": 130,
            "failed": 1,
        }[outcome]

    cancel_event = threading.Event()
    parent_disconnected = threading.Event()
    command_errors: list[Exception] = []

    def accept_command(line: str) -> None:
        try:
            command = DesktopReferenceWorkerCommand.from_dict(
                parse_json_object(line, "Reference execution worker command")
            )
            if command.request_id != request.request_id:
                raise ValueError(
                    "Reference execution command request_id does not match the active run"
                )
        except (OSError, RuntimeError, TypeError, UnicodeError, ValueError) as error:
            command_errors.append(error)
        cancel_event.set()

    def read_commands() -> None:
        for line in stdin:
            if not line.strip():
                continue
            accept_command(line)
            return
        parent_disconnected.set()
        cancel_event.set()

    # The controller deliberately writes a request and any cancellation that was
    # queued before launch in one pipe write.  Consume that retained second line
    # synchronously when available: otherwise the main thread can win scheduling,
    # complete a tiny preflight, and create the immutable destination before the
    # command-reader thread has observed an already-queued cancellation.
    pop_buffered_line = getattr(stdin, "pop_buffered_line", None)
    startup_command = pop_buffered_line() if callable(pop_buffered_line) else None
    if startup_command is not None:
        if startup_command.strip():
            accept_command(startup_command)

    emit(
        "accepted",
        {
            "engine": request.engine,
            "config_sha256": request.expected_config_sha256,
            "destination": str(request.destination),
            "cancellation": "phase_dependent",
        },
    )
    if startup_command is None:
        command_thread = threading.Thread(
            target=read_commands,
            name="diffeoforge-reference-execution-command-reader",
            daemon=True,
        )
        command_thread.start()

    try:
        emit(
            "phase",
            {
                "phase": "verify_request",
                "message": "Reverifying reviewed configuration and destination binding.",
            },
        )
        request.verify_launch_inputs()
        if cancel_event.is_set():
            if parent_disconnected.is_set():
                return 130
            return terminal("stopped_before_prepare", "Cancelled before run preparation.")

        emit(
            "phase",
            {
                "phase": "preflight",
                "message": (
                    "Revalidating meshes and effective Deformetrica parameters."
                    if request.resume_source is None
                    else (
                        "Reverifying source evidence, protected inputs, "
                        "terminal inventory, and checkpoint."
                    )
                ),
            },
        )
        preflight = None
        if request.resume_source is None:
            def observe_inspection(progress: PreflightInspectionProgress) -> None:
                if cancel_event.is_set():
                    raise _PreflightCancelled
                emit("inspection", vars(progress))

            try:
                preflight = collect_preflight(
                    request.config_path, cache_project=request.config_path.parent,
                    progress_callback=observe_inspection,
                )
            except _PreflightCancelled:
                if parent_disconnected.is_set():
                    return 130
                return terminal(
                    "stopped_before_prepare",
                    "Cancelled during mesh preflight; no run was prepared.",
                )
            production_readiness = assess_reference_production_readiness(preflight)
            if not production_readiness.ready:
                raise RuntimeError(
                    "Reference storage/recovery readiness failed: "
                    + " ".join(production_readiness.blockers)
                )
        if cancel_event.is_set():
            if parent_disconnected.is_set():
                return 130
            return terminal("stopped_before_prepare", "Cancelled after preflight.")

        emit(
            "phase",
            {
                "phase": "prepare",
                "message": (
                    "Preparing a separate saved-state export."
                    if request.final_export_only else
                    "Creating the immutable reviewed Deformetrica run."
                    if request.resume_source is None
                    else "Creating a new immutable Deformetrica resume successor."
                ),
            },
        )
        if request.final_export_only:
            from diffeoforge.reference_final_export_recovery import prepare_final_export

            run_directory = prepare_final_export(request.resume_source, run_id=request.run_id)
        elif request.quality_continuation is not None:
            run_directory = prepare_resume_run(
                request.resume_source, run_id=request.run_id,
                **request.quality_continuation.resume_options(),
                expected_quality_continuation=request.quality_continuation,
            )
        elif request.tolerance_continuation is not None:
            run_directory = prepare_resume_run(
                request.resume_source,
                run_id=request.run_id,
                **request.tolerance_continuation.resume_options(),
                expected_tolerance_continuation=request.tolerance_continuation,
            )
        else:
            run_directory = (
                prepare_run(
                    request.config_path, run_id=request.run_id, preflight=preflight,
                    # The same worker also executes sealed pilot candidates and
                    # validation probes. Keep their own display declarations.
                    desktop_preview=request.run_id.startswith("desktop-ref-"),
                )
                if request.resume_source is None
                else prepare_resume_run(
                    request.resume_source,
                    run_id=request.run_id,
                    additional_iterations=request.additional_iterations,
                )
            )
        if run_directory.resolve() != request.destination:
            raise RuntimeError("Prepared reference destination differs from the reviewed request")
        if cancel_event.is_set():
            if parent_disconnected.is_set():
                return 130
            return terminal(
                "prepared_not_executed",
                "Cancelled after immutable preparation; Deformetrica was not started.",
            )

        # A successor may have a larger protected budget than its original config.
        config = verify_prepared_run(run_directory)["effective_config"]
        device = config["runtime"]["device"]
        emit(
            "phase",
            {
                "phase": "execute",
                **({} if request.final_export_only else {"configured_device": device}),
                "message": (
                    "Writing saved atlas trajectories and reconstructions (no optimization)."
                    if request.final_export_only else
                    "Deformetrica is running in the verified DiffeoForge runtime."
                    if request.resume_source is None
                    else (
                        "Deformetrica is continuing from the verified checkpoint in the "
                        "new successor."
                    )
                ),
            },
        )
        maximum_iterations = atlas_iteration_limit(config)
        policy = config["project"].get("atlas_stop", {})
        stop_mode = policy.get("mode")
        joint = independent(policy)
        if joint:
            primary_id, required_criteria = criteria(policy, maximum_iterations)
        tolerance = float(config["optimization"]["convergence_tolerance"])
        tracker = ReferenceProgressTracker(
            maximum_iterations,
            convergence_tolerance=tolerance,
            estimate_native_stop=stop_mode in (None, OPTIMIZER_CONVERGENCE),
        )
        started = time.monotonic()
        last_iteration: int | None = None
        last_morphospace_iteration: int | None = None
        last_stopping_iteration = -1
        latest_resources: Mapping[str, object] | None = None
        review_wait_started = None
        review_wait_seconds = 0.0
        review_finished = False
        export_started = False
        has_review = bool(
            config.get("project", {}).get("parameter_provenance", {}).get("pilot_review")
        )

        device_fields = None

        def execution_device():
            nonlocal device_fields
            if device_fields is None:
                # The started record is flushed before the first process callback.
                evidence = launch_evidence(run_directory, device)
                device_fields = {"execution_device": evidence} if evidence else {}
            return device_fields

        def observe_line(line: str) -> None:
            nonlocal last_iteration, review_wait_started, review_wait_seconds, review_finished
            nonlocal export_started, last_morphospace_iteration, last_stopping_iteration
            if cancel_event.is_set() or request.final_export_only:
                # execute_run delivers and verifies the backend cancellation.
                # Raising here would bypass that handshake on the next log line.
                return
            # A first-time KeOps build can precede the first objective by minutes.
            # Report a verified launch on its first output, not GPU activity.
            if device_fields is None and execution_device():
                observe_activity(time.monotonic() - started, None, None)
            if STOPPING_PREFIX in line:
                if not joint:
                    return
                try:
                    row = json.loads(line.split(STOPPING_PREFIX, 1)[1])
                    if (row["primary"] != stop_mode or row["primary_id"] != primary_id
                            or row["iteration"] <= last_stopping_iteration
                            or not required_criteria.keys() <= row["tracking"].keys()):
                        return
                    emit("stopping_progress", {
                        "tolerance": policy.get("tolerance"),
                        "maximum_iterations": maximum_iterations,
                        **{key: row[key] for key in (
                            "iteration", "primary", "primary_id", "hits", "tracking",
                            "relative_change", "gradient_measure", "joint_origin_iteration",
                        )},
                    })
                    last_stopping_iteration = row["iteration"]
                except (AttributeError, DesktopReferenceWorkerProtocolError, TypeError,
                        ValueError, KeyError):
                    pass
                return
            if LIVE_PREFIX in line:
                if stop_mode != MORPHOSPACE_STABILITY:
                    return
                # The native logger may prepend a timestamp. Only the verified
                # run report is authoritative for decisions and checkpoint identity.
                try:
                    row = json.loads(line.split(LIVE_PREFIX, 1)[1])
                    short, long = row, row["long_window"]
                    iteration = row["iteration"]
                    previews = []
                    for comparison in (short, long):
                        previous = comparison["previous_iteration"]
                        expected_window = 0 if previous is None else iteration - previous
                        if (comparison["window_iterations"] != expected_window
                                or (previous is not None and previous >= iteration)):
                            return
                        preview = {key: comparison[key] for key in (
                            "previous_iteration", "window_iterations", "status",
                            "cohort_percent", "max_subject_percent",
                        )}
                        preview["worst_subjects"] = comparison["worst_subjects"][:5]
                        previews.append(preview)
                    if (last_morphospace_iteration is None
                            or iteration > last_morphospace_iteration):
                        emit("morphospace_progress", {
                            **previews[0],
                            "iteration": iteration,
                            "weighted_fit_error": row["weighted_fit_error"],
                            "long_window": previews[1],
                        })
                        last_morphospace_iteration = iteration
                except (DesktopReferenceWorkerProtocolError, TypeError, ValueError, KeyError):
                    pass
                return
            if "DiffeoForge final mesh export started:" in line:
                export_started = True
            now = time.monotonic()
            if has_review and line.startswith("DF_PILOT_REVIEW waiting "):
                if review_wait_started is None:
                    review_wait_started = now
                return
            if has_review and line.startswith("DF_PILOT_REVIEW decision "):
                if review_wait_started is not None:
                    review_wait_seconds += now - review_wait_started
                    review_wait_started = None
                review_finished = line.strip() == "DF_PILOT_REVIEW decision finish"
                return
            progress = tracker.observe(
                line,
                elapsed_seconds=now - started - review_wait_seconds,
            )
            if progress is not None:
                last_iteration = progress.iteration
                payload = progress.as_dict()
                payload.update(execution_device())
                if stop_mode == OPTIMIZER_CONVERGENCE:
                    payload["optimizer_convergence_tolerance"] = tolerance
                emit("progress", payload)

        def observe_activity(
            elapsed_seconds: float,
            latest_message: str | None,
            log_source: str | None,
        ) -> None:
            state = (
                "exporting" if request.final_export_only or review_finished or export_started else
                "computing_first_iteration"
                if last_iteration is None
                else "optimizing"
            )
            emit(
                "activity",
                {
                    "state": state,
                    **({} if state == "exporting" else execution_device()),
                    "elapsed_seconds": elapsed_seconds,
                    "maximum_iterations": maximum_iterations,
                    "latest_message": (
                        latest_message
                        or "Deformetrica process is active; waiting for detailed optimizer output."
                    ),
                    "log_source": log_source,
                    "last_iteration": last_iteration,
                    "resources": latest_resources,
                },
            )

        def observe_resources(resources: Mapping[str, object]) -> None:
            nonlocal latest_resources
            latest_resources = dict(resources)
            emit("resources", latest_resources)

        execution = execute_run
        if request.final_export_only:
            from diffeoforge.reference_final_export_recovery import execute_final_export

            execution = execute_final_export
        with contextlib.redirect_stdout(stderr):
            return_code = execution(
                run_directory,
                line_callback=observe_line,
                activity_callback=observe_activity,
                resource_callback=observe_resources,
                cancel_requested=cancel_event.is_set,
            )

        emit(
            "phase",
            {
                "phase": "finalize",
                "message": "Inventorying outputs and terminal execution evidence.",
            },
        )
        emit(
            "phase",
            {
                "phase": "verify_result",
                "message": "Verifying lifecycle, inventory, convergence, and result hashes.",
            },
        )
        report = collect_run_report(run_directory)
        failed_checks = tuple(check.label for check in report.checks if check.status != "pass")
        if failed_checks:
            raise RuntimeError(
                "Terminal reference evidence failed: " + ", ".join(failed_checks)
            )
        if command_errors:
            raise command_errors[0]
        if parent_disconnected.is_set():
            return return_code
        if return_code == 130 or report.result["status"] == "interrupted":
            from diffeoforge.reference_atlas_handoff import EARLY_CHECK, is_initial_fit_review

            early = (run_directory / "output" / EARLY_CHECK).is_file()
            return terminal(
                "interrupted",
                "Flagged starting fits are ready for review. Joint optimization has not started."
                if early and is_initial_fit_review(run_directory) else
                "Early joint atlas checkpoint ready; review pilot anatomy before continuing."
                if early else
                "Deformetrica stopped after cancellation; terminal evidence was preserved.",
            )
        if return_code != 0 or report.result["status"] != "completed":
            from diffeoforge.reference_guard_failure import read_failure

            failure = read_failure(run_directory)
            if failure:
                raise RuntimeError(f"{failure['message']} [{failure['reason']}]")
            if joint and stop_mode == MORPHOSPACE_STABILITY and policy.get("unlimited_iterations"):
                ledger = read_stopping_report(run_directory) or {}
                end = ledger.get("terminal") or {}
                problem = {
                    "missing_distances": "Three consecutive distance matrices were unusable.",
                    "missing_comparisons": "An entire additional window had no valid comparison.",
                }.get(end.get("monitor_error"))
                if (problem and ledger.get("failed") and end.get("reason") == "backend_failure"
                        and end.get("export") == "not_started" and end.get("criterion") is None
                        and type(end.get("iteration")) is int):
                    raise RuntimeError(
                        f"Morphospace monitoring stopped at iteration {end['iteration']}. "
                        f"{problem} Stability is unconfirmed. Check specimen identities, "
                        "momenta and control points before resuming."
                    )
            raise RuntimeError(
                f"Deformetrica finished with return code {return_code} and "
                f"status {report.result['status']!r}"
            )
        if stop_mode is not None and not request.final_export_only:
            if read_morphospace_stability(run_directory) is None:
                raise RuntimeError("The accepted primary atlas stop assessment is missing.")
            if joint and read_stopping_report(run_directory) is None:
                raise RuntimeError("The joint stopping report could not be verified.")
        return terminal("completed", "Deformetrica completed and its result evidence verified.")
    except (OSError, RuntimeError, TypeError, UnicodeError, ValueError) as error:
        if parent_disconnected.is_set():
            return 1
        return terminal("failed", str(error) or type(error).__name__)


def main(
    argv: Sequence[str] | None = None,
    *,
    stdin: _LineInput | None = None,
) -> int:
    arguments = tuple(sys.argv[1:] if argv is None else argv)
    if arguments:
        print(
            "REFERENCE_EXECUTION_PROTOCOL_ERROR: command-line arguments are not supported",
            file=sys.stderr,
        )
        return 2
    return run_reference_execution_worker(
        stdin=sys.stdin if stdin is None else stdin,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )


def _process_main() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="strict", write_through=True)
    exit_code = main(stdin=_UnbufferedUtf8LineInput(sys.stdin.fileno()))
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(exit_code)


if __name__ == "__main__":
    _process_main()
