"""Parameter-independent surface evidence for DiffeoForge Validation Lab."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np

from diffeoforge.atlas_surface_qc import BoundSurface
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import TriangleMesh, read_vtk_polydata
from diffeoforge.reference_calibration_metrics import (
    _bound_subjects,
    _safe_staged_input_path,
    collect_reference_calibration_run_metrics,
)
from diffeoforge.reference_validation import (
    LEGACY_METRIC_VERSION,
    VALIDATION_METRIC_VERSION,
    ValidationRunEvidence,
)
from diffeoforge.result_report import collect_run_report

_RECONSTRUCTION_MARKER = "__Reconstruction__"
_SUBJECT_MARKER = "__subject_"
_MAX_SOURCE_VERTICES = 3_000
_MAX_TARGET_TRIANGLES = 5_000
_POINT_BLOCK_SIZE = 48
_Surface = Path | str | TriangleMesh | BoundSurface


def metric_fields(metric_version: str = VALIDATION_METRIC_VERSION) -> dict[str, Any]:
    """Freeze the measurement protocol separately from the finalist decision rules."""
    if metric_version == LEGACY_METRIC_VERSION:
        return {}
    if metric_version != VALIDATION_METRIC_VERSION:
        raise ConfigurationError("Unknown Validation Lab surface metric")
    from diffeoforge import atlas_surface_qc as qc

    return {
        "metric_version": metric_version,
        "surface_metric": {
            "specimen": qc.definition(),
            "units": "Absolute mesh coordinates for all comparisons and margins.",
            "cohort": (
                "Pool equal numbers of distances from each specimen separately per "
                "direction and repeat. Take the largest of the four linear P95 values."
            ),
        },
    }


def metric_fields_match(record: Mapping[str, Any], version: str) -> bool:
    fields = {k: record[k] for k in ("metric_version", "surface_metric") if k in record}
    return json.dumps(fields, sort_keys=True) == json.dumps(metric_fields(version), sort_keys=True)


def study_metric_version(manifest: Mapping[str, Any], version_key="study_version") -> str:
    """Only original unmarked manifests may select the vertex-subset implementation."""
    if "study_version" in manifest and "holdout_study_version" in manifest:
        raise ConfigurationError("Ambiguous Validation Lab study version")
    if manifest.get(version_key) == "0.1" and metric_fields_match(manifest, LEGACY_METRIC_VERSION):
        return LEGACY_METRIC_VERSION
    if manifest.get(version_key) == "0.2" and metric_fields_match(
        manifest, VALIDATION_METRIC_VERSION
    ):
        return VALIDATION_METRIC_VERSION
    raise ConfigurationError("Validation Lab study version and surface metric do not match")


def metric_description(version: str) -> str:
    if version == LEGACY_METRIC_VERSION:
        return "Symmetric deterministic vertex-to-triangle surface-distance p95"
    return (
        "Validation Lab 0.3 uses atlas-point-to-surface-v2 in mesh units. Each specimen "
        "contributes 8,192 area-stratified points per direction and repeat. Distances "
        "use every opposing triangle. The largest of four P95 values determines the "
        "score, with specimens pooled separately for each direction and repeat."
    )


def atlas_validation_residuals(
    pairs: Sequence[tuple[str, _Surface, _Surface]],
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> tuple[float, tuple[tuple[str, float], ...]]:
    """Use the atlas statistic per specimen and pool equal-area samples per channel."""
    from diffeoforge import atlas_surface_qc as qc

    if not pairs or len({name for name, _, _ in pairs}) != len(pairs):
        raise ConfigurationError("Expected distinct Validation Lab specimens")
    per_subject = []
    # Keep only distances across batches. Each specimen contributes exactly
    # the same number of observations, irrespective of mesh resolution.
    pooled = np.empty((2, len(qc.SEEDS), len(pairs), qc.SAMPLES), dtype=np.float64)
    samples = qc.surface_distance_samples((target, fit) for _, target, fit in pairs)
    for index, ((name, _, _), (_, forward, reverse)) in enumerate(
        zip(pairs, samples, strict=True)
    ):
        for channel, values in enumerate((forward, reverse)):
            if np.shape(values) != (len(qc.SEEDS), qc.SAMPLES):
                raise ConfigurationError("Incomplete Validation Lab surface measurements")
            pooled[channel, :, index, :] = values
        per_subject.append((name, qc.absolute_p95(forward, reverse)))
        if progress_callback is not None:
            progress_callback(name, index + 1, len(pairs))
    return qc.absolute_p95(*pooled.reshape(2, len(qc.SEEDS), -1)), tuple(per_subject)


# Frozen 0.2 computations for loading or continuing studies created before 0.3.


def _sample_rows(values: np.ndarray, maximum: int) -> np.ndarray:
    if len(values) <= maximum:
        return values
    indices = np.linspace(0, len(values) - 1, num=maximum, dtype=np.int64)
    return values[indices]


def _segment_squared_distance(
    points: np.ndarray,
    first: np.ndarray,
    second: np.ndarray,
) -> np.ndarray:
    edge = second - first
    scale = np.max(np.abs(edge), axis=1)
    if not np.all(np.isfinite(scale)):
        raise ConfigurationError("Point-to-surface metric found a non-finite edge")
    if np.any(scale == 0.0):
        raise ConfigurationError("Point-to-surface metric found a zero-length edge")
    normalized_edge = edge / scale[:, None]
    denominator = np.sum(normalized_edge * normalized_edge, axis=1)
    offset = points[:, None, :] - first[None, :, :]
    parameter = (
        np.sum((offset / scale[None, :, None]) * normalized_edge[None, :, :], axis=2)
        / denominator[None, :]
    )
    parameter = np.clip(parameter, 0.0, 1.0)
    residual = offset - parameter[:, :, None] * edge[None, :, :]
    return np.sum(residual * residual, axis=2)


def _point_triangle_squared_distance(
    points: np.ndarray,
    triangles: np.ndarray,
) -> np.ndarray:
    """Return each point's exact squared distance to the triangle collection."""

    first = triangles[:, 0]
    second = triangles[:, 1]
    third = triangles[:, 2]
    edge0 = second - first
    edge1 = third - first
    if not np.all(np.isfinite(points)) or not np.all(np.isfinite(triangles)):
        raise ConfigurationError("Point-to-surface metric requires finite coordinates")
    # A squared cross product has units of length**4. Comparing it with an
    # absolute machine epsilon incorrectly rejects valid small triangles after
    # shape-only normalization. Normalize locally without changing the mesh,
    # sampling, or coordinate units; genuinely collapsed faces still fail.
    scale = np.maximum(np.max(np.abs(edge0), axis=1), np.max(np.abs(edge1), axis=1))
    if not np.all(np.isfinite(scale)):
        raise ConfigurationError("Point-to-surface metric found a non-finite edge")
    if np.any(scale == 0.0):
        raise ConfigurationError("Point-to-surface metric found a zero-area triangle")
    normalized_edge0 = edge0 / scale[:, None]
    normalized_edge1 = edge1 / scale[:, None]
    normal = np.cross(normalized_edge0, normalized_edge1)
    normal_scale = np.max(np.abs(normal), axis=1)
    if np.any(normal_scale == 0.0):
        raise ConfigurationError("Point-to-surface metric found a zero-area triangle")
    scaled_normal = normal / normal_scale[:, None]
    scaled_normal_length = np.sqrt(np.sum(scaled_normal * scaled_normal, axis=1))
    unit_normal = scaled_normal / scaled_normal_length[:, None]
    normal_length = normal_scale * scaled_normal_length

    offset = points[:, None, :] - first[None, :, :]
    signed = np.sum(offset * unit_normal[None, :, :], axis=2)
    normalized_offset = offset / scale[None, :, None]
    # Oriented cross products avoid subtracting nearly equal Gram products
    # (dot00*dot11 - dot01**2) for thin, but non-degenerate, triangles.
    barycentric_second = (
        np.sum(
            np.cross(normalized_offset, normalized_edge1[None, :, :]) * unit_normal[None, :, :],
            axis=2,
        )
        / normal_length[None, :]
    )
    barycentric_third = (
        np.sum(
            np.cross(normalized_edge0[None, :, :], normalized_offset) * unit_normal[None, :, :],
            axis=2,
        )
        / normal_length[None, :]
    )
    inside = (
        (barycentric_second >= -1e-12)
        & (barycentric_third >= -1e-12)
        & (barycentric_second + barycentric_third <= 1.0 + 1e-12)
    )
    plane_squared = signed * signed
    plane_squared[~inside] = np.inf
    squared = np.minimum.reduce(
        (
            plane_squared,
            _segment_squared_distance(points, first, second),
            _segment_squared_distance(points, second, third),
            _segment_squared_distance(points, third, first),
        )
    )
    minimum = np.min(squared, axis=1)
    if not np.all(np.isfinite(minimum)):
        raise ConfigurationError("Point-to-surface distances exceeded finite numeric range")
    return minimum


def directed_vertex_to_surface_distances(
    source: TriangleMesh,
    target: TriangleMesh,
) -> np.ndarray:
    """Return deterministic sampled source-vertex to target-triangle distances."""

    source_points = _sample_rows(
        np.asarray(source.vertices, dtype=np.float64), _MAX_SOURCE_VERTICES
    )
    target_vertices = np.asarray(target.vertices, dtype=np.float64)
    target_indices = _sample_rows(
        np.asarray(target.triangles, dtype=np.int64), _MAX_TARGET_TRIANGLES
    )
    triangles = target_vertices[target_indices]
    distances = np.empty(len(source_points), dtype=np.float64)
    for start in range(0, len(source_points), _POINT_BLOCK_SIZE):
        block = source_points[start : start + _POINT_BLOCK_SIZE]
        squared = _point_triangle_squared_distance(block, triangles)
        distances[start : start + len(block)] = np.sqrt(np.maximum(squared, 0.0))
    return distances


def symmetric_vertex_to_surface_distances(
    first: TriangleMesh,
    second: TriangleMesh,
) -> np.ndarray:
    """Return bidirectional sampled vertex-to-triangle distances."""

    return np.concatenate(
        (
            directed_vertex_to_surface_distances(first, second),
            directed_vertex_to_surface_distances(second, first),
        )
    )


def _safe_output_path(run: Path, relative_value: object) -> Path:
    relative = PurePosixPath(str(relative_value))
    if (
        relative.is_absolute()
        or not relative.parts
        or "." in relative.parts
        or ".." in relative.parts
    ):
        raise ConfigurationError(f"Validation output inventory contains an unsafe path: {relative}")
    output = (run / "output").resolve()
    candidate = output.joinpath(*relative.parts).resolve()
    if not candidate.is_relative_to(output) or not candidate.is_file():
        raise ConfigurationError(f"Validation output is missing: {relative}")
    return candidate


def _subject_name(reconstruction_name: str) -> str:
    if _SUBJECT_MARKER not in reconstruction_name:
        raise ConfigurationError(f"Could not identify validation subject in {reconstruction_name}")
    value = reconstruction_name.split(_SUBJECT_MARKER, 1)[1]
    if not value.casefold().endswith(".vtk"):
        raise ConfigurationError(
            f"Validation reconstruction has an unexpected name: {reconstruction_name}"
        )
    return value[:-4]


class StagedSubjectError(ConfigurationError):
    """A staged subject inventory cannot establish the expected cohort."""


def verify_staged_subjects(
    run: Path,
    manifest: Mapping[str, Any],
    expected_subjects: Mapping[str, str] | None,
) -> dict[str, Path]:
    """Verify the actual staged inputs, independent of later changes to the source glob."""
    subjects: dict[str, Path] = {}
    for record in manifest["inputs"]:
        if record["role"] != "subject":
            continue
        try:
            path = _safe_staged_input_path(run, record)
        except (ConfigurationError, OSError) as exc:
            raise StagedSubjectError(str(exc)) from exc
        if path.name in subjects:
            raise StagedSubjectError(f"Validation run contains duplicate subject {path.name}")
        if (
            expected_subjects is not None
            and expected_subjects.get(path.name) != record["geometry"]["sha256"]
        ):
            raise StagedSubjectError(f"Staged input differs from frozen cohort: {path.name}")
        subjects[path.name] = path
    if not subjects or (
        expected_subjects is not None and subjects.keys() != expected_subjects.keys()
    ):
        raise StagedSubjectError("Staged subject names differ from the frozen cohort")
    return subjects


def _legacy_residuals(pairs, progress_callback):
    parts = []
    subject_values = []
    for subject, original, reconstruction in pairs:
        distances = symmetric_vertex_to_surface_distances(
            read_vtk_polydata(original), read_vtk_polydata(reconstruction),
        )
        parts.append(distances)
        subject_values.append((subject, float(np.quantile(distances, 0.95, method="linear"))))
        if progress_callback is not None:
            progress_callback(subject, len(subject_values), len(pairs))
    return float(np.quantile(np.concatenate(parts), 0.95, method="linear")), tuple(subject_values)


def collect_reference_validation_run_evidence(
    run_directory: Path | str,
    *,
    run_id: str,
    finalist_id: str,
    cohort_id: str,
    expected_subjects: Mapping[str, str] | None = None,
    progress_callback: Callable[[str, int, int], None] | None = None,
    metric_version: str = VALIDATION_METRIC_VERSION,
) -> ValidationRunEvidence:
    """Verify a run and collect common external finalist-comparison evidence."""

    run = Path(run_directory).expanduser().resolve()
    if progress_callback is not None:
        progress_callback("Verifying completed run and geometric evidence", 0, 0)
    report = collect_run_report(run)
    subjects = verify_staged_subjects(run, report.manifest, expected_subjects)
    reconstructions: dict[str, Path] = {}
    bound_fits: dict[str, BoundSurface] = {}
    for record in report.inventory:
        relative = str(record["path"])
        name = PurePosixPath(relative).name
        if _RECONSTRUCTION_MARKER not in name or not name.casefold().endswith(".vtk"):
            continue
        subject = _subject_name(name)
        if subject in reconstructions:
            raise ConfigurationError(
                f"Validation run contains duplicate reconstruction for {subject}"
            )
        reconstructions[subject] = _safe_output_path(run, relative)
        if metric_version == VALIDATION_METRIC_VERSION:
            digest, size = record.get("sha256"), record.get("bytes")
            if not isinstance(digest, str) or not digest or type(size) is not int or size < 1:
                raise ConfigurationError(f"Missing reconstruction identity for {subject}")
            bound_fits[subject] = BoundSurface(reconstructions[subject], digest, size)
    if set(reconstructions) != set(subjects):
        raise ConfigurationError("Validation reconstructions do not match the predeclared cohort")
    base = collect_reference_calibration_run_metrics(run)
    if metric_version == VALIDATION_METRIC_VERSION:
        targets = _bound_subjects(subjects, report.manifest["inputs"])
        pairs = [(name, targets[name], bound_fits[name]) for name in sorted(subjects)]
        pooled, subject_values = atlas_validation_residuals(pairs, progress_callback)
    elif metric_version == LEGACY_METRIC_VERSION:
        pairs = [(s, subjects[s], reconstructions[s]) for s in sorted(subjects)]
        pooled, subject_values = _legacy_residuals(pairs, progress_callback)
    else:
        raise ConfigurationError("Unknown Validation Lab surface metric")
    return ValidationRunEvidence(
        run_id=run_id,
        finalist_id=finalist_id,
        cohort_id=cohort_id,
        completed=base.completed,
        converged=base.converged,
        invalid_face_count=base.invalid_face_count,
        external_residual_p95=pooled,
        distortion_p95=base.distortion_p95,
        runtime_seconds=base.runtime_seconds,
        atlas_path=base.atlas_path,
        subject_residual_p95=subject_values,
        metric_version=metric_version,
    )


# A distinct, stable callable also separates old and new measurement cache entries.
collect_legacy_validation_run_evidence = partial(
    collect_reference_validation_run_evidence, metric_version=LEGACY_METRIC_VERSION,
)
