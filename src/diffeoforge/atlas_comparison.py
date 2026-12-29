"""Direct quantitative comparison of two verified atlas/PCA results."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import shutil
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any

import numpy as np

from diffeoforge.analysis.pca import PCAResult
from diffeoforge.analysis.pca_stability import compare_pca_stability
from diffeoforge.atomic_io import write_text_safely
from diffeoforge.config import ConfigurationError
from diffeoforge.desktop.atlas_qc import SURFACE_COLUMNS, metric_definition
from diffeoforge.desktop.reference_result_review import review_reference_result
from diffeoforge.desktop.result_review import (
    ModernResultReview,
    ModernResultReviewError,
    review_modern_result,
    verify_result_artifact,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_pca import verify_reference_pca_bundle
from diffeoforge.reference_sensitivity_assessment import (
    compare_ordered_atlas_templates,
)
from diffeoforge.runs import publish_directory_exclusive
from diffeoforge.scientific_csv import (
    csv_number_cell,
    csv_table_text,
    csv_text_cell,
    legacy_csv_text_cell,
    ordered_labels,
    verify_numeric_cells,
)
from diffeoforge.strict_json import load_strict_json_object

LEGACY_ATLAS_COMPARISON_VERSION = "0.1"
SURFACE_ATLAS_COMPARISON_VERSION = "0.2"
_PRE_UNIT_VERSIONS = (LEGACY_ATLAS_COMPARISON_VERSION, SURFACE_ATLAS_COMPARISON_VERSION)
_ARCHIVED_VERSIONS = (*_PRE_UNIT_VERSIONS, "0.3")
ATLAS_COMPARISON_VERSION = "0.4"
ATLAS_COMPARISON_MANIFEST = "atlas-comparison-manifest.json"
ATLAS_COMPARISON_SIDECAR = "atlas-comparison-manifest.sha256"
ATLAS_COMPARISON_JSON = "atlas-comparison.json"
ATLAS_COMPARISON_HTML = "atlas-comparison.html"
ATLAS_COMPARISON_SUBJECTS = "subject-residual-comparison.csv"
_MICROMETERS = {"micrometer": 1, "millimeter": 1000, "centimeter": 10000, "meter": 1000000}
SCIENTIFIC_BOUNDARY = (
    "This is a paired descriptive comparison of verified numerical atlas outputs. It "
    "does not select a universally superior engine or parameter set, establish biological "
    "meaning, or make automatic specimen-exclusion decisions."
)


class AtlasComparisonError(RuntimeError):
    """Raised when source runs cannot be compared or an artifact changed."""


def _canonical_json(value: object) -> str:
    return (
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )


def _review(directory: Path | str, *, create_pca_if_missing: bool = True) -> ModernResultReview:
    try:
        return review_modern_result(directory)
    except (ModernResultReviewError, OSError, RuntimeError, TypeError, ValueError):
        try:
            from diffeoforge.desktop.reference_result_review import review_current_reference_result

            return review_current_reference_result(
                directory, create_pca_if_missing=create_pca_if_missing
            )
        except (ModernResultReviewError, OSError, RuntimeError, TypeError, ValueError) as error:
            raise AtlasComparisonError(
                f"Could not verify atlas/PCA result {Path(directory)}: {error}"
            ) from error


def _review_recorded_source(source: dict[str, Any], *, legacy: bool = False) -> ModernResultReview:
    """Reopen the exact analysis selected when a comparison was published."""
    try:
        directory = source["run_directory"]
        if source["engine_route"] == "deformetrica_reference":
            return review_reference_result(
                directory,
                create_pca_if_missing=False,
                bundle_directory=source["pca_bundle_directory"],
                legacy_qc=legacy or source.get("registration_metric") == "nearest-vertex-v1",
                legacy_surface=source.get("registration_metric") == "atlas-point-to-surface-v1",
            )
        if source["engine_route"] == "modern":
            return review_modern_result(directory)
        raise ValueError("Unknown atlas engine")
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        raise AtlasComparisonError(
            f"Recorded atlas/PCA source did not reverify: {error}"
        ) from error


def _pca(review: ModernResultReview) -> PCAResult:
    try:
        path = review.workflow_manifest_path
        document = path.read_bytes()
        if hashlib.sha256(document).hexdigest() != review.workflow_manifest_sha256:
            raise ValueError("Workflow manifest changed before comparing coordinate units")
        workflow = load_strict_json_object(document, path, label="Atlas workflow")
        if review.engine_route == "deformetrica_reference":
            bundle = verify_reference_pca_bundle(review.bundle_directory)
            control_hash = bundle.manifest["inputs"]["control_points"]["sha256"]
            units = workflow["effective_config"]["input"]["units"]
        else:
            from diffeoforge.legacy_results.pca import verify_modern_pca_bundle

            bundle = verify_modern_pca_bundle(review.bundle_directory)
            control_hash = bundle.control_points_sha256
            units = workflow["input"]["units"]
        return replace(bundle.pca, control_points_sha256=control_hash, coordinate_units=units)
    except (ConfigurationError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        raise AtlasComparisonError(f"Could not reverify PCA source: {error}") from error


def _source(review: ModernResultReview) -> dict[str, object]:
    return {
        "run_directory": str(review.run_directory),
        "project": review.project_name,
        "engine_route": review.engine_route,
        "workflow_manifest_path": str(review.workflow_manifest_path),
        "workflow_manifest_sha256": review.workflow_manifest_sha256,
        "pca_bundle_directory": str(review.bundle_directory),
        "pca_manifest_path": str(review.bundle_manifest_path),
        "pca_manifest_sha256": review.bundle_manifest_sha256,
    }


def _residuals(review: ModernResultReview) -> dict[str, float]:
    return {item.subject_name: float(item.residual_p95) for item in review.registration_qc}


def _same_metric(first: ModernResultReview, second: ModernResultReview) -> bool:
    return (
        first.engine_route == second.engine_route
        and first.registration_qc_metric_label == second.registration_qc_metric_label
        and metric_definition(first) == metric_definition(second)
    )


def _coordinate_factor(first: str | None, second: str | None) -> float | None:
    """Return the number of first-atlas units in one second-atlas unit."""
    if first == second == "unitless":
        return 1.0
    if first not in _MICROMETERS or second not in _MICROMETERS:
        return None
    return _MICROMETERS[second] / _MICROMETERS[first]


def _residual_measure(review: ModernResultReview, units: str | None) -> dict[str, Any]:
    if review.engine_route == "deformetrica_reference":
        return {"metric": review.registration_qc_metric_label, "unit": units or "unknown"}
    # Modern residuals depend on the attachment kernel. Coordinate conversion
    # alone cannot convert an attachment value into a length.
    path = review.bundle_manifest_path
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != review.bundle_manifest_sha256:
        raise AtlasComparisonError("Modern bundle manifest changed during comparison")
    model = load_strict_json_object(data, path, label="Modern atlas bundle")["model"]
    return {
        "metric": "attachment residual",
        "unit": "attachment units",
        "coordinate_unit": units or "unknown",
        "attachment_type": model["attachment_type"],
        "attachment_kernel_width": model["attachment_kernel_width"],
    }


def _residual_summary(values: dict[str, float]) -> dict[str, float | int | None]:
    if not values:
        return {"subject_count": 0, "median": None, "p95": None, "maximum": None}
    observed = np.asarray(tuple(values.values()), dtype=np.float64)
    return {
        "subject_count": len(observed),
        "median": float(np.median(observed)),
        "p95": float(np.quantile(observed, 0.95, method="linear")),
        "maximum": float(np.max(observed)),
    }


def _top_fraction(values: dict[str, float], fraction: float = 0.10) -> tuple[str, ...]:
    count = max(1, int(math.ceil(len(values) * fraction)))
    ranked = sorted(values.items(), key=lambda item: (-item[1], item[0].casefold()))
    return tuple(name for name, _ in ranked[:count])


def _comparison_payload(
    first: ModernResultReview,
    second: ModernResultReview,
    *,
    first_label: str,
    second_label: str,
    variance_target: float,
    created_at: str,
    version: str,
) -> dict[str, Any]:
    if not first_label.strip() or not second_label.strip() or first_label == second_label:
        raise AtlasComparisonError("Comparison labels must be nonempty and distinct")
    if not 0.0 < float(variance_target) <= 1.0:
        raise AtlasComparisonError("variance_target must be in (0, 1]")
    try:
        parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError as error:
        raise AtlasComparisonError("created_at must be ISO-8601") from error
    if parsed.tzinfo is None:
        raise AtlasComparisonError("created_at must include a timezone offset")
    if first.run_directory == second.run_directory:
        raise AtlasComparisonError("Atlas comparison requires two distinct results")
    first_pca = _pca(first)
    second_pca = _pca(second)
    first_residuals = _residuals(first)
    second_residuals = _residuals(second)
    shared_subjects = tuple(sorted(set(first_residuals) & set(second_residuals), key=str.casefold))
    matching = bool(first_residuals) and first_residuals.keys() == second_residuals.keys()
    legacy = version == LEGACY_ATLAS_COMPARISON_VERSION
    historical = version in _PRE_UNIT_VERSIONS
    comparable = legacy or _same_metric(first, second)
    pairing_error = None
    if historical:
        # Keep published comparisons byte-identical, including their original
        # unit handling, cohort restrictions and overlapping near-zero counts.
        factor = 1.0
    else:
        factor = _coordinate_factor(first_pca.coordinate_units, second_pca.coordinate_units)
        left = _residual_measure(first, first_pca.coordinate_units)
        right = _residual_measure(second, second_pca.coordinate_units)
        if not comparable:
            pairing_error = "Residual definitions differ."
        elif "attachment_type" in left and left != right:
            comparable = False
            pairing_error = "Attachment type, kernel width or coordinate units differ."
        elif factor is None:
            pairing_error = "Unknown or incompatible coordinate units."
        elif not matching:
            pairing_error = "Residuals require matching, nonempty subject sets."
    paired_residuals = None
    outlier_overlap = None
    if matching and comparable and pairing_error is None and factor is not None:
        differences = np.asarray(
            [first_residuals[name] - second_residuals[name] * factor for name in shared_subjects],
            dtype=np.float64,
        )
        first_high = set(_top_fraction(first_residuals))
        second_high = set(_top_fraction(second_residuals))
        equal = np.isclose(differences, 0.0, rtol=1e-12, atol=1e-15)
        ranked = differences if historical else differences[~equal]
        paired_residuals = {
            "subject_count": len(shared_subjects),
            "median_first_minus_second": float(np.median(differences)),
            "first_lower_count": int(np.sum(ranked < 0.0)),
            "equal_count": int(np.sum(equal)),
            "second_lower_count": int(np.sum(ranked > 0.0)),
        }
        if not historical:
            paired_residuals.update(unit=left["unit"], second_to_first_factor=factor)
        outlier_overlap = {
            "selection_fraction": 0.10,
            "first": sorted(first_high, key=str.casefold),
            "second": sorted(second_high, key=str.casefold),
            "jaccard": len(first_high & second_high) / len(first_high | second_high),
            "boundary": "High residual means visual-inspection priority, not exclusion.",
        }

    try:
        if factor is None:
            raise ValueError("Unknown or incompatible coordinate units.")
        template = compare_ordered_atlas_templates(
            verify_result_artifact(first, "estimated-template"),
            verify_result_artifact(second, "estimated-template"),
            second_to_first_factor=factor,
        )
        template_evidence: dict[str, object] = {
            "available": True,
            **template,
            "metric": "corresponding ordered-vertex displacement",
        }
        if not historical:
            template_evidence.update(
                unit=first_pca.coordinate_units, second_to_first_factor=factor,
            )
    except (KeyError, ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
        template_evidence = {
            "available": False,
            "unavailable_reason": str(error),
        }

    if set(first_pca.sample_labels) == set(second_pca.sample_labels):
        try:
            stability = compare_pca_stability(
                first_pca,
                second_pca,
                variance_target=variance_target,
            )
            pca_evidence: dict[str, object] = {
                "available": True,
                **stability.as_manifest(),
            }
        except (TypeError, ValueError) as error:
            pca_evidence = {"available": False, "unavailable_reason": str(error)}
    else:
        pca_evidence = {
            "available": False,
            "unavailable_reason": "PCA specimen identities differ; paired stability is undefined.",
        }
    payload = {
        "comparison_version": version,
        "created_at": created_at,
        "labels": {"first": first_label, "second": second_label},
        "sources": {"first": _source(first), "second": _source(second)},
        "technical_status": {
            "first": {
                "optimizer_converged": first.optimizer_converged,
                "termination_reason": first.optimizer_termination_reason,
                "completed_cycles_or_iterations": first.optimizer_cycles_completed,
                "configured_maximum": first.optimizer_max_cycles,
                "duration_seconds": first.execution_duration_seconds,
            },
            "second": {
                "optimizer_converged": second.optimizer_converged,
                "termination_reason": second.optimizer_termination_reason,
                "completed_cycles_or_iterations": second.optimizer_cycles_completed,
                "configured_maximum": second.optimizer_max_cycles,
                "duration_seconds": second.execution_duration_seconds,
            },
        },
        "registration_residuals": {
            "metric_boundary": (
                "Residuals are compared directly only for named metrics in each verified "
                "result. Cross-engine objective scales are not assumed equivalent."
            ),
            "first": _residual_summary(first_residuals),
            "second": _residual_summary(second_residuals),
            "paired": paired_residuals,
        },
        "high_residual_subject_overlap": outlier_overlap,
        "estimated_template_distance": template_evidence,
        "pca_stability": pca_evidence,
        "scientific_boundary": SCIENTIFIC_BOUNDARY,
    }
    if not legacy:
        residuals = payload["registration_residuals"]
        residuals["metrics_match"] = comparable
        residuals["metric_boundary"] = (
            "The median and P95 summarize specimen residuals across each full atlas cohort. "
            "Check that coordinate units and preprocessing agree before comparing values."
            if comparable else
            "Residual definitions differ. Paired residual differences and high-residual "
            "overlap are omitted. Each summary uses its own metric."
        )
        for key, review in (("first", first), ("second", second)):
            definition = metric_definition(review)
            residuals[key]["metric"] = review.registration_qc_metric_label
            residuals[key]["distance_definition"] = definition
            if definition:
                payload["sources"][key]["registration_metric"] = definition["version"]
        if outlier_overlap is not None:
            outlier_overlap["boundary"] = (
                "This descriptive overlap uses the highest 10% of residuals in each cohort. "
                "Mandatory QC uses a separate upper fence."
            )
    if not historical:
        residuals["first"].update(left)
        residuals["second"].update(right)
        residuals["unavailable_reason"] = pairing_error
        residuals["metric_boundary"] = (
            "Each summary uses the full atlas cohort and its source units. "
            "Paired differences use the first atlas units."
        )
    if any(
        review.engine_route == "deformetrica_reference"
        and review.bundle_directory.name.startswith("reference-pca-qc-")
        for review in (first, second)
    ):
        payload["pca_cohorts"] = {
            key: {
                "atlas_subject_count": len(residuals),
                "pca_subject_count": len(pca.sample_labels),
                "pca_subjects": list(pca.sample_labels),
                "excluded_from_pca": sorted(residuals.keys() - set(pca.sample_labels)),
            }
            for key, residuals, pca in (
                ("first", first_residuals, first_pca),
                ("second", second_residuals, second_pca),
            )
        }
    return payload


def _archived_subject_order(path: Path, subjects: list[str]) -> list[str]:
    # Match escaped cells only within their expected casefold group. A literal
    # leading apostrophe can otherwise look like an escaped formula prefix.
    by_cell = {(name.casefold(), legacy_csv_text_cell(name)): name for name in subjects}
    try:
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            next(reader, None)
            return [
                by_cell[(name.casefold(), row[0])]
                for name, row in zip(subjects, reader, strict=True)
            ]
    except (OSError, ValueError, csv.Error, IndexError, KeyError) as error:
        raise AtlasComparisonError("Invalid archived atlas comparison subject CSV") from error


def _subject_csv(
    first: ModernResultReview,
    second: ModernResultReview,
    payload: dict[str, Any],
    *,
    archived_csv: Path | None = None,
) -> str:
    left = _residuals(first)
    right = _residuals(second)
    version = payload["comparison_version"]
    legacy = version == LEGACY_ATLAS_COMPARISON_VERSION
    historical = version in _PRE_UNIT_VERSIONS
    archived = version in _ARCHIVED_VERSIONS
    encode = legacy_csv_text_cell if archived else csv_text_cell
    subjects = ordered_labels(left.keys() | right.keys())
    if (
        archived_csv is not None
        and historical
        and len({name.casefold() for name in subjects}) < len(subjects)
    ):
        # Old sets broke ties by hash seed. Recover only the order and regenerate every cell.
        order = _archived_subject_order(archived_csv, subjects)
        subjects = ordered_labels(subjects, archived_order=order)
    labels = payload["labels"]
    columns = ["subject", labels["first"], labels["second"], "first_minus_second"]
    residuals = payload["registration_residuals"]
    paired = residuals["paired"]
    details = []
    if not legacy:
        for side, review in (("first", first), ("second", second)):
            columns.extend(
                f"{side}_{column}" for column in ("metric", "metric_version", *SURFACE_COLUMNS)
            )
            definition = residuals[side]["distance_definition"] or {}
            details.append((
                residuals[side]["metric"],
                definition.get("version", ""),
                {item.subject_name: item.surface_qc for item in review.registration_qc},
            ))
    if not historical:
        columns.extend(("first_unit", "second_unit", "difference_unit", "unavailable_reason"))
    if not archived and len(set(columns)) != len(columns):
        # A run label can also name a fixed column such as "subject" or "first_metric".
        columns[1:3] = [
            f"first_residual[{labels['first']}]",
            f"second_residual[{labels['second']}]",
        ]
    headers = columns if historical else list(map(encode, columns))
    rows = []
    encoded_rows = []
    for subject in subjects:
        first_value = left.get(subject)
        second_value = right.get(subject)
        difference = None
        if first_value is not None and second_value is not None:
            if historical:
                # v0.2 wrote differences even for partial cohort overlap.
                if legacy or residuals["metrics_match"]:
                    difference = first_value - second_value
            elif paired:
                difference = first_value - second_value * paired["second_to_first_factor"]
        row = [subject, first_value, second_value, difference]
        for label, metric_version, by_name in details:
            surface = by_name.get(subject)
            row.extend((label, metric_version))
            row.extend(None if surface is None else surface[key] for key in SURFACE_COLUMNS)
        if not historical:
            row.extend((
                residuals["first"]["unit"], residuals["second"]["unit"],
                paired["unit"] if paired else "", residuals["unavailable_reason"] or "",
            ))
            rows.append(row)
        values = [
            encode(value) if isinstance(value, str) else csv_number_cell(value)
            for value in row
        ]
        # v0.1 escaped negative numeric differences together with text cells.
        encoded_rows.append(list(map(encode, values)) if legacy else values)
    try:
        if archived:
            buffer = StringIO(newline="")
            writer = csv.writer(buffer, lineterminator="\n")
            writer.writerow(headers)
            writer.writerows(encoded_rows)
            content = buffer.getvalue()
            if not historical:
                verify_numeric_cells(content, rows, legacy=True)
        else:
            content = csv_table_text(headers, encoded_rows)
            verify_numeric_cells(content, rows, headers=columns)
    except (ValueError, csv.Error) as error:
        raise AtlasComparisonError("Atlas comparison CSV round-trip failed") from error
    return content


def _html_report(payload: dict[str, Any]) -> str:
    labels = payload["labels"]
    residuals = payload["registration_residuals"]
    template = payload["estimated_template_distance"]
    pca = payload["pca_stability"]
    template_text = (
        f"ordered-vertex p95 {template['ordered_vertex_p95']:.6g}; "
        f"RMS {template['ordered_vertex_rms']:.6g}"
        if template["available"]
        else f"unavailable: {html.escape(template['unavailable_reason'])}"
    )
    pca_text = (
        f"linear CKA {pca['score_linear_cka']:.4f}; distance-rank correlation "
        f"{pca['score_distance_rank_correlation']:.4f}"
        if pca["available"]
        else f"unavailable: {html.escape(pca['unavailable_reason'])}"
    )
    cohort_text = ""
    if "pca_cohorts" in payload:
        cohort_items = "".join(
            f"<li>{html.escape(labels[key])}: {cohort['pca_subject_count']} PCA specimens "
            f"from {cohort['atlas_subject_count']} atlas specimens.</li>"
            for key, cohort in payload["pca_cohorts"].items()
        )
        cohort_text = f"<ul>{cohort_items}</ul>"
    metric_header = ""
    metric_note = ""
    if "metrics_match" in residuals:
        metric_header = "<th>Specimen metric</th>"
        metric_note = f"<p>{html.escape(residuals['metric_boundary'])}</p>"
    current = "unavailable_reason" in residuals
    if current:
        if template["available"]:
            template_text += f" ({html.escape(template['unit'])})"
        paired = residuals["paired"]
        if paired is None:
            status = f"Unavailable. {residuals['unavailable_reason']}"
        else:
            status = (
                f"Median first minus second {paired['median_first_minus_second']:.6g} "
                f"({paired['unit']}). First lower {paired['first_lower_count']}, "
                f"second lower {paired['second_lower_count']}, equal {paired['equal_count']}."
            )
        metric_note += f"<h2>Paired residuals</h2><p>{html.escape(status)}</p>"

    def metric_cell(measure: dict[str, Any]) -> str:
        if not metric_header:
            return ""
        description = measure["metric"]
        if current:
            description += f" · {measure['unit']}"
        if "attachment_type" in measure:
            description += (
                f", {measure['attachment_type']} kernel width "
                f"{measure['attachment_kernel_width']} {measure['coordinate_unit']}"
            )
        return f"<td>{html.escape(description)}</td>"

    statistics_header = f"{metric_header}<th>Residual median</th><th>Residual p95</th>"
    rows = "".join(
        "<tr>"
        f"<td>{html.escape(label)}</td><td>{value['subject_count']}</td>"
        f"{metric_cell(value)}"
        f"<td>{html.escape(str(value['median']))}</td>"
        f"<td>{html.escape(str(value['p95']))}</td>"
        f"<td>{html.escape(str(payload['technical_status'][key]['optimizer_converged']))}</td>"
        "</tr>"
        for key, label, value in (
            ("first", labels["first"], residuals["first"]),
            ("second", labels["second"], residuals["second"]),
        )
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>DiffeoForge atlas comparison</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:1050px;margin:36px auto;padding:0 24px;
color:#103b3b;line-height:1.45}}.notice{{background:#e3f6ef;border-left:5px solid #13856f;
padding:14px 18px}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #ccd;
padding:9px;text-align:left}}th{{background:#eef5f4}}</style></head><body>
<h1>Direct atlas comparison</h1><p class="notice">{html.escape(SCIENTIFIC_BOUNDARY)}</p>
<table><thead><tr><th>Run</th><th>Subjects</th>{statistics_header}
<th>Optimizer converged</th></tr></thead><tbody>{rows}</tbody></table>{metric_note}
<h2>Estimated-template distance</h2><p>{template_text}</p>
<h2>Paired PCA stability</h2><p>{pca_text}</p>{cohort_text}</body></html>"""


def write_atlas_comparison(
    first_directory: Path | str,
    second_directory: Path | str,
    destination: Path | str,
    *,
    first_label: str = "first",
    second_label: str = "second",
    variance_target: float = 0.90,
    created_at: str | None = None,
) -> Path:
    """Atomically publish a no-winner quantitative atlas comparison."""

    timestamp = created_at or datetime.now(UTC).isoformat(timespec="seconds")
    first = _review(first_directory)
    second = _review(second_directory)
    payload = _comparison_payload(
        first,
        second,
        first_label=first_label,
        second_label=second_label,
        variance_target=variance_target,
        created_at=timestamp,
        version=ATLAS_COMPARISON_VERSION,
    )
    files = {
        ATLAS_COMPARISON_JSON: _canonical_json(payload),
        ATLAS_COMPARISON_HTML: _html_report(payload),
        ATLAS_COMPARISON_SUBJECTS: _subject_csv(first, second, payload),
    }
    target = Path(destination).expanduser().resolve()
    if target.exists():
        raise FileExistsError(f"Atlas comparison destination exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{target.name}.tmp-{uuid.uuid4().hex}"
    temporary.mkdir()
    try:
        for name, content in files.items():
            write_text_safely(temporary / name, content, overwrite=False)
        artifacts = [
            {
                "path": name,
                "bytes": len(content.encode("utf-8")),
                "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            }
            for name, content in sorted(files.items())
        ]
        manifest = {
            "artifact_version": ATLAS_COMPARISON_VERSION,
            "created_at": timestamp,
            "first_source": payload["sources"]["first"],
            "second_source": payload["sources"]["second"],
            "settings": {
                "first_label": first_label,
                "second_label": second_label,
                "variance_target": float(variance_target),
            },
            "artifacts": artifacts,
            "scientific_boundary": SCIENTIFIC_BOUNDARY,
        }
        manifest_path = temporary / ATLAS_COMPARISON_MANIFEST
        write_text_safely(manifest_path, _canonical_json(manifest), overwrite=False)
        write_text_safely(
            temporary / ATLAS_COMPARISON_SIDECAR,
            sha256_file(manifest_path) + "\n",
            overwrite=False,
        )
        verify_atlas_comparison(temporary)
        publish_directory_exclusive(temporary, target)
        verify_atlas_comparison(target)
        return target
    except Exception:
        if temporary.exists() and temporary.parent == target.parent:
            shutil.rmtree(temporary)
        raise


def verify_atlas_comparison(directory: Path | str) -> dict[str, Any]:
    """Reverify both source runs and exactly recompute comparison outputs."""

    root = Path(directory).expanduser().resolve()
    if not root.is_dir() or root.is_symlink():
        raise AtlasComparisonError(f"Atlas comparison is missing or symbolic: {root}")
    if any(path.is_symlink() or path.is_dir() for path in root.iterdir()):
        raise AtlasComparisonError("Atlas comparison contains a symbolic path or directory")
    manifest_path = root / ATLAS_COMPARISON_MANIFEST
    sidecar_path = root / ATLAS_COMPARISON_SIDECAR
    try:
        expected = sidecar_path.read_text(encoding="ascii").strip()
        manifest = load_strict_json_object(
            manifest_path.read_bytes(), manifest_path, label="Atlas comparison manifest"
        )
    except (ConfigurationError, OSError, UnicodeError) as error:
        raise AtlasComparisonError(f"Could not read atlas comparison manifest: {error}") from error
    if expected != sha256_file(manifest_path):
        raise AtlasComparisonError("Atlas comparison manifest SHA-256 differs")
    version = manifest.get("artifact_version")
    if version not in (*_ARCHIVED_VERSIONS, ATLAS_COMPARISON_VERSION):
        raise AtlasComparisonError("Atlas comparison version is unsupported")
    legacy = version == LEGACY_ATLAS_COMPARISON_VERSION
    settings = manifest["settings"]
    first = _review_recorded_source(manifest["first_source"], legacy=legacy)
    second = _review_recorded_source(manifest["second_source"], legacy=legacy)
    payload = _comparison_payload(
        first,
        second,
        first_label=settings["first_label"],
        second_label=settings["second_label"],
        variance_target=float(settings["variance_target"]),
        created_at=manifest["created_at"],
        version=version,
    )
    if payload["sources"]["first"] != manifest["first_source"] or payload["sources"][
        "second"
    ] != manifest["second_source"]:
        raise AtlasComparisonError("Atlas comparison source identity changed")
    files = {
        ATLAS_COMPARISON_JSON: _canonical_json(payload),
        ATLAS_COMPARISON_HTML: _html_report(payload),
        ATLAS_COMPARISON_SUBJECTS: _subject_csv(
            first, second, payload, archived_csv=root / ATLAS_COMPARISON_SUBJECTS
        ),
    }
    expected_records = [
        {
            "path": name,
            "bytes": len(content.encode("utf-8")),
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        }
        for name, content in sorted(files.items())
    ]
    if manifest["artifacts"] != expected_records:
        raise AtlasComparisonError(
            "Atlas comparison inventory differs from recomputation. "
            "For older PCA comparisons, generate new evidence in a separate directory."
        )
    expected_files = {
        ATLAS_COMPARISON_MANIFEST,
        ATLAS_COMPARISON_SIDECAR,
        *files,
    }
    if {path.name for path in root.iterdir()} != expected_files:
        raise AtlasComparisonError("Atlas comparison exact file inventory differs")
    for record in expected_records:
        path = root / record["path"]
        if (
            path.stat().st_size != record["bytes"]
            or sha256_file(path) != record["sha256"]
        ):
            raise AtlasComparisonError(f"Atlas comparison artifact changed: {path.name}")
    return payload
