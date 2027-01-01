"""Verified geometry for calibration and post-fit atlas screening.

The original calibration evidence contract retains its nearest-vertex
proxy. Atlas point-to-surface evidence has a separate type and opt-in
collector. Neither measurement is the Deformetrica attachment objective.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

import numpy as np

from diffeoforge.analysis.reference_convergence_visualization import (
    detect_reference_stop_evidence,
)
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import (
    TriangleMesh,
    read_vtk_arrays_with_metadata,
    read_vtk_polydata,
    read_vtk_polydata_with_metadata,
    sha256_file,
)
from diffeoforge.mesh_quality import assess_triangle_mesh
from diffeoforge.reference_export_history import verified_export_history
from diffeoforge.result_report import (
    RunReport,
    _load_inventory,
    collect_run_report,
    verified_terminal_log,
)
from diffeoforge.runs import _read_manifest, run_io_path, run_status

_ESTIMATED_TEMPLATE_MARKER = "__EstimatedParameters__Template_"
_RECONSTRUCTION_MARKER = "__Reconstruction__"
_SUBJECT_MARKER = "__subject_"
_MAX_DISTANCE_VERTICES = 5_000
_DISTANCE_BLOCK_SIZE = 512
CONVERGENCE_SIGNALS = ("tolerance_threshold", "lbfgs_tolerance")


@dataclass(frozen=True)
class AtlasSurfaceMetrics:
    """Specimen-level absolute P95 for screening, with complete directional evidence."""

    subject_residual_p95: tuple[tuple[str, float], ...]
    surface_by_subject: dict[str, dict]
    distortion_p95: float
    invalid_face_count: int
    crossings_by_subject: dict[str, dict] | None = None


@dataclass(frozen=True)
class ReferenceCalibrationRunMetrics:
    """Auditable automatic evidence extracted from one immutable pilot run."""

    metric_version: str
    completed: bool
    converged: bool
    optimizer_stop_signal: str
    stop_interpretation: str
    final_iteration: int | None
    maximum_iterations: int | None
    residual_p95: float
    residual_median: float
    resampling_sensitivity: float
    deformation_energy: float
    attachment_objective_magnitude: float
    distortion_p95: float
    invalid_face_count: int
    runtime_seconds: float
    subject_reconstruction_count: int
    atlas_path: str
    notes: tuple[str, ...]
    subject_residual_p95: tuple[tuple[str, float], ...] = ()
    # Keep the live path for callers working with this open run. Persist only
    # the output-relative inventory entry and the hash of the measured bytes.
    atlas_reference: tuple[str, str] | None = None

    def as_manifest(self) -> dict[str, object]:
        return {
            "metric_version": self.metric_version,
            "completed": self.completed,
            "converged": self.converged,
            "optimizer_stop_signal": self.optimizer_stop_signal,
            "stop_interpretation": self.stop_interpretation,
            "final_iteration": self.final_iteration,
            "maximum_iterations": self.maximum_iterations,
            "residual_p95": self.residual_p95,
            "residual_median": self.residual_median,
            "resampling_sensitivity": self.resampling_sensitivity,
            "deformation_energy": self.deformation_energy,
            "attachment_objective_magnitude": self.attachment_objective_magnitude,
            "distortion_p95": self.distortion_p95,
            "invalid_face_count": self.invalid_face_count,
            "runtime_seconds": self.runtime_seconds,
            "subject_reconstruction_count": self.subject_reconstruction_count,
            **(
                {"atlas_path": self.atlas_reference[0], "atlas_sha256": self.atlas_reference[1]}
                if self.atlas_reference else {"atlas_path": self.atlas_path}
            ),
            "subject_residual_p95": dict(self.subject_residual_p95),
            "notes": list(self.notes),
            "metric_definitions": {
                "residual_p95": (
                    "Pooled symmetric nearest-vertex distance p95 after deterministic "
                    "sampling; this is a geometric QC proxy, not the Deformetrica "
                    "attachment objective."
                ),
                "resampling_sensitivity": (
                    "Relative difference between interleaved deterministic halves of "
                    "the pooled surface-distance observations."
                ),
                "deformation_energy": (
                    "Absolute final logged Deformetrica regularity term; reported as "
                    "an optimizer comparison proxy, not physical energy."
                ),
                "distortion_p95": (
                    "P95 absolute log triangle-area ratio pooled across the final atlas "
                    "and every subject reconstruction relative to the initial template "
                    "with identical ordered connectivity."
                ),
                "subject_residual_p95": (
                    "Symmetric nearest-vertex distance p95 reported separately for "
                    "every immutable pilot subject, used for stability resampling."
                ),
            },
        }


def _safe_output_path(run: Path, relative_value: object) -> Path:
    relative = PurePosixPath(str(relative_value))
    if (
        relative.is_absolute()
        or PureWindowsPath(str(relative_value)).drive
        or "\\" in str(relative_value)
        or relative.as_posix() != relative_value
        or not relative.parts
        or "." in relative.parts
        or ".." in relative.parts
    ):
        raise ConfigurationError(
            f"Calibration output inventory contains an unsafe path: {relative}"
        )
    candidate = run_io_path(run.resolve() / "output") / relative
    if candidate.resolve() != candidate or not candidate.is_file():
        raise ConfigurationError(f"Calibration output is missing or redirected: {relative}")
    return candidate


def _safe_staged_input_path(run: Path, record: object) -> Path:
    if not isinstance(record, dict):
        raise ConfigurationError("Run input inventory contains an invalid record")
    relative = PurePosixPath(str(record.get("staged_path", "")))
    if (
        relative.is_absolute()
        or not relative.parts
        or "." in relative.parts
        or ".." in relative.parts
    ):
        raise ConfigurationError(f"Run input inventory contains an unsafe path: {relative}")
    run = run.resolve()
    path = run.joinpath(*relative.parts)
    if not path.is_relative_to(run) or path.resolve() != path or not path.is_file():
        raise ConfigurationError(f"Staged run input is missing or symbolic: {relative}")
    geometry = record.get("geometry")
    if not isinstance(geometry, dict):
        raise ConfigurationError(f"Staged run input lacks geometry evidence: {relative}")
    if path.stat().st_size != int(geometry.get("bytes", -1)) or sha256_file(path) != str(
        geometry.get("sha256", "")
    ):
        raise ConfigurationError(f"Staged run input changed after preparation: {relative}")
    return path


def _bound_subjects(subjects, records, *, atlas_config=None):
    """Keep the original file identities through asynchronous measurement batches."""
    from diffeoforge.atlas_surface_qc import BoundSurface

    bound = {}
    for record in records:
        if record.get("role") != "subject":
            continue
        name = PurePosixPath(record["staged_path"]).name
        if name in bound or name not in subjects:
            raise ConfigurationError("Ambiguous staged surface inventory")
        geometry = record["geometry"]
        bound[name] = BoundSurface(subjects[name], geometry["sha256"], geometry["bytes"])
    if bound.keys() != subjects.keys():
        raise ConfigurationError("Incomplete staged surface inventory")
    if atlas_config is not None:
        from diffeoforge.reference_atlas_handoff import initialization

        plan = initialization(atlas_config)
        if plan and plan.get("subject_sha256") != {n: t.sha256 for n, t in bound.items()}:
            raise ConfigurationError("Atlas QC targets differ from the original aligned cohort")
    return bound


def _atlas_record(
    inventory: Sequence[Mapping[str, object]], config: Mapping,
) -> Mapping[str, object]:
    """Apply the same unique atlas selection at collection and comparison."""
    regional = config["project"].get("parameter_provenance", {}).get("regional_fit")
    records = []
    for record in inventory:
        name = PurePosixPath(str(record["path"])).name
        if _ESTIMATED_TEMPLATE_MARKER not in name or not name.casefold().endswith(".vtk"):
            continue
        if regional:
            object_id = config["model"]["object_id"]
            if f"__Template_{object_id}__" not in name and not name.endswith(
                f"__Template_{object_id}.vtk"
            ):
                continue
        records.append(record)
    if len(records) != 1:
        raise ConfigurationError(
            "Calibration run must contain exactly one estimated atlas template"
        )
    return records[0]


def _inventory_vtk(
    report: RunReport,
    marker: str,
) -> tuple[tuple[str, Path], ...]:
    values: list[tuple[str, Path]] = []
    for record in report.inventory:
        relative = str(record["path"])
        name = PurePosixPath(relative).name
        if marker in name and name.casefold().endswith(".vtk"):
            values.append((relative, _safe_output_path(report.run_directory, relative)))
    return tuple(sorted(values))


def _sample_vertices(vertices) -> np.ndarray:
    values = np.asarray(vertices, dtype=np.float64)
    if values.shape[0] <= _MAX_DISTANCE_VERTICES:
        return values
    indices = np.linspace(
        0,
        values.shape[0] - 1,
        num=_MAX_DISTANCE_VERTICES,
        dtype=np.int64,
    )
    return values[indices]


def _directed_nearest_distances(source: np.ndarray, target: np.ndarray) -> np.ndarray:
    if not len(source) or not len(target):
        raise ConfigurationError("Surface-distance QC requires nonempty meshes")
    result = np.empty(len(source), dtype=np.float64)
    for start in range(0, len(source), _DISTANCE_BLOCK_SIZE):
        block = source[start : start + _DISTANCE_BLOCK_SIZE]
        squared = np.sum((block[:, None, :] - target[None, :, :]) ** 2, axis=2)
        result[start : start + len(block)] = np.sqrt(np.min(squared, axis=1))
    return result


def symmetric_nearest_vertex_distances(
    first: TriangleMesh,
    second: TriangleMesh,
) -> np.ndarray:
    """Return deterministic sampled bidirectional nearest-vertex distances."""

    return _vertex_distances(first.vertices, second.vertices)


def _vertex_distances(first, second):
    first_points = _sample_vertices(first)
    second_points = _sample_vertices(second)
    return np.concatenate(
        (
            _directed_nearest_distances(first_points, second_points),
            _directed_nearest_distances(second_points, first_points),
        )
    )


def _triangle_areas(mesh: TriangleMesh) -> np.ndarray:
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    triangles = np.asarray(mesh.triangles, dtype=np.int64)
    first = vertices[triangles[:, 1]] - vertices[triangles[:, 0]]
    second = vertices[triangles[:, 2]] - vertices[triangles[:, 0]]
    return 0.5 * np.linalg.norm(np.cross(first, second), axis=1)


def _surface_log_area_distortion(
    reference: TriangleMesh,
    deformed: TriangleMesh,
) -> np.ndarray:
    if reference.triangles != deformed.triangles or len(reference.vertices) != len(
        deformed.vertices
    ):
        raise ConfigurationError(
            "Atlas or reconstruction connectivity differs from the initial template; "
            "triangle-area distortion is undefined"
        )
    reference_area = _triangle_areas(reference)
    deformed_area = _triangle_areas(deformed)
    valid = (reference_area > 0.0) & (deformed_area > 0.0)
    if not np.all(valid):
        raise ConfigurationError(
            "Initial template, atlas, or reconstruction contains zero-area triangles"
        )
    return np.abs(np.log(deformed_area / reference_area))


def _subject_from_reconstruction_name(name: str) -> str:
    if _SUBJECT_MARKER not in name:
        raise ConfigurationError(f"Could not identify subject in reconstruction filename: {name}")
    value = name.split(_SUBJECT_MARKER, 1)[1]
    if not value.casefold().endswith(".vtk"):
        raise ConfigurationError(f"Unexpected reconstruction extension: {name}")
    return value[:-4]


def _run_duration(report: RunReport) -> float:
    try:
        value = float(report.result["duration_seconds"])
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigurationError("Calibration result does not contain a valid duration") from error
    if not math.isfinite(value) or value < 0:
        raise ConfigurationError("Calibration result duration is invalid")
    return value


def collect_reference_calibration_run_metrics(
    run_directory: Path | str,
    *,
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> ReferenceCalibrationRunMetrics:
    """Verify a completed run and derive deterministic calibration evidence."""

    run = Path(run_directory).expanduser().resolve()
    report = collect_run_report(run)
    failures = [check.label for check in report.checks if check.status != "pass"]
    if failures:
        raise ConfigurationError("Calibration run evidence failed: " + ", ".join(failures))
    return _collect_reference_calibration_metrics_from_report(
        report, progress_callback=progress_callback
    )


def _collect_reference_calibration_metrics_from_report(
    report: RunReport,
    *,
    progress_callback: Callable[[int, int, str], None] | None = None,
    atlas_surface: bool = False,
    legacy_surface: bool = False,
    screen_crossings: bool = False,
) -> ReferenceCalibrationRunMetrics | AtlasSurfaceMetrics:
    """Derive QC from the full report already verified in this open operation."""
    run = report.run_directory
    if report.result["status"] != "completed":
        raise ConfigurationError("Automatic calibration metrics require a completed pilot run")
    atlas_record = _atlas_record(report.inventory, report.manifest["effective_config"])
    atlas_path = _safe_output_path(run, atlas_record["path"])
    regional = report.manifest["effective_config"]["project"].get(
        "parameter_provenance", {}).get("regional_fit")
    if regional:
        object_id = report.manifest["effective_config"]["model"]["object_id"]
    recovery_history = None
    objective_rows = report.convergence
    if not objective_rows:
        recovery_history, _paths = verified_export_history(run, report)
        objective_rows = recovery_history.rows
    reconstructions = _inventory_vtk(report, _RECONSTRUCTION_MARKER)
    if regional:
        reconstructions = [(name, path) for name, path in reconstructions
                           if f"__Reconstruction__{object_id}__subject_" in name]
    input_records = report.manifest.get("inputs")
    if not isinstance(input_records, list):
        raise ConfigurationError("Run manifest contains no staged input inventory")
    template_records = [
        record
        for record in input_records
        if isinstance(record, dict) and record.get("role") == "template"
    ]
    if len(template_records) != 1:
        raise ConfigurationError("Run manifest must bind exactly one staged template")
    template_path = _safe_staged_input_path(run, template_records[0])
    if regional:
        from diffeoforge.regional_fit import read_plan

        plan = read_plan(report.manifest['effective_config'])
        grid = plan.get('residual', {}).get('original_source_grid')
        if grid:
            template_path = run / 'input/regional' / grid['copy']
            if (Path(grid['copy']).name != grid['copy']
                    or sha256_file(template_path) != grid['sha256']):
                raise ConfigurationError('Regional original-source grid changed')
    subjects = {
        path.name: path
        for record in input_records
        if isinstance(record, dict) and record.get("role") == "subject"
        for path in (_safe_staged_input_path(run, record),)
    }
    if not subjects:
        raise ConfigurationError("Calibration run contains no pilot subjects")
    targets = _bound_subjects(
        subjects, input_records,
        atlas_config=report.manifest["effective_config"] if atlas_surface else None,
    )
    by_subject: dict[str, Path] = {}
    for relative, path in reconstructions:
        subject = _subject_from_reconstruction_name(PurePosixPath(relative).name)
        if subject in by_subject:
            raise ConfigurationError(
                f"Calibration run contains duplicate reconstruction for {subject}"
            )
        by_subject[subject] = path
    if set(by_subject) != set(subjects):
        raise ConfigurationError(
            "Calibration reconstructions do not match the immutable pilot cohort; "
            f"missing={sorted(set(subjects) - set(by_subject))}, "
            f"unexpected={sorted(set(by_subject) - set(subjects))}"
        )

    distance_parts: list[np.ndarray] = []
    subject_residuals: list[tuple[str, float]] = []
    initial_template = read_vtk_polydata(template_path)
    invalid_faces = 0
    distortion_parts: list[np.ndarray] = []

    def assess_surface(surface: TriangleMesh) -> None:
        nonlocal invalid_faces
        quality = assess_triangle_mesh(surface.vertices, surface.triangles)
        invalid_faces += (
            quality.zero_area_faces + quality.zero_length_edge_faces + quality.undefined_angle_faces
        )
        distortion_parts.append(_surface_log_area_distortion(initial_template, surface))

    atlas_metadata, atlas = read_vtk_polydata_with_metadata(atlas_path)
    if (
        atlas_record.get("sha256") != atlas_metadata.sha256
        or atlas_record.get("bytes") != atlas_metadata.bytes
    ):
        raise ConfigurationError("Estimated atlas changed during calibration")
    assess_surface(atlas)
    crossings = None
    if screen_crossings:
        from diffeoforge.atlas_crossings import CrossingScreen

        if not atlas_surface or legacy_surface:
            raise ConfigurationError("Crossing review requires current surface QC")
        # Heartbeat from the existing result worker, throttled even for large grids.
        def heartbeat(done, label):
            last = None

            def progress():
                nonlocal last
                now = time.monotonic()
                if progress_callback is not None and (last is None or now - last >= 1):
                    progress_callback(done, len(subjects), f"Checking self-crossings · {label}")
                    last = now

            progress()
            return progress

        screen = CrossingScreen(
            atlas, atlas_metadata.sha256, progress=heartbeat(0, "estimated template")
        )
        crossings = {}
    del atlas
    if progress_callback is not None:
        progress_callback(0, len(subjects), "Checking registration geometry")
    if atlas_surface:
        from diffeoforge.atlas_surface_qc import surface_qc_many

        inventory = {row["path"]: row for row in report.inventory}
        names = sorted(subjects)
        surface_by_subject = {}

        def surface_pairs():
            for done, name in enumerate(names):
                # The exact reconstruction assessed for area and topology
                # supplies the complete opposing triangles for this pair.
                path = by_subject[name]
                metadata, mesh = read_vtk_polydata_with_metadata(path)
                record = inventory[path.relative_to(run_io_path(run / "output")).as_posix()]
                if metadata.sha256 != record["sha256"] or metadata.bytes != record["bytes"]:
                    raise ConfigurationError("Reconstruction changed during geometry review")
                if screen_crossings:
                    crossings[name] = screen.measure(
                        mesh, metadata.sha256, progress=heartbeat(done, name)
                    )
                assess_surface(mesh)
                yield targets[name], mesh

        measured = (surface_qc_many(surface_pairs(), legacy=True)
                    if legacy_surface else surface_qc_many(surface_pairs()))
        for index, (subject, row) in enumerate(zip(names, measured, strict=True), start=1):
            surface_by_subject[subject] = row
            subject_residuals.append((subject, row["p95"]))
            if progress_callback is not None:
                progress_callback(index, len(subjects), subject)
    else:
        for index, subject in enumerate(sorted(subjects), start=1):
            reconstruction = read_vtk_polydata(by_subject[subject])
            target = targets[subject]
            metadata, vertices, faces = read_vtk_arrays_with_metadata(target.path)
            if metadata.sha256 != target.sha256 or metadata.bytes != target.size:
                raise ConfigurationError("Calibration target changed during geometry review")
            del faces
            subject_distances = _vertex_distances(vertices, reconstruction.vertices)
            del vertices
            distance_parts.append(subject_distances)
            subject_residuals.append(
                (
                    subject,
                    float(np.quantile(subject_distances, 0.95, method="linear")),
                )
            )
            assess_surface(reconstruction)
            del reconstruction
            if progress_callback is not None:
                progress_callback(index, len(subjects), subject)
        distances = np.concatenate(distance_parts)
        residual_p95 = float(np.quantile(distances, 0.95, method="linear"))
        residual_median = float(np.quantile(distances, 0.5, method="linear"))
        first_half = float(np.quantile(distances[::2], 0.95, method="linear"))
        second_half = float(np.quantile(distances[1::2], 0.95, method="linear"))
        sensitivity_denominator = max(first_half, second_half, np.finfo(float).eps)
        resampling_sensitivity = abs(first_half - second_half) / sensitivity_denominator

    distortion = float(
        np.quantile(
            np.concatenate(distortion_parts),
            0.95,
            method="linear",
        )
    )
    final = objective_rows[-1]
    final_iteration = final.iteration
    stop = (
        recovery_history.stop
        if recovery_history is not None
        else detect_reference_stop_evidence(
            verified_terminal_log(report),
            final_iteration=final_iteration,
            maximum_iterations=report.max_iterations,
        )
    )
    converged = stop.signal in CONVERGENCE_SIGNALS
    if stop.signal == "pilot_review_request":
        from diffeoforge.pilot_live_review import verified_finish

        verified_finish(run)
    if atlas_surface:
        _run_duration(report)
        return AtlasSurfaceMetrics(
            crossings_by_subject=crossings,
            subject_residual_p95=tuple(subject_residuals),
            surface_by_subject=surface_by_subject,
            distortion_p95=distortion,
            invalid_face_count=invalid_faces,
        )
    notes = (
        *report.convergence_limitations,
        "Only supported explicit native tolerance messages are treated as "
        "optimizer convergence evidence; it is not proof of adequate registration.",
        "Surface distances use at most 5,000 deterministic vertices per direction "
        "and are not Deformetrica's configured attachment metric.",
    )
    if recovery_history is not None:
        notes += (
            "Objective terms and optimizer stop are retained original-run observations; "
            "runtime_seconds measures only final export. No new optimization was performed.",
        )
    if regional and plan.get('residual', {}).get('original_source_grid'):
        notes += ('Area QC uses the bound conforming original-source grid corresponding '
                  'to this residual, rather than the older unrefined vertex array.',)
    return ReferenceCalibrationRunMetrics(
        metric_version="0.2",
        completed=True,
        converged=converged,
        optimizer_stop_signal=stop.signal,
        stop_interpretation=stop.summary,
        final_iteration=final_iteration,
        maximum_iterations=report.max_iterations,
        residual_p95=residual_p95,
        residual_median=residual_median,
        resampling_sensitivity=float(resampling_sensitivity),
        deformation_energy=abs(float(final.regularity)),
        attachment_objective_magnitude=abs(float(final.attachment)),
        distortion_p95=distortion,
        invalid_face_count=invalid_faces,
        runtime_seconds=_run_duration(report),
        subject_reconstruction_count=len(reconstructions),
        atlas_path=str(run / "output" / str(atlas_record["path"])),
        atlas_reference=(str(atlas_record["path"]), atlas_metadata.sha256),
        notes=notes,
        subject_residual_p95=tuple(subject_residuals),
    )


@dataclass(frozen=True)
class CalibrationAtlas:
    """Resolve a saved atlas only inside the candidate's verified local run."""

    run_directory: Path
    metrics: Mapping[str, object]

    def read(self) -> TriangleMesh:
        run = self.run_directory
        snapshot = run_status(run)
        result = snapshot["result"]
        if (
            snapshot["status"] != "completed" or not isinstance(result, dict)
            or result.get("status") != "completed" or result.get("run_id") != snapshot["run_id"]
        ):
            raise ConfigurationError("Atlas comparison requires a completed local run")
        # Check the result-to-inventory binding without rehashing unrelated
        # reconstructions for each pair in a numerical comparison.
        inventory, check = _load_inventory(run, result)
        if check.status != "pass":
            raise ConfigurationError("Local atlas inventory differs from result.json")
        record = _atlas_record(inventory, _read_manifest(run)["effective_config"])
        relative = str(record["path"])
        path = _safe_output_path(run, relative)
        saved = self.metrics.get("atlas_path")
        if "atlas_sha256" in self.metrics:
            if saved != relative or self.metrics["atlas_sha256"] != record["sha256"]:
                raise ConfigurationError("Local atlas differs from the saved calibration metrics")
        else:
            # Legacy paths are identifiers only. Never resolve or open the
            # old location, even when it still exists after copying a study.
            windows = PureWindowsPath(str(saved))
            legacy = windows if windows.drive else PurePosixPath(str(saved))
            tail = (run.name, "output", *PurePosixPath(relative).parts)
            if run.parent.name == "runs":
                # Different candidates can share the same attempt and VTK names.
                tail = (run.parent.parent.name, "runs", *tail)
            if (
                not legacy.is_absolute() or ".." in legacy.parts
                or legacy.parts[-len(tail):] != tail
            ):
                raise ConfigurationError("Cannot match the saved atlas to the local run inventory")
        metadata, mesh = read_vtk_polydata_with_metadata(path)
        if metadata.sha256 != record["sha256"] or metadata.bytes != record["bytes"]:
            raise ConfigurationError("Local atlas bytes differ from the output inventory")
        return mesh


def atlas_rms_distance(
    first_path: Path | str | CalibrationAtlas, second_path: Path | str | CalibrationAtlas,
) -> float:
    """Return ordered-vertex RMS displacement for matching atlas topology."""

    def geometry(source: Path | str | CalibrationAtlas) -> TriangleMesh:
        return source.read() if isinstance(source, CalibrationAtlas) else read_vtk_polydata(source)

    first = geometry(first_path)
    second = geometry(second_path)
    if first.triangles != second.triangles or len(first.vertices) != len(second.vertices):
        raise ConfigurationError("Numerical atlas comparison requires identical ordered topology")
    difference = np.asarray(first.vertices) - np.asarray(second.vertices)
    return float(np.sqrt(np.mean(np.sum(difference**2, axis=1))))
