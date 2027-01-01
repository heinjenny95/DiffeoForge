"""Conservative pre-run planning ranges for Deformetrica reference atlases."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from diffeoforge.report import PreflightResult

_REFERENCE_PAIR_EVALUATIONS_PER_SECOND = 200_000_000.0
_KEOPS_GPU_KERNEL_TIME_FACTOR = 0.12

# These are advisory workload equivalents of 250 surfaces with 8,000 faces.
# The existing checkpoint cadence contract is separate and stays unchanged.
_FIXED_PAIR_NOTICE = 250 * 8_000**2
_REPEATED_PAIR_NOTICE = 2 * _FIXED_PAIR_NOTICE


@dataclass(frozen=True)
class SurfaceWorkload:
    """Direct full-resolution pair counts, independent of the stopping rule."""

    fixed_pairs: int
    repeated_pairs: int
    largest: tuple[str, ...]
    largest_share: float
    uneven: bool

    @property
    def costly(self) -> bool:
        return (self.fixed_pairs >= _FIXED_PAIR_NOTICE
                or self.repeated_pairs >= _REPEATED_PAIR_NOTICE)

    @property
    def summary(self) -> str:
        return (f"{self.fixed_pairs:,} triangle pairs at setup · "
                f"{self.repeated_pairs:,} per full surface evaluation")

    @property
    def warning(self) -> str:
        if not (self.costly or self.uneven):
            return ""
        names = ", ".join(self.largest)
        reason = "Heavy surface workload" if self.costly else "Uneven mesh sizes"
        return (
            f"{reason}. {names} account{'s' if len(self.largest) == 1 else ''} for "
            f"{self.largest_share:.1%} of fixed target pairs. "
            "Pilot timing may miss this cost. Check the first full-cohort timings "
            "before leaving the run unattended."
        )


def surface_workload(
    template_faces: int, subjects: Sequence[tuple[str, int]],
) -> SurfaceWorkload:
    """One cached norm per target, one source norm and cross term per specimen."""
    ranked = sorted(subjects, key=lambda item: -item[1])
    sizes = [size for _, size in ranked]
    fixed = sum(n * n for n in sizes)
    leaders = ranked[:2] if len(ranked) > 2 else ranked[:1]
    return SurfaceWorkload(
        fixed, template_faces * sum(template_faces + n for n in sizes),
        tuple(Path(name).name for name, _ in leaders),
        sum(n * n for _, n in leaders) / fixed,
        sizes[0] >= 8_000 and sizes[0] >= 2 * sizes[-1],
    )


def cohort_workload(preflight: PreflightResult) -> SurfaceWorkload:
    return surface_workload(
        preflight.template.cells, [(s.path, s.cells) for s in preflight.subjects],
    )


@dataclass
class AtlasTimingCheck:
    """Measure the actual job, keeping all accepted steps and the original budget."""

    first: tuple[int, float] | None = None
    latest: tuple[int, float] | None = None

    def observe(
        self, iteration: int, elapsed: float, recent: float | None,
        expected: float | None,
    ) -> str:
        if self.first is None or self.latest is None:
            self.first = self.latest = iteration, elapsed
            return ""
        if iteration <= self.latest[0] or elapsed < self.latest[1]:
            return ""
        self.latest = iteration, elapsed
        # Before the regular rolling estimate warms up, use the actual deltas
        # between logged objectives. The first log includes setup and possibly
        # individual initialization. Resumes and sparse logs need index deltas.
        steps = iteration - self.first[0]
        rate = recent if recent is not None else (elapsed - self.first[1]) / steps
        if not math.isfinite(rate) or rate <= 0.0:
            return ""
        slow = expected is not None and rate >= max(15.0, 3.0 * expected)
        if rate < 60.0 and not slow:
            return ""
        detail = "Slower than the planning rate" if slow else "Long joint steps"
        basis = "first step" if steps == 1 else f"first {steps} steps"
        if recent is not None:
            basis = "recent rate"
        # A first accepted step may contain several full line-search trials.
        # Warn immediately, but do not extrapolate that one-off cost.
        context = (
            f"At this rate 100 steps take {rate / 36:.1f} h. "
            if recent is not None and steps >= 5
            else "Early step times can vary. "
        )
        return (
            f"{detail} · {rate:.1f} s/step ({basis}, including line searches). "
            f"{context}"
            "Check the workload before leaving this run unattended."
        )

    def waiting(self, elapsed: float) -> str:
        """A missing first log or a long interval is not evidence of failure."""
        last = self.latest
        gap = elapsed - (last[1] if last else 0.0)
        if gap < 300.0:
            return ""
        if last is None:
            return (
                f"No joint objective logged after {gap / 60:.0f} min including setup. "
                "Check the event log and resources. A large first evaluation can take time."
            )
        return (
            f"{gap / 60:.0f} min since the last joint objective. Check the event log "
            "and resources. A line search can evaluate the full cohort several times."
        )


@dataclass(frozen=True)
class ReferenceRuntimeEstimate:
    """One deliberately broad, non-benchmark pre-run planning estimate."""

    lower_seconds: float
    typical_seconds: float
    upper_seconds: float
    seconds_per_iteration: float
    lower_iterations: int
    typical_iterations: int
    maximum_iterations: int
    pair_evaluations_per_iteration: int
    confidence: str = "very_low"
    basis: str = "engineering_heuristic"
    pilot_observation_count: int = 0
    postprocessing_lower_seconds: float = 10.0
    postprocessing_typical_seconds: float = 30.0
    postprocessing_upper_seconds: float = 120.0

    def __post_init__(self) -> None:
        numeric = (
            self.lower_seconds,
            self.typical_seconds,
            self.upper_seconds,
            self.seconds_per_iteration,
            self.postprocessing_lower_seconds,
            self.postprocessing_typical_seconds,
            self.postprocessing_upper_seconds,
        )
        if not all(math.isfinite(value) and value > 0 for value in numeric):
            raise ValueError("runtime estimate durations must be positive and finite")
        if not self.lower_seconds <= self.typical_seconds <= self.upper_seconds:
            raise ValueError("runtime estimate bounds must contain the typical value")
        if not (
            1
            <= self.lower_iterations
            <= self.typical_iterations
            <= self.maximum_iterations
        ):
            raise ValueError("runtime estimate iteration assumptions are inconsistent")
        if self.pair_evaluations_per_iteration < 1:
            raise ValueError("runtime estimate workload must be positive")
        if not (
            self.postprocessing_lower_seconds
            <= self.postprocessing_typical_seconds
            <= self.postprocessing_upper_seconds
        ):
            raise ValueError("postprocessing estimate bounds are inconsistent")


def estimate_reference_runtime(
    preflight: PreflightResult,
) -> ReferenceRuntimeEstimate:
    """Estimate a broad range from cohort geometry and effective parameters.

    This is an engineering planning heuristic, not a hardware benchmark or a
    convergence prediction. The live estimate replaces it after optimizer output
    has been observed.
    """

    if not isinstance(preflight, PreflightResult):
        raise TypeError("preflight must be a PreflightResult")
    config = preflight.config
    model = config["model"]
    deformation = model["deformation"]
    optimization = config["optimization"]
    runtime = config["runtime"]

    template_faces = int(preflight.template.cells)
    subject_faces = tuple(int(subject.cells) for subject in preflight.subjects)
    work = cohort_workload(preflight)
    pair_evaluations = work.repeated_pairs
    initial_target_pairs = work.fixed_pairs

    timepoints = int(deformation["timepoints"])
    trajectory_factor = 0.70 + 0.30 * (timepoints / 10.0)
    if bool(deformation["use_rk2"]):
        trajectory_factor *= 1.45

    diagonal = float(preflight.template.bounding_box_diagonal)
    spacing_ratio = float(deformation["initial_control_point_spacing"]) / diagonal
    relative_control_density = max(0.25, (0.15 / max(0.075, spacing_ratio)) ** 3)
    control_factor = 0.75 + 0.25 * relative_control_density

    threads = max(1, int(runtime["threads"]))
    thread_factor = (4.0 / threads) ** 0.70
    seconds_per_iteration = (
        0.10
        + pair_evaluations
        / _REFERENCE_PAIR_EVALUATIONS_PER_SECOND
        * trajectory_factor
        * control_factor
        * thread_factor
    )
    gpu_kernels = runtime["device"] == "cuda"
    if gpu_kernels:
        seconds_per_iteration *= _KEOPS_GPU_KERNEL_TIME_FACTOR

    maximum_iterations = int(optimization["max_iterations"])
    total_faces = template_faces + sum(subject_faces)
    subject_count = len(subject_faces)
    postprocessing_lower = 8.0 + total_faces / 100_000.0
    postprocessing_typical = 20.0 + total_faces / 30_000.0 + subject_count * 0.25
    postprocessing_upper = 60.0 + total_faces / 8_000.0 + subject_count * 1.5
    calibration_result = (
        config.get("project", {})
        .get("parameter_provenance", {})
        .get("recommendation", {})
        .get("calibration_result", {})
    )
    runtime_calibration = (
        calibration_result.get("runtime_calibration", {})
        if isinstance(calibration_result, dict)
        else {}
    )
    observations = (
        runtime_calibration.get("observations", [])
        if isinstance(runtime_calibration, dict)
        else []
    )
    pilot_subject_count = (
        int(runtime_calibration.get("pilot_subject_count", 0))
        if isinstance(runtime_calibration, dict)
        else 0
    )
    calibrated_samples: list[tuple[float, int]] = []
    # Legacy timings have no per-subject geometry. Count scaling can conceal
    # a large excluded mesh. Only use it on similarly sized, low-cost cohorts.
    comparable = (
        not work.costly and not work.uneven
        and max(subject_faces) <= 1.25 * min(subject_faces)
    )
    if comparable and 0 < pilot_subject_count <= subject_count and isinstance(observations, list):
        for observation in observations:
            if not isinstance(observation, dict):
                continue
            # A continuation reports a cumulative index but only the new
            # segment's duration. An export-only recovery has no step timing.
            if str(observation.get("candidate_id", "")).startswith(
                ("continue-", "recovery-", "export-")
            ):
                continue
            try:
                duration = float(observation["runtime_seconds"])
                final_iteration = int(observation["final_iteration"])
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(duration) and duration > 0 and final_iteration >= 1:
                calibrated_samples.append((duration, final_iteration))
    if len(calibrated_samples) >= 3:
        scaled_rates = sorted(
            duration / (final_iteration + 1) / pilot_subject_count
            * len(preflight.subjects)
            for duration, final_iteration in calibrated_samples
        )
        observed_iterations = sorted(
            min(maximum_iterations, final_iteration)
            for _duration, final_iteration in calibrated_samples
        )
        seconds_per_iteration = float(statistics.median(scaled_rates))
        lower_iterations = max(
            min(3, maximum_iterations),
            observed_iterations[round((len(observed_iterations) - 1) * 0.20)],
        )
        typical_iterations = max(
            lower_iterations,
            round(statistics.median(observed_iterations)),
        )
        upper_iterations = min(
            maximum_iterations,
            max(
                typical_iterations,
                observed_iterations[
                    round((len(observed_iterations) - 1) * 0.90)
                ],
            ),
        )
        lower_seconds = (
            seconds_per_iteration * (lower_iterations + 1) * 0.8
            + postprocessing_lower
        )
        typical_seconds = (
            seconds_per_iteration * (typical_iterations + 1)
            + postprocessing_typical
        )
        upper_seconds = (
            seconds_per_iteration * (upper_iterations + 1) * 1.4
            + postprocessing_upper
        )
        return ReferenceRuntimeEstimate(
            lower_seconds=lower_seconds,
            typical_seconds=typical_seconds,
            upper_seconds=upper_seconds,
            seconds_per_iteration=seconds_per_iteration,
            lower_iterations=lower_iterations,
            typical_iterations=typical_iterations,
            maximum_iterations=maximum_iterations,
            pair_evaluations_per_iteration=pair_evaluations,
            confidence="pilot_calibrated",
            basis="same-project_pilot_observations",
            pilot_observation_count=len(calibrated_samples),
            postprocessing_lower_seconds=postprocessing_lower,
            postprocessing_typical_seconds=postprocessing_typical,
            postprocessing_upper_seconds=postprocessing_upper,
        )

    lower_iterations = min(
        maximum_iterations,
        max(5, round(maximum_iterations * 0.20)),
    )
    typical_iterations = min(
        maximum_iterations,
        max(12, round(maximum_iterations * 0.60)),
    )
    # Observed pilot durations above already include setup. For the uncalibrated
    # estimate, charge target norms once, independently of shooting resolution.
    target_seconds = initial_target_pairs / _REFERENCE_PAIR_EVALUATIONS_PER_SECOND * thread_factor
    if gpu_kernels:
        target_seconds *= _KEOPS_GPU_KERNEL_TIME_FACTOR
    setup_seconds = 25.0 + total_faces / 20_000.0 + target_seconds
    if gpu_kernels:
        # A cold PyKeOps cache may compile formula-specific CUDA kernels once.
        setup_seconds += 90.0
    lower_seconds = (
        setup_seconds
        + seconds_per_iteration * lower_iterations * 0.35
        + postprocessing_lower
    )
    typical_seconds = (
        setup_seconds
        + seconds_per_iteration * typical_iterations
        + postprocessing_typical
    )
    upper_seconds = (
        setup_seconds
        + seconds_per_iteration * maximum_iterations * 2.0
        + postprocessing_upper
    )

    return ReferenceRuntimeEstimate(
        lower_seconds=lower_seconds,
        typical_seconds=typical_seconds,
        upper_seconds=upper_seconds,
        seconds_per_iteration=seconds_per_iteration,
        lower_iterations=lower_iterations,
        typical_iterations=typical_iterations,
        maximum_iterations=maximum_iterations,
        pair_evaluations_per_iteration=pair_evaluations,
        postprocessing_lower_seconds=postprocessing_lower,
        postprocessing_typical_seconds=postprocessing_typical,
        postprocessing_upper_seconds=postprocessing_upper,
    )
