"""Verified linear PCA of Deformetrica deterministic-atlas momenta."""

from __future__ import annotations

import csv
import json
import math
import re
import shutil
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources import files
from itertools import chain
from pathlib import Path, PurePosixPath
from typing import Any

import jsonschema
import numpy as np

from diffeoforge.analysis.pca import PCAResult, PCAUnavailableError, momenta_pca
from diffeoforge.analysis.pca_artifacts import (
    legacy_pca_csv,
    pca_csv_label,
    pca_float,
    pca_loading_rows,
    pca_mean_rows,
    pca_score_rows,
    pca_summary_document,
    write_pca_artifacts,
)
from diffeoforge.analysis.reference_convergence_visualization import (
    ReferenceStopEvidence,
    detect_reference_stop_evidence,
    reference_convergence_svg,
    write_reference_convergence_svg,
)
from diffeoforge.analysis.shape_space import (
    LDDMM_KERNEL_CONVENTION,
    LDDMM_METRIC_PCA_METHOD,
    _check_lddmm_memory,
    _component_count,
    _legacy_lddmm_metric_momenta_pca,
    _momenta_pca_dimension_limit,
    lddmm_metric_momenta_pca,
)
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_stop import atlas_iteration_limit
from diffeoforge.reference_export_history import read_export_history, verified_export_history
from diffeoforge.result_report import (
    ConvergenceRow,
    RunReport,
    collect_run_report,
    verified_terminal_log,
)
from diffeoforge.runs import _compare_convergence, _load_convergence, publish_directory_exclusive
from diffeoforge.strict_json import load_strict_json_object

REFERENCE_PCA_BUNDLE_VERSION = "0.3"
QC_REFERENCE_PCA_BUNDLE_VERSION = "0.4"
REFERENCE_PCA_MANIFEST = "reference-pca-manifest.json"
REFERENCE_PCA_SIDECAR = "reference-pca-manifest.sha256"
DEFAULT_REFERENCE_PCA_DIRECTORY = Path("analysis") / "reference-result-analysis-v0.3"
LEGACY_V02_REFERENCE_PCA_DIRECTORY = Path("analysis") / "reference-result-analysis-v0.2"
LEGACY_REFERENCE_PCA_DIRECTORY = Path("analysis") / "reference-momenta-pca"
MOMENTA_SUFFIX = "__EstimatedParameters__Momenta.txt"
CONTROL_POINTS_SUFFIX = "__EstimatedParameters__ControlPoints.txt"
MAX_MOMENTA_VALUES = 100_000_000
SUBJECT_IDENTITY_SOURCE = "run manifest subject inputs in stored Deformetrica XML order"
FEATURE_ORDER = "subject outer; control point middle; Cartesian x, y, z inner"
LDDMM_REFERENCE_PCA_METHOD_ID = "lddmm_deformation_kernel_pca"
CARTESIAN_REFERENCE_PCA_METHOD_ID = "cartesian_momenta_pca"
DEFAULT_REFERENCE_PCA_METHOD_ID = LDDMM_REFERENCE_PCA_METHOD_ID
REFERENCE_PCA_METHOD_IDS = (
    LDDMM_REFERENCE_PCA_METHOD_ID,
    CARTESIAN_REFERENCE_PCA_METHOD_ID,
)
CARTESIAN_PCA_METHOD = "centered linear PCA by deterministic float64 SVD"
_RECOMPUTED_CSV_RTOL = 1e-10
_RECOMPUTED_CSV_ATOL = 1e-12
_LDDMM_SOLVER = "sample_gram_v1"
SCIENTIFIC_BOUNDARY = (
    "PCA is computed from Deformetrica subject initial momenta in the exact stored "
    "control-point/Cartesian order. The default uses the fitted deformation-kernel tangent "
    "metric; Cartesian PCA remains available for legacy comparison. This is an exploratory "
    "coordinate summary, not proof of group separation, biological effect, adequate "
    "registration, convergence, or causal interpretation. Component signs are conventional."
)


class ReferencePCAError(RuntimeError):
    """Raised when reference momenta or their derived PCA evidence are invalid."""


class ReferencePCAUnavailableError(ReferencePCAError):
    """A fresh PCA fit was blocked by the memory estimate or zero variance."""


@dataclass(frozen=True)
class ReferenceMomentaInput:
    run_directory: Path
    run_report: RunReport
    momenta_path: Path
    control_points_path: Path
    momenta_record: Mapping[str, Any]
    control_points_record: Mapping[str, Any]
    subject_labels: tuple[str, ...]
    momenta: np.ndarray
    control_points: np.ndarray
    source_hashes: Mapping[str, str]

    def __post_init__(self) -> None:
        for name in ("momenta", "control_points"):
            values = np.array(getattr(self, name), dtype=np.float64, copy=True)
            values.setflags(write=False)
            object.__setattr__(self, name, values)

    @property
    def subject_count(self) -> int:
        return self.momenta.shape[0]

    @property
    def control_point_count(self) -> int:
        return self.momenta.shape[1]


def _schema(version: str) -> dict[str, Any]:
    if version not in {"0.1", "0.2", "0.3", QC_REFERENCE_PCA_BUNDLE_VERSION}:
        raise ReferencePCAError(f"Unsupported reference PCA bundle version: {version}")
    if version == QC_REFERENCE_PCA_BUNDLE_VERSION:
        schema = _schema("0.3")
        schema["title"] = "DiffeoForge visually reviewed reference result-analysis bundle"
        schema["properties"]["bundle_version"] = {"const": version}
        schema["required"].append("qc_cohort")
        schema["properties"]["qc_cohort"] = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "review_sha256", "decisions", "included_subjects", "excluded_subjects",
            ],
            "properties": {
                "review_sha256": {"$ref": "#/$defs/sha256"},
                "decisions": {
                    "type": "object",
                    "additionalProperties": {"enum": ["pass", "uncertain", "fail"]},
                },
                "included_subjects": {
                    "type": "array",
                    "minItems": 2,
                    "uniqueItems": True,
                    "items": {"type": "string", "minLength": 1},
                },
                "excluded_subjects": {
                    "type": "array",
                    "uniqueItems": True,
                    "items": {"type": "string", "minLength": 1},
                },
            },
        }
        return schema
    if version == "0.3":
        schema = _schema("0.2")
        schema["title"] = "DiffeoForge deformation-aware result-analysis bundle"
        schema["properties"]["bundle_version"] = {"const": "0.3"}
        pca_schema = schema["properties"]["pca"]
        pca_schema["required"].extend(["method_id", "method_parameters"])
        pca_schema["properties"]["method_id"] = {"enum": list(REFERENCE_PCA_METHOD_IDS)}
        pca_schema["properties"]["method"] = {
            "enum": [LDDMM_METRIC_PCA_METHOD, CARTESIAN_PCA_METHOD]
        }
        pca_schema["properties"]["feature_space"] = {
            "enum": [
                "subject_initial_momenta_lddmm_deformation_metric",
                "subject_initial_momenta_cartesian",
            ]
        }
        pca_schema["properties"]["method_parameters"] = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "deformation_kernel_width": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                },
                "kernel_convention": {"const": LDDMM_KERNEL_CONVENTION},
                "solver": {"const": _LDDMM_SOLVER},
                "control_points_sha256": {"$ref": "#/$defs/sha256"},
            },
        }
        schema["properties"]["optimization"]["properties"]["recovery"] = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "declaration",
                "state_verification",
                "source_result",
                "source_run_id",
                "checkpoint_iteration",
                "optimizer_iterations_added",
            ],
            "properties": {
                "declaration": {"$ref": "#/$defs/sourceArtifact"},
                "state_verification": {"$ref": "#/$defs/sourceArtifact"},
                "source_result": {"$ref": "#/$defs/sourceArtifact"},
                "source_run_id": {"type": "string", "minLength": 1},
                "checkpoint_iteration": {"type": "integer", "minimum": 0},
                "optimizer_iterations_added": {"const": 0},
            },
        }
        optimization_schema = schema["properties"]["optimization"]
        optimization_schema["properties"]["configured_maximum_iterations"] = {
            "type": ["integer", "null"],
            "minimum": 1,
        }
        optimization_schema["properties"]["duration_seconds"] = {
            "type": ["number", "null"],
            "minimum": 0,
        }
        optimization_schema["allOf"] = [
            {
                "if": {"properties": {"duration_seconds": {"type": "null"}}},
                "then": {"required": ["recovery"]},
            }
        ]
        return schema
    resource = files("diffeoforge.schema").joinpath(f"reference-pca-bundle-v{version}.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def _validate_manifest(value: Mapping[str, Any]) -> None:
    try:
        json.dumps(dict(value), allow_nan=False)
        version = value.get("bundle_version")
        if not isinstance(version, str):
            raise ReferencePCAError("Reference PCA manifest has no bundle version")
        jsonschema.Draft202012Validator(_schema(version)).validate(dict(value))
    except ReferencePCAError:
        raise
    except (TypeError, ValueError, jsonschema.ValidationError) as error:
        if isinstance(error, jsonschema.ValidationError):
            location = ".".join(str(part) for part in error.absolute_path) or "document"
            detail = f" at {location}: {error.message}"
        else:
            detail = f": {error}"
        raise ReferencePCAError(f"Reference PCA manifest is invalid{detail}") from error
    try:
        parsed = datetime.fromisoformat(str(value["created_at"]).replace("Z", "+00:00"))
    except ValueError as error:
        raise ReferencePCAError("Reference PCA created_at is not ISO-8601") from error
    if parsed.tzinfo is None:
        raise ReferencePCAError("Reference PCA created_at must contain a timezone offset")


def _positive_header_integer(value: str, label: str) -> int:
    if not value.isdecimal():
        raise ReferencePCAError(f"Deformetrica momenta {label} must be a positive integer")
    normalized = int(value)
    if normalized < 1:
        raise ReferencePCAError(f"Deformetrica momenta {label} must be positive")
    return normalized


def read_deformetrica_momenta(path: Path | str, *, allow_singleton: bool = False) -> np.ndarray:
    """Strictly read the Deformetrica header plus row-major subject momenta blocks."""

    source = Path(path).expanduser().resolve()
    try:
        handle = source.open("r", encoding="utf-8", errors="strict", newline=None)
    except OSError as error:
        raise ReferencePCAError(
            f"Could not open Deformetrica momenta: {source}: {error}"
        ) from error
    with handle:
        header = handle.readline()
        fields = header.split()
        if len(fields) != 3:
            raise ReferencePCAError(
                "Deformetrica momenta header must contain subjects, control points, dimension"
            )
        subjects = _positive_header_integer(fields[0], "subject count")
        control_points = _positive_header_integer(fields[1], "control-point count")
        dimension = _positive_header_integer(fields[2], "dimension")
        if subjects < 2 and not allow_singleton:
            raise ReferencePCAError("Momenta PCA requires at least two subjects")
        if dimension != 3:
            raise ReferencePCAError(
                f"Only three-dimensional Deformetrica momenta are supported, observed {dimension}"
            )
        expected_rows = subjects * control_points
        if expected_rows * dimension > MAX_MOMENTA_VALUES:
            raise ReferencePCAError(
                "Deformetrica momenta dimensions exceed the guarded in-memory import limit"
            )
        values = np.empty((expected_rows, dimension), dtype=np.float64)
        observed_rows = 0
        for line_number, line in enumerate(handle, start=2):
            if not line.strip():
                continue
            if observed_rows >= expected_rows:
                raise ReferencePCAError(
                    f"Deformetrica momenta contains extra numeric row at line {line_number}"
                )
            components = line.split()
            if len(components) != dimension:
                raise ReferencePCAError(
                    f"Deformetrica momenta line {line_number} must contain {dimension} values"
                )
            try:
                row = tuple(float(component) for component in components)
            except ValueError as error:
                raise ReferencePCAError(
                    f"Deformetrica momenta line {line_number} contains a non-number"
                ) from error
            if not all(math.isfinite(component) for component in row):
                raise ReferencePCAError(
                    f"Deformetrica momenta line {line_number} contains a non-finite value"
                )
            values[observed_rows] = row
            observed_rows += 1
    if observed_rows != expected_rows:
        raise ReferencePCAError(
            f"Deformetrica momenta declares {expected_rows} rows but contains {observed_rows}"
        )
    return values.reshape(subjects, control_points, dimension)


def read_deformetrica_control_points(
    path: Path | str,
    *,
    expected_count: int,
) -> np.ndarray:
    source = Path(path).expanduser().resolve()
    if isinstance(expected_count, bool) or not isinstance(expected_count, int):
        raise TypeError("expected_count must be an integer")
    if expected_count < 1:
        raise ValueError("expected_count must be positive")
    rows: list[tuple[float, float, float]] = []
    try:
        handle = source.open("r", encoding="utf-8", errors="strict", newline=None)
    except OSError as error:
        raise ReferencePCAError(f"Could not open Deformetrica control points: {source}") from error
    with handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            fields = line.split()
            if len(fields) != 3:
                raise ReferencePCAError(
                    f"Deformetrica control-point line {line_number} must contain three values"
                )
            try:
                row = tuple(float(field) for field in fields)
            except ValueError as error:
                raise ReferencePCAError(
                    f"Deformetrica control-point line {line_number} contains a non-number"
                ) from error
            if not all(math.isfinite(value) for value in row):
                raise ReferencePCAError(
                    f"Deformetrica control-point line {line_number} is non-finite"
                )
            rows.append((row[0], row[1], row[2]))
    if len(rows) != expected_count:
        raise ReferencePCAError(
            f"Momenta declares {expected_count} control points but the parameter file "
            f"contains {len(rows)}"
        )
    return np.asarray(rows, dtype=np.float64)


def _one_output_record(report: RunReport, suffix: str, label: str) -> Mapping[str, Any]:
    matches = tuple(
        record
        for record in report.inventory
        if PurePosixPath(str(record["path"])).name.endswith(suffix)
    )
    if len(matches) != 1:
        raise ReferencePCAError(
            f"Completed Deformetrica output must contain exactly one {label}; found {len(matches)}"
        )
    return matches[0]


def _output_path(run_directory: Path, record: Mapping[str, Any], label: str) -> Path:
    relative = PurePosixPath(str(record["path"]))
    if relative.is_absolute() or ".." in relative.parts:
        raise ReferencePCAError(f"{label} inventory path escapes the output directory")
    candidate = run_directory / "output" / Path(*relative.parts)
    if candidate.is_symlink() or not candidate.is_file():
        raise ReferencePCAError(f"{label} is missing or symbolic: {candidate}")
    return candidate.resolve()


def _subject_labels(report: RunReport) -> tuple[str, ...]:
    inputs = report.manifest.get("inputs")
    if not isinstance(inputs, list):
        raise ReferencePCAError("Run manifest does not contain ordered input records")
    labels = tuple(
        PurePosixPath(str(record["staged_path"])).name
        for record in inputs
        if isinstance(record, dict) and record.get("role") == "subject"
    )
    expected = int(report.manifest["input_count"]["subjects"])
    if len(labels) != expected or len(set(labels)) != len(labels):
        raise ReferencePCAError(
            "Run manifest subject labels are missing, duplicated, or differ from input_count"
        )
    return labels


def load_reference_momenta(
    run_directory: Path | str, *, allow_singleton: bool = False
) -> ReferenceMomentaInput:
    """Reverify a completed reference run and load its exact momenta feature tensor."""

    run_path = Path(run_directory).expanduser().resolve()
    try:
        hashes = _source_hashes(run_path)
        report = collect_run_report(run_path)
        if _source_hashes(run_path) != hashes:
            raise ReferencePCAError("Source run metadata changed during verification")
    except (ConfigurationError, OSError, TypeError, ValueError) as error:
        raise ReferencePCAError(f"Could not verify source Deformetrica run: {error}") from error
    if report.result.get("status") != "completed":
        raise ReferencePCAError("Reference PCA requires a completed Deformetrica run")
    failed = tuple(check.label for check in report.checks if check.status != "pass")
    if failed:
        raise ReferencePCAError("Source run evidence failed: " + ", ".join(failed))
    backend = report.manifest.get("backend")
    if not isinstance(backend, dict) or backend.get("id") != "deformetrica_reference":
        raise ReferencePCAError("Reference PCA requires a Deformetrica reference manifest")
    from diffeoforge.reference_production import verify_source

    verify_source(run_path, report.manifest["effective_config"], exact=True)
    momenta_record = _one_output_record(report, MOMENTA_SUFFIX, "momenta parameter file")
    control_record = _one_output_record(
        report,
        CONTROL_POINTS_SUFFIX,
        "control-point parameter file",
    )
    momenta_path = _output_path(run_path, momenta_record, "Momenta parameter file")
    control_path = _output_path(run_path, control_record, "Control-point parameter file")
    momenta = read_deformetrica_momenta(momenta_path, allow_singleton=allow_singleton)
    labels = _subject_labels(report)
    if momenta.shape[0] != len(labels):
        raise ReferencePCAError(
            f"Momenta contains {momenta.shape[0]} subjects but the immutable run manifest "
            f"contains {len(labels)}"
        )
    control_points = read_deformetrica_control_points(
        control_path,
        expected_count=momenta.shape[1],
    )
    config = report.manifest["effective_config"]
    if ("production_profile" in config["runtime"]
            and config["optimization"]["freeze_control_points"]
            and config["model"]["deformation"].get("initial_control_points")):
        rows = [r for r in report.manifest["protected_artifacts"]
                if r["path"].startswith("input/control-points/")]
        if len(rows) != 1:
            raise ReferencePCAError("Missing or ambiguous original control-point basis")
        original = run_path / rows[0]["path"]
        if sha256_file(original) != rows[0]["sha256"] or not np.array_equal(
            read_deformetrica_control_points(original, expected_count=len(control_points)),
            control_points,
        ):
            raise ReferencePCAError("Frozen control points changed during scientific export")
    return ReferenceMomentaInput(
        run_directory=run_path,
        run_report=report,
        momenta_path=momenta_path,
        control_points_path=control_path,
        momenta_record=momenta_record,
        control_points_record=control_record,
        subject_labels=labels,
        momenta=momenta,
        control_points=control_points,
        source_hashes=hashes,
    )


def _source_hashes(run: Path) -> dict[str, str]:
    return {
        name: sha256_file(run / name)
        for name in (
            "manifest.json",
            "result.json",
            "output-inventory.json",
        )
    }


def _write_json_exclusive(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
        handle.write("\n")


def _write_csv_exclusive(path: Path, rows: Iterable[Sequence[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)


def _artifact(root: Path, path: Path) -> dict[str, object]:
    return {
        "path": path.relative_to(root).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _source_artifact(
    record: Mapping[str, Any],
    copied_path: str,
) -> dict[str, object]:
    return {
        "source_path": f"output/{record['path']}",
        "copied_path": copied_path,
        "bytes": int(record["bytes"]),
        "sha256": str(record["sha256"]),
    }


def _momenta_rows(labels: Sequence[str], momenta: np.ndarray) -> Iterable[list[str]]:
    yield ["subject_label", "control_point", "x", "y", "z"]
    for label, subject in zip(labels, momenta, strict=True):
        cell = pca_csv_label(label)
        for index, point in enumerate(subject):
            yield [cell, str(index), *(pca_float(value) for value in point)]


def _verify_momenta_csv(root: Path, labels: Sequence[str], momenta: np.ndarray) -> None:
    # Compare the full atlas before the visual-QC subset is applied. Stream
    # rows so checking a large control grid does not materialize a second table.
    path = _safe_bundle_path(root, "parameters/momenta.csv", "Momenta CSV")
    try:
        with path.open(encoding="utf-8", newline="") as stream:
            observed = csv.reader(stream, strict=True)
            for row, expected in zip(observed, _momenta_rows(labels, momenta), strict=True):
                if row != expected:
                    raise ReferencePCAError(f"Momenta CSV differs at line {observed.line_num}")
    except (OSError, ValueError, csv.Error) as error:
        raise ReferencePCAError(f"Momenta CSV is invalid: {error}") from error


def _parameter_tables(root: Path, inputs: ReferenceMomentaInput) -> None:
    control_rows = (
        [str(index), *(pca_float(value) for value in point)]
        for index, point in enumerate(inputs.control_points)
    )
    _write_csv_exclusive(
        root / "parameters" / "control-points.csv",
        chain([["control_point", "x", "y", "z"]], control_rows),
    )
    _write_csv_exclusive(
        root / "parameters" / "momenta.csv",
        _momenta_rows(inputs.subject_labels, inputs.momenta),
    )


def _source_run_document(inputs: ReferenceMomentaInput) -> dict[str, object]:
    report = inputs.run_report
    backend = report.manifest["backend"]
    return {
        "run_id": str(report.manifest["run_id"]),
        "backend_id": str(backend["id"]),
        "backend_contract_version": str(backend["contract_version"]),
        "manifest_sha256": inputs.source_hashes["manifest.json"],
        "result_sha256": inputs.source_hashes["result.json"],
        "output_inventory_sha256": inputs.source_hashes["output-inventory.json"],
    }


@dataclass(frozen=True)
class _ReferenceOptimizationInput:
    convergence_path: Path
    log_path: Path
    maximum_iterations: int | None
    convergence_tolerance: float
    duration_seconds: float | None
    stop_evidence: ReferenceStopEvidence
    convergence: tuple[ConvergenceRow, ...]
    recovery_paths: Mapping[str, Path] | None = None


def _reference_optimization_input(
    inputs: ReferenceMomentaInput,
) -> _ReferenceOptimizationInput:
    report = inputs.run_report
    config = report.manifest["effective_config"]
    if not report.convergence:
        try:
            history, paths = verified_export_history(inputs.run_directory, report)
        except (ConfigurationError, OSError, KeyError, TypeError, ValueError) as error:
            raise ReferencePCAError(
                "Reference result analysis requires a logged objective history or a "
                f"verified export-only recovery with retained original history: {error}"
            ) from error
        return _ReferenceOptimizationInput(
            paths["convergence"],
            paths["terminal_log"],
            atlas_iteration_limit(config),
            float(config["optimization"]["convergence_tolerance"]),
            history.duration_seconds,
            history.stop,
            history.rows,
            paths,
        )
    convergence_path = inputs.run_directory / "logs" / "convergence.csv"
    log_path = inputs.run_directory / "logs" / "deformetrica.log"
    for path, label in (
        (convergence_path, "Deformetrica convergence CSV"),
        (log_path, "Deformetrica terminal log"),
    ):
        if path.is_symlink() or not path.is_file():
            raise ReferencePCAError(f"{label} is missing or symbolic: {path}")
    try:
        log_text = verified_terminal_log(report)
        maximum = atlas_iteration_limit(config)
        tolerance = float(config["optimization"]["convergence_tolerance"])
        duration = float(report.result["duration_seconds"])
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise ReferencePCAError(f"Invalid reference optimization evidence: {error}") from error
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ReferencePCAError("Configured convergence tolerance must be positive and finite")
    if not math.isfinite(duration) or duration < 0:
        raise ReferencePCAError("Recorded execution duration must be finite and nonnegative")
    stop = detect_reference_stop_evidence(
        log_text,
        final_iteration=report.final_iteration,
        maximum_iterations=maximum,
    )
    return _ReferenceOptimizationInput(
        convergence_path=convergence_path,
        log_path=log_path,
        maximum_iterations=maximum,
        convergence_tolerance=tolerance,
        duration_seconds=duration,
        stop_evidence=stop,
        convergence=report.convergence,
    )


def _source_file_artifact(
    source_path: Path,
    *,
    source_relative: str,
    copied_path: Path,
    root: Path,
) -> dict[str, object]:
    return {
        "source_path": source_relative,
        "copied_path": copied_path.relative_to(root).as_posix(),
        "bytes": source_path.stat().st_size,
        "sha256": sha256_file(source_path),
    }


def _deformation_kernel_width(inputs: ReferenceMomentaInput) -> float:
    try:
        value = float(
            inputs.run_report.manifest["effective_config"]["model"]["deformation"]["kernel_width"]
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ReferencePCAError(
            "The completed run does not declare its deformation kernel width"
        ) from error
    if not math.isfinite(value) or value <= 0:
        raise ReferencePCAError("The completed run declares an invalid deformation kernel width")
    return value


def _reviewed_cohort(
    subject_labels: tuple[str, ...],
    decisions: Mapping[str, str],
    review_sha256: str,
) -> tuple[dict[str, Any], list[int]]:
    if not isinstance(review_sha256, str) or re.fullmatch("[0-9a-f]{64}", review_sha256) is None:
        raise ReferencePCAError("The PCA cohort needs a finalized visual review SHA-256")
    if not isinstance(decisions, Mapping) or set(decisions) - set(subject_labels):
        raise ReferencePCAError("The PCA cohort has decisions for unknown atlas subjects")
    decisions = dict(decisions)
    if any(
        not isinstance(value, str) or value not in ("pass", "uncertain", "fail")
        for value in decisions.values()
    ):
        raise ReferencePCAError("The PCA cohort contains unsupported visual review decisions")
    rows = [i for i, label in enumerate(subject_labels) if decisions.get(label) != "fail"]
    if len(rows) < 2:
        raise ReferencePCAError(
            "PCA needs at least two specimens after excluding Implausible reconstructions"
        )
    return {
        "review_sha256": review_sha256,
        "decisions": decisions,
        "included_subjects": [subject_labels[i] for i in rows],
        "excluded_subjects": [label for label in subject_labels if decisions.get(label) == "fail"],
    }, rows


def _reference_pca(
    inputs: ReferenceMomentaInput,
    *,
    method_id: str,
    pca_components: int | None,
    cohort_rows: list[int] | None = None,
) -> tuple[PCAResult, dict[str, object]]:
    labels = inputs.subject_labels
    momenta = inputs.momenta
    if method_id == LDDMM_REFERENCE_PCA_METHOD_ID:
        samples = len(labels) if cohort_rows is None else len(cohort_rows)
        points = inputs.control_point_count
        retained = _component_count(pca_components, _momenta_pca_dimension_limit(samples, points))
        _check_lddmm_memory(samples, points, retained, bundle=True)
    if cohort_rows is not None:
        labels = tuple(labels[i] for i in cohort_rows)
        momenta = momenta[cohort_rows]
    if method_id == LDDMM_REFERENCE_PCA_METHOD_ID:
        width = _deformation_kernel_width(inputs)
        pca = lddmm_metric_momenta_pca(
            momenta,
            inputs.control_points,
            deformation_kernel_width=width,
            n_components=pca_components,
            subject_labels=labels,
        )
        parameters: dict[str, object] = {
            "solver": _LDDMM_SOLVER,
            "deformation_kernel_width": width,
            "kernel_convention": LDDMM_KERNEL_CONVENTION,
            "control_points_sha256": str(inputs.control_points_record["sha256"]),
        }
        return pca, parameters
    if method_id == CARTESIAN_REFERENCE_PCA_METHOD_ID:
        pca = momenta_pca(
            np.array(momenta, dtype=np.float64, copy=True),
            n_components=pca_components,
            subject_labels=labels,
        )
        return pca, {}
    raise ReferencePCAError(
        "Unsupported reference PCA method. Choose one of: " + ", ".join(REFERENCE_PCA_METHOD_IDS)
    )


def write_reference_pca_bundle(
    run_directory: Path | str,
    destination: Path | str | None = None,
    *,
    pca_components: int | None = None,
    method_id: str = DEFAULT_REFERENCE_PCA_METHOD_ID,
    created_at: str | None = None,
    qc_cohort: Mapping[str, Any] | None = None,
) -> Path:
    """Atomically publish a self-contained, source-bound Deformetrica PCA bundle."""

    inputs = load_reference_momenta(run_directory)
    return _write_reference_pca_bundle_from_inputs(
        inputs,
        destination,
        pca_components=pca_components,
        method_id=method_id,
        created_at=created_at,
        qc_cohort=qc_cohort,
    )


def _write_reference_pca_bundle_from_inputs(
    inputs: ReferenceMomentaInput,
    destination: Path | str | None = None,
    *,
    pca_components: int | None = None,
    method_id: str = DEFAULT_REFERENCE_PCA_METHOD_ID,
    created_at: str | None = None,
    qc_cohort: Mapping[str, Any] | None = None,
) -> Path:
    """Reuse a fully verified, operation-local snapshot; never a persistent UI cache."""
    cohort = None
    cohort_rows = None
    if qc_cohort is not None:
        if destination is None or Path(destination).expanduser().resolve() == (
            inputs.run_directory / DEFAULT_REFERENCE_PCA_DIRECTORY
        ).resolve():
            raise ReferencePCAError("Choose a separate destination for the reviewed PCA cohort")
        if not isinstance(qc_cohort, Mapping) or set(qc_cohort) != {"decisions", "review_sha256"}:
            raise ReferencePCAError("Expected the visual decisions and finalized review SHA-256")
        cohort, cohort_rows = _reviewed_cohort(
            inputs.subject_labels, qc_cohort["decisions"], qc_cohort["review_sha256"],
        )
    optimization = _reference_optimization_input(inputs)
    try:
        pca, method_parameters = _reference_pca(
            inputs,
            method_id=method_id,
            pca_components=pca_components,
            cohort_rows=cohort_rows,
        )
    except PCAUnavailableError as error:
        raise ReferencePCAUnavailableError(f"Could not compute momenta PCA: {error}") from error
    except (TypeError, ValueError, np.linalg.LinAlgError) as error:
        raise ReferencePCAError(f"Could not compute momenta PCA: {error}") from error
    target = (
        inputs.run_directory / DEFAULT_REFERENCE_PCA_DIRECTORY
        if destination is None
        else Path(destination).expanduser().resolve()
    )
    if target.exists():
        raise FileExistsError(f"Reference PCA bundle destination already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{target.name}.tmp-{uuid.uuid4().hex}"
    temporary.mkdir()
    try:
        raw_momenta = temporary / "source" / "deformetrica-momenta.txt"
        raw_controls = temporary / "source" / "deformetrica-control-points.txt"
        raw_convergence = temporary / "source" / "deformetrica-convergence.csv"
        raw_log = temporary / "source" / "deformetrica.log"
        raw_momenta.parent.mkdir(parents=True)
        shutil.copyfile(inputs.momenta_path, raw_momenta)
        shutil.copyfile(inputs.control_points_path, raw_controls)
        shutil.copyfile(optimization.convergence_path, raw_convergence)
        shutil.copyfile(optimization.log_path, raw_log)
        recovery_document: dict[str, object] = {}
        if optimization.recovery_paths is not None:
            paths = optimization.recovery_paths
            history = read_export_history(
                paths["declaration"],
                paths["state_verification"],
                paths["source_result"],
                paths["convergence"],
                paths["terminal_log"],
                maximum_iterations=optimization.maximum_iterations,
            )
            recovery_document = {
                "source_run_id": history.declaration["source_run_id"],
                "checkpoint_iteration": history.declaration["checkpoint_iteration"],
                "optimizer_iterations_added": 0,
            }
            for key, name, relative in (
                ("declaration", "recovery-declaration.json", "resume/final-export-recovery.json"),
                (
                    "state_verification",
                    "export-state-verification.json",
                    "output/final-export-state-verification.json",
                ),
                ("source_result", "original-run-result.json", "original-source/result.json"),
            ):
                copied = raw_momenta.parent / name
                shutil.copyfile(paths[key], copied)
                recovery_document[key] = _source_file_artifact(
                    paths[key],
                    source_relative=relative,
                    copied_path=copied,
                    root=temporary,
                )
        if sha256_file(raw_momenta) != str(inputs.momenta_record["sha256"]):
            raise ReferencePCAError("Copied momenta changed while the PCA bundle was created")
        if sha256_file(raw_controls) != str(inputs.control_points_record["sha256"]):
            raise ReferencePCAError(
                "Copied control points changed while the PCA bundle was created"
            )
        csv_digest = sha256_file(raw_convergence)
        log_digest = sha256_file(raw_log)
        if csv_digest != sha256_file(optimization.convergence_path):
            raise ReferencePCAError(
                "Copied convergence history changed while the result bundle was created"
            )
        if log_digest != sha256_file(optimization.log_path):
            raise ReferencePCAError(
                "Copied terminal log changed while the result bundle was created"
            )
        if optimization.recovery_paths is None:
            hashes = inputs.run_report.convergence_file_hashes
            if (log_digest != hashes["logs/deformetrica.log"]
                    or csv_digest != hashes["logs/convergence.csv"]):
                raise ReferencePCAError("Convergence files changed after source verification")
        _parameter_tables(temporary, inputs)
        pca_paths = write_pca_artifacts(temporary, pca)
        convergence_plot = write_reference_convergence_svg(
            temporary / "analysis" / "deformetrica-convergence.svg",
            optimization.convergence,
            maximum_iterations=optimization.maximum_iterations,
            duration_seconds=optimization.duration_seconds,
            stop_evidence=optimization.stop_evidence,
        )
        generated = sorted(path for path in temporary.rglob("*") if path.is_file())
        artifacts = [_artifact(temporary, path) for path in generated]
        timestamp = created_at or datetime.now(UTC).isoformat(timespec="seconds")
        manifest = {
            "bundle_version": (
                REFERENCE_PCA_BUNDLE_VERSION if cohort is None else QC_REFERENCE_PCA_BUNDLE_VERSION
            ),
            "created_at": timestamp,
            "source_run": _source_run_document(inputs),
            "inputs": {
                "momenta": _source_artifact(
                    inputs.momenta_record,
                    raw_momenta.relative_to(temporary).as_posix(),
                ),
                "control_points": _source_artifact(
                    inputs.control_points_record,
                    raw_controls.relative_to(temporary).as_posix(),
                ),
                "subjects": inputs.subject_count,
                "control_point_count": inputs.control_point_count,
                "dimension": 3,
                "subject_labels": list(inputs.subject_labels),
                "subject_identity_source": SUBJECT_IDENTITY_SOURCE,
                "feature_order": FEATURE_ORDER,
            },
            "pca": {
                "method_id": method_id,
                "method": pca.method,
                "method_parameters": method_parameters,
                "feature_space": pca.feature_space,
                "components": pca.number_of_components,
                "numerical_rank": pca.numerical_rank,
                "total_variance": pca.total_variance,
                **pca_paths,
            },
            "optimization": {
                "convergence": _source_file_artifact(
                    optimization.convergence_path,
                    source_relative=(
                        "original-source/logs/convergence.csv"
                        if recovery_document
                        else "logs/convergence.csv"
                    ),
                    copied_path=raw_convergence,
                    root=temporary,
                ),
                "terminal_log": _source_file_artifact(
                    optimization.log_path,
                    source_relative=(
                        "original-source/" + str(history.declaration["native_stop_log"])
                        if recovery_document
                        else "logs/deformetrica.log"
                    ),
                    copied_path=raw_log,
                    root=temporary,
                ),
                "observations": len(optimization.convergence),
                "first_iteration": optimization.convergence[0].iteration,
                "last_observed_iteration": optimization.convergence[-1].iteration,
                "configured_maximum_iterations": optimization.maximum_iterations,
                "configured_convergence_tolerance": optimization.convergence_tolerance,
                "duration_seconds": optimization.duration_seconds,
                "reported_stop_signal": optimization.stop_evidence.signal,
                "stop_interpretation": optimization.stop_evidence.summary,
                "final_state_visibility": optimization.stop_evidence.final_state_visibility,
                "plot_path": convergence_plot.relative_to(temporary).as_posix(),
                **({"recovery": recovery_document} if recovery_document else {}),
            },
            "artifacts": artifacts,
            "scientific_boundary": SCIENTIFIC_BOUNDARY + (
                " The PCA was refitted on the recorded QC cohort. The atlas and copied "
                "source momenta retain every specimen."
                if cohort is not None
                else ""
            ),
            "immutability_contract": {
                "publication": "atomic no-replace directory publication",
                "verification": (
                    "schema, complete artifact inventory, hashes, recomputed PCA tables, "
                    "and regenerated convergence plot"
                ),
                "source_binding": (
                    "copied raw Deformetrica parameters, objective history, terminal log, "
                    "plus source run hashes"
                ),
            },
            **({"qc_cohort": cohort} if cohort is not None else {}),
        }
        _validate_manifest(manifest)
        manifest_path = temporary / REFERENCE_PCA_MANIFEST
        _write_json_exclusive(manifest_path, manifest)
        (temporary / REFERENCE_PCA_SIDECAR).write_text(
            sha256_file(manifest_path) + "\n",
            encoding="ascii",
            newline="\n",
        )
        _verify_reference_pca_bundle(temporary, source_inputs=inputs)
        publish_directory_exclusive(temporary, target)
        return _verify_reference_pca_bundle(target, source_inputs=inputs).bundle_directory
    except Exception:
        if temporary.exists() and temporary.parent == target.parent:
            shutil.rmtree(temporary)
        raise


@dataclass(frozen=True)
class ReferencePCABundle:
    bundle_directory: Path
    manifest: Mapping[str, Any]
    pca: PCAResult


def _safe_bundle_path(root: Path, value: object, label: str) -> Path:
    relative = PurePosixPath(str(value))
    if relative.is_absolute() or ".." in relative.parts or relative.as_posix() in {"", "."}:
        raise ReferencePCAError(f"{label} escapes the PCA bundle")
    candidate = root.joinpath(*relative.parts)
    cursor = root
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ReferencePCAError(f"{label} is symbolic: {relative.as_posix()}")
    try:
        candidate.resolve().relative_to(root.resolve())
    except ValueError as error:
        raise ReferencePCAError(f"{label} does not resolve inside the PCA bundle") from error
    return candidate


def _read_csv(path: Path, label: str) -> list[list[str]]:
    try:
        with path.open("r", encoding="utf-8", errors="strict", newline="") as handle:
            return list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error) as error:
        raise ReferencePCAError(f"Could not read {label}: {path}") from error


def _assert_numeric_rows_close(
    observed: Sequence[Sequence[str]],
    expected: Sequence[Sequence[str]],
    *,
    label: str,
) -> None:
    if len(observed) != len(expected) or not observed or observed[0] != list(expected[0]):
        raise ReferencePCAError(f"{label} structure differs from recomputed PCA")
    for line, (actual, wanted) in enumerate(zip(observed[1:], expected[1:], strict=True), start=2):
        if len(actual) != len(wanted) or actual[0] != wanted[0]:
            raise ReferencePCAError(f"{label} identity differs at CSV line {line}")
        try:
            actual_values = np.asarray(actual[1:], dtype=np.float64)
            wanted_values = np.asarray(wanted[1:], dtype=np.float64)
        except ValueError as error:
            raise ReferencePCAError(f"{label} contains a non-number at CSV line {line}") from error
        # Independently recomputed eigensystems can differ by a few hundred ulps
        # across otherwise compatible BLAS/LAPACK builds.  The bundle bytes and
        # hashes remain exact; this tolerance applies only to the scientific
        # equality check against a fresh float64 recomputation.
        if not bool(
            np.allclose(
                actual_values,
                wanted_values,
                rtol=_RECOMPUTED_CSV_RTOL,
                atol=_RECOMPUTED_CSV_ATOL,
                equal_nan=False,
            )
        ):
            raise ReferencePCAError(f"{label} values differ at CSV line {line}")


def _verify_summary(observed: Mapping[str, Any], pca: PCAResult) -> None:
    expected = pca_summary_document(pca)
    scalar_keys = (
        "feature_space",
        "sample_labels",
        "feature_labels",
        "number_of_components",
        "numerical_rank",
        "tied_component_groups",
        "zero_variance_components",
        "sign_convention",
    )
    if any(observed.get(key) != expected[key] for key in scalar_keys):
        raise ReferencePCAError("PCA summary identity or structural evidence differs")
    for key in (
        "total_variance",
        "singular_values",
        "explained_variance",
        "explained_variance_ratio",
    ):
        try:
            actual = np.asarray(observed[key], dtype=np.float64)
            wanted = np.asarray(expected[key], dtype=np.float64)
        except (KeyError, TypeError, ValueError) as error:
            raise ReferencePCAError(f"PCA summary {key} is invalid") from error
        if actual.shape != wanted.shape or not bool(
            np.allclose(actual, wanted, rtol=1e-12, atol=1e-14, equal_nan=False)
        ):
            raise ReferencePCAError(f"PCA summary {key} differs from recomputation")


def _verify_source_binding(manifest: Mapping[str, Any], inputs: ReferenceMomentaInput) -> None:
    source_run = inputs.run_directory
    if _source_hashes(source_run) != inputs.source_hashes:
        raise ReferencePCAError("Source run metadata changed after verification")
    for path, record in (
        (inputs.momenta_path, inputs.momenta_record),
        (inputs.control_points_path, inputs.control_points_record),
    ):
        if path.is_symlink() or sha256_file(path) != record["sha256"]:
            raise ReferencePCAError("Source parameters changed after verification")
    if manifest["source_run"] != _source_run_document(inputs):
        raise ReferencePCAError("PCA bundle source-run hashes differ from the current run")
    if tuple(manifest["inputs"]["subject_labels"]) != inputs.subject_labels:
        raise ReferencePCAError("PCA bundle subject order differs from the source run")
    if manifest["bundle_version"] in {"0.3", QC_REFERENCE_PCA_BUNDLE_VERSION}:
        for name, record in (
            ("momenta", inputs.momenta_record), ("control_points", inputs.control_points_record),
        ):
            copied = manifest["inputs"][name]
            if copied != _source_artifact(record, copied["copied_path"]):
                raise ReferencePCAError(f"Copied PCA {name} differs from the exact source run")
    if (
        manifest["bundle_version"] in {"0.3", QC_REFERENCE_PCA_BUNDLE_VERSION}
        and manifest["pca"]["method_id"] == LDDMM_REFERENCE_PCA_METHOD_ID
        and not math.isclose(
            float(manifest["pca"]["method_parameters"]["deformation_kernel_width"]),
            _deformation_kernel_width(inputs),
            rel_tol=0.0,
            abs_tol=0.0,
        )
    ):
        raise ReferencePCAError("PCA deformation kernel width differs from the exact source run")
    if manifest["bundle_version"] in {"0.2", "0.3", QC_REFERENCE_PCA_BUNDLE_VERSION}:
        optimization = manifest["optimization"]
        if optimization["configured_maximum_iterations"] != atlas_iteration_limit(
            inputs.run_report.manifest["effective_config"]
        ):
            raise ReferencePCAError("Configured iteration limit differs from the source run")
        if "recovery" in optimization:
            if inputs.run_report.convergence:
                raise ReferencePCAError(
                    "Export-only recovery unexpectedly logged new objective states"
                )
            try:
                _history, paths = verified_export_history(source_run, inputs.run_report)
            except (ConfigurationError, OSError, KeyError, TypeError, ValueError) as error:
                raise ReferencePCAError(f"Recovery source binding failed: {error}") from error
        else:
            paths = {
                "convergence": source_run / "logs/convergence.csv",
                "terminal_log": source_run / "logs/deformetrica.log",
            }
        for key, path in paths.items():
            record = (
                optimization[key]
                if key in {"convergence", "terminal_log"}
                else optimization["recovery"][key]
            )
            if (
                path.is_symlink()
                or not path.is_file()
                or path.stat().st_size != int(record["bytes"])
                or sha256_file(path) != str(record["sha256"])
            ):
                raise ReferencePCAError(
                    f"Reference result {key.replace('_', ' ')} differs from the source run"
                )


def _verify_optimization(root: Path, manifest: Mapping[str, Any]) -> None:
    document = manifest["optimization"]
    convergence_record = document["convergence"]
    log_record = document["terminal_log"]
    convergence_path = _safe_bundle_path(
        root,
        convergence_record["copied_path"],
        "Copied convergence history",
    )
    log_path = _safe_bundle_path(root, log_record["copied_path"], "Copied terminal log")
    for path, record, label in (
        (convergence_path, convergence_record, "convergence history"),
        (log_path, log_record, "terminal log"),
    ):
        if (
            not path.is_file()
            or path.stat().st_size != int(record["bytes"])
            or sha256_file(path) != str(record["sha256"])
        ):
            raise ReferencePCAError(f"Copied Deformetrica {label} differs from source hash")
    try:
        convergence = _load_convergence(convergence_path)
        if not convergence:
            raise ConfigurationError("Empty convergence history")
        _compare_convergence(log_path, convergence)
    except (ConfigurationError, OSError) as error:
        raise ReferencePCAError(f"Invalid copied convergence evidence: {error}") from error
    maximum = document["configured_maximum_iterations"]
    if "recovery" in document:
        recovery = document["recovery"]
        copied_paths = {}
        for key in ("declaration", "state_verification", "source_result"):
            record = recovery[key]
            path = _safe_bundle_path(root, record["copied_path"], "Copied recovery evidence")
            if path.stat().st_size != record["bytes"] or sha256_file(path) != record["sha256"]:
                raise ReferencePCAError("Copied recovery evidence differs from its source hash")
            copied_paths[key] = path
        try:
            history = read_export_history(
                copied_paths["declaration"],
                copied_paths["state_verification"],
                copied_paths["source_result"],
                convergence_path,
                log_path,
                maximum_iterations=maximum,
            )
        except (ConfigurationError, OSError, KeyError, TypeError, ValueError) as error:
            raise ReferencePCAError(f"Copied recovery history failed: {error}") from error
        if (
            recovery["source_run_id"] != history.declaration["source_run_id"]
            or recovery["checkpoint_iteration"] != history.declaration["checkpoint_iteration"]
            or recovery["optimizer_iterations_added"] != 0
            or document["duration_seconds"] != history.duration_seconds
        ):
            raise ReferencePCAError("Recovery summary differs from the retained source evidence")
        stop = history.stop
    else:
        stop = detect_reference_stop_evidence(
            log_path.read_text(encoding="utf-8", errors="replace"),
            final_iteration=convergence[-1].iteration,
            maximum_iterations=maximum,
        )
    expected_identity = {
        "observations": len(convergence),
        "first_iteration": convergence[0].iteration,
        "last_observed_iteration": convergence[-1].iteration,
        "reported_stop_signal": stop.signal,
        "stop_interpretation": stop.summary,
        "final_state_visibility": stop.final_state_visibility,
    }
    if any(document[key] != value for key, value in expected_identity.items()):
        raise ReferencePCAError(
            "Optimization summary differs from the copied objective history or terminal log"
        )
    plot_path = _safe_bundle_path(root, document["plot_path"], "Convergence plot")
    expected_svg = reference_convergence_svg(
        convergence,
        maximum_iterations=maximum,
        duration_seconds=(
            None if document["duration_seconds"] is None else float(document["duration_seconds"])
        ),
        stop_evidence=stop,
    )
    try:
        observed_svg = plot_path.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeError) as error:
        raise ReferencePCAError("Could not read the convergence SVG") from error
    if observed_svg != expected_svg:
        raise ReferencePCAError(
            "Deformetrica convergence plot differs from deterministic regeneration"
        )


def verify_reference_pca_bundle(
    bundle_directory: Path | str,
    *,
    source_run: Path | str | None = None,
) -> ReferencePCABundle:
    """Fully verify an analysis bundle and, when requested, all source output files."""
    inputs = None if source_run is None else load_reference_momenta(source_run)
    return _verify_reference_pca_bundle(bundle_directory, source_inputs=inputs)


def _verify_reference_pca_bundle(
    bundle_directory: Path | str,
    *,
    source_inputs: ReferenceMomentaInput | None = None,
) -> ReferencePCABundle:
    """Verify bundle inventory and recompute PCA from its copied raw parameters."""

    root = Path(bundle_directory).expanduser().resolve()
    if not root.is_dir() or root.is_symlink():
        raise ReferencePCAError(f"Reference PCA bundle is missing or symbolic: {root}")
    manifest_path = root / REFERENCE_PCA_MANIFEST
    sidecar_path = root / REFERENCE_PCA_SIDECAR
    if not manifest_path.is_file() or not sidecar_path.is_file():
        raise ReferencePCAError("Reference PCA manifest or SHA-256 sidecar is missing")
    expected_manifest_hash = sidecar_path.read_text(encoding="ascii").strip()
    if expected_manifest_hash != sha256_file(manifest_path):
        raise ReferencePCAError("Reference PCA manifest SHA-256 does not match its sidecar")
    try:
        manifest = load_strict_json_object(
            manifest_path.read_bytes(),
            manifest_path,
            label="Reference PCA manifest",
        )
    except (ConfigurationError, OSError) as error:
        raise ReferencePCAError(str(error)) from error
    _validate_manifest(manifest)

    declared: set[str] = set()
    for record in manifest["artifacts"]:
        relative = str(record["path"])
        if relative in declared:
            raise ReferencePCAError(f"Duplicate PCA artifact inventory path: {relative}")
        declared.add(relative)
        path = _safe_bundle_path(root, relative, "PCA artifact")
        if not path.is_file():
            raise ReferencePCAError(f"PCA artifact is missing: {relative}")
        if path.stat().st_size != int(record["bytes"]):
            raise ReferencePCAError(f"PCA artifact size differs: {relative}")
        if sha256_file(path) != str(record["sha256"]):
            raise ReferencePCAError(f"PCA artifact SHA-256 differs: {relative}")
    actual = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name not in {REFERENCE_PCA_MANIFEST, REFERENCE_PCA_SIDECAR}
    }
    if actual != declared:
        raise ReferencePCAError("PCA artifact inventory is incomplete or lists absent files")

    input_document = manifest["inputs"]
    raw_momenta = _safe_bundle_path(
        root,
        input_document["momenta"]["copied_path"],
        "Copied momenta",
    )
    raw_controls = _safe_bundle_path(
        root,
        input_document["control_points"]["copied_path"],
        "Copied control points",
    )
    for path, record, label in (
        (raw_momenta, input_document["momenta"], "momenta"),
        (raw_controls, input_document["control_points"], "control points"),
    ):
        if path.stat().st_size != int(record["bytes"]) or sha256_file(path) != str(
            record["sha256"]
        ):
            raise ReferencePCAError(f"Copied raw Deformetrica {label} differs from source hash")
    momenta = read_deformetrica_momenta(raw_momenta)
    control_points = read_deformetrica_control_points(raw_controls, expected_count=momenta.shape[1])
    labels = tuple(input_document["subject_labels"])
    if (
        momenta.shape
        != (
            int(input_document["subjects"]),
            int(input_document["control_point_count"]),
            3,
        )
        or len(labels) != momenta.shape[0]
    ):
        raise ReferencePCAError("Copied raw parameters differ from declared dimensions")
    summary_path = _safe_bundle_path(root, manifest["pca"]["summary_path"], "PCA summary")
    try:
        summary = load_strict_json_object(
            summary_path.read_bytes(), summary_path, label="PCA summary"
        )
        legacy_csv = legacy_pca_csv(summary)
    except (ConfigurationError, OSError, ValueError) as error:
        raise ReferencePCAError(str(error)) from error
    if not legacy_csv:
        _verify_momenta_csv(root, labels, momenta)
    if manifest["bundle_version"] == QC_REFERENCE_PCA_BUNDLE_VERSION:
        declared_cohort = manifest["qc_cohort"]
        cohort, rows = _reviewed_cohort(
            labels, declared_cohort["decisions"], declared_cohort["review_sha256"],
        )
        if declared_cohort != cohort:
            raise ReferencePCAError(
                "Retained PCA subjects differ from the recorded visual decisions"
            )
        momenta = momenta[rows]
        labels = tuple(cohort["included_subjects"])
    try:
        if manifest["bundle_version"] in {"0.3", QC_REFERENCE_PCA_BUNDLE_VERSION}:
            method_id = str(manifest["pca"]["method_id"])
            if method_id == LDDMM_REFERENCE_PCA_METHOD_ID:
                method_parameters = manifest["pca"]["method_parameters"]
                expected_parameters = {
                    "deformation_kernel_width": float(
                        method_parameters["deformation_kernel_width"]
                    ),
                    "kernel_convention": LDDMM_KERNEL_CONVENTION,
                    "control_points_sha256": str(input_document["control_points"]["sha256"]),
                }
                # Legacy bundles bind the dense solver's particular basis even
                # in tied or zero-variance subspaces. Never relax CSV checks.
                legacy = "solver" not in method_parameters
                if not legacy:
                    expected_parameters["solver"] = _LDDMM_SOLVER
                if method_parameters != expected_parameters:
                    raise ReferencePCAError(
                        "PCA deformation metric parameters differ from copied controls"
                    )
                retained = int(manifest["pca"]["components"])
                _check_lddmm_memory(*momenta.shape[:2], retained, legacy=legacy, bundle=True)
                solver = _legacy_lddmm_metric_momenta_pca if legacy else lddmm_metric_momenta_pca
                pca = solver(
                    momenta,
                    control_points,
                    deformation_kernel_width=float(method_parameters["deformation_kernel_width"]),
                    n_components=retained,
                    subject_labels=labels,
                )
            elif method_id == CARTESIAN_REFERENCE_PCA_METHOD_ID:
                method_parameters = manifest["pca"]["method_parameters"]
                if method_parameters != {}:
                    raise ReferencePCAError(
                        "Cartesian PCA must not declare deformation metric parameters"
                    )
                pca = momenta_pca(
                    np.array(momenta, dtype=np.float64, copy=True),
                    n_components=int(manifest["pca"]["components"]),
                    subject_labels=labels,
                )
            else:
                raise ReferencePCAError(f"Unsupported reference PCA method: {method_id}")
            if (
                manifest["pca"]["method"] != pca.method
                or manifest["pca"]["feature_space"] != pca.feature_space
            ):
                raise ReferencePCAError(
                    "PCA method identity or parameters differ from recomputation"
                )
        else:
            pca = momenta_pca(
                np.array(momenta, dtype=np.float64, copy=True),
                n_components=int(manifest["pca"]["components"]),
                subject_labels=labels,
            )
    except (TypeError, ValueError, np.linalg.LinAlgError) as error:
        raise ReferencePCAError(f"Could not recompute momenta PCA: {error}") from error
    if pca.numerical_rank != int(manifest["pca"]["numerical_rank"]) or not math.isclose(
        pca.total_variance,
        float(manifest["pca"]["total_variance"]),
        rel_tol=1e-12,
        abs_tol=1e-14,
    ):
        raise ReferencePCAError("PCA manifest statistics differ from recomputation")
    _verify_summary(summary, pca)
    _assert_numeric_rows_close(
        _read_csv(
            _safe_bundle_path(root, manifest["pca"]["scores_path"], "PCA scores"),
            "PCA scores",
        ),
        pca_score_rows(pca, legacy=legacy_csv),
        label="PCA scores",
    )
    _assert_numeric_rows_close(
        _read_csv(
            _safe_bundle_path(root, manifest["pca"]["loadings_path"], "PCA loadings"),
            "PCA loadings",
        ),
        pca_loading_rows(pca, legacy=legacy_csv),
        label="PCA loadings",
    )
    _assert_numeric_rows_close(
        _read_csv(_safe_bundle_path(root, manifest["pca"]["mean_path"], "PCA mean"), "PCA mean"),
        pca_mean_rows(pca, legacy=legacy_csv),
        label="PCA mean",
    )
    if manifest["bundle_version"] in {"0.2", "0.3", QC_REFERENCE_PCA_BUNDLE_VERSION}:
        _verify_optimization(root, manifest)
    if source_inputs is not None:
        _verify_source_binding(manifest, source_inputs)
    return ReferencePCABundle(root, manifest, pca)
