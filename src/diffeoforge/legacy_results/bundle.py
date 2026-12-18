"""Verify archived bundle data without loading the retired compute engine."""

from __future__ import annotations

import csv
import json
import xml.etree.ElementTree as ET
from importlib.resources import files
from pathlib import Path

import jsonschema

from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import inspect_vtk, sha256_file
from diffeoforge.mesh_quality import MeshQualitySettings
from diffeoforge.mesh_quality_report import (
    build_mesh_quality_report,
    mesh_quality_csv_rows,
    mesh_quality_reports_match,
)

MANIFEST_NAME = "bundle-manifest.json"
MANIFEST_SIDECAR_NAME = "bundle-manifest.sha256"


class ModernBundleError(RuntimeError):
    """Raised when a modern result bundle cannot be created or verified safely."""


def _schema() -> dict:
    resource = files("diffeoforge.schema").joinpath("modern-atlas-bundle-v0.1.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def _validate_schema(manifest: dict) -> None:
    try:
        jsonschema.Draft202012Validator(_schema()).validate(manifest)
    except jsonschema.ValidationError as error:
        location = ".".join(str(part) for part in error.absolute_path) or "document"
        raise ModernBundleError(
            f"Modern bundle manifest schema validation failed at {location}: {error.message}"
        ) from error


def _resolve_artifact(root: Path, value: object) -> Path:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ModernBundleError("Bundle artifact paths must be non-empty POSIX-style strings")
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ModernBundleError(f"Bundle artifact path escapes the bundle: {value!r}")
    resolved = (root / relative).resolve()
    if resolved != root and root not in resolved.parents:
        raise ModernBundleError(f"Bundle artifact path escapes the bundle: {value!r}")
    return resolved


def _verify_static_svg(path: Path) -> ET.Element:
    try:
        document = ET.parse(path)
    except (OSError, ET.ParseError) as error:
        raise ModernBundleError(f"Invalid SVG artifact {path.name}: {error}") from error
    root = document.getroot()
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ModernBundleError(f"SVG artifact has an invalid root element: {path.name}")
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].lower() == "script":
            raise ModernBundleError(f"SVG artifact contains a script: {path.name}")
        if any(attribute.rsplit("}", 1)[-1].lower() == "href" for attribute in element.attrib):
            raise ModernBundleError(f"SVG artifact contains an external reference: {path.name}")
    return root


def _verify_score_svg(
    path: Path,
    *,
    axes: list[str],
    subject_labels: list[str],
) -> None:
    root = _verify_static_svg(path)
    expected_title = (
        "PCA subject scores: PC1 strip"
        if axes == ["PC1"]
        else f"PCA subject scores: {axes[0]} vs {axes[1]}"
    )
    title = root.find("{http://www.w3.org/2000/svg}title")
    if title is None or title.text != expected_title:
        raise ModernBundleError(f"PCA score SVG axes differ from the manifest: {path.name}")
    circles = [
        element for element in root.iter() if element.tag == "{http://www.w3.org/2000/svg}circle"
    ]
    observed_labels = [element.attrib.get("data-subject-label") for element in circles]
    if observed_labels != subject_labels:
        raise ModernBundleError(
            f"PCA score SVG subject order differs from the manifest: {path.name}"
        )
    text_values = [
        "".join(element.itertext())
        for element in root.iter()
        if element.tag == "{http://www.w3.org/2000/svg}text"
    ]
    if not all(any(value.startswith(f"{axis} (") for value in text_values) for axis in axes):
        raise ModernBundleError(f"PCA score SVG variance-labelled axes are incomplete: {path.name}")


def _verify_optimizer_svg(path: Path, history_path: Path, optimizer: dict) -> None:
    root = _verify_static_svg(path)
    title = root.find("{http://www.w3.org/2000/svg}title")
    if title is None or title.text != "Atlas optimizer convergence":
        raise ModernBundleError("Optimizer convergence SVG title differs")
    status_nodes = [
        element for element in root.iter() if "data-termination-reason" in element.attrib
    ]
    if len(status_nodes) != 1:
        raise ModernBundleError("Optimizer convergence SVG status metadata differs")
    status = status_nodes[0]
    expected_status = {
        "data-termination-reason": str(optimizer["termination_reason"]),
        "data-converged": str(bool(optimizer["converged"])).lower(),
        "data-cycles-completed": str(int(optimizer["cycles_completed"])),
        "data-max-cycles": str(int(optimizer["settings"]["max_cycles"])),
    }
    if any(status.attrib.get(key) != value for key, value in expected_status.items()):
        raise ModernBundleError("Optimizer convergence SVG status differs from the manifest")
    try:
        with history_path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, UnicodeError, csv.Error) as error:
        raise ModernBundleError(f"Optimizer history is not readable: {error}") from error
    points = [
        element for element in root.iter() if element.attrib.get("class") == "objective-point"
    ]
    if len(points) != len(rows):
        raise ModernBundleError("Optimizer convergence SVG history length differs")
    for index, (point, row) in enumerate(zip(points, rows, strict=True)):
        expected_block = row["block"] or "initial"
        if (
            point.attrib.get("data-history-index") != str(index)
            or point.attrib.get("data-cycle") != row["cycle"]
            or point.attrib.get("data-block") != expected_block
            or point.attrib.get("data-status") != row["status"]
        ):
            raise ModernBundleError("Optimizer convergence SVG decision identity differs")
        try:
            plotted_components = tuple(
                float(point.attrib[f"data-{name}"])
                for name in ("objective", "attachment", "regularity")
            )
            recorded_components = tuple(
                float(row[name]) for name in ("objective", "attachment", "regularity")
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ModernBundleError(
                "Optimizer convergence SVG objective-component metadata is invalid"
            ) from error
        if plotted_components != recorded_components:
            raise ModernBundleError(
                "Optimizer convergence SVG objective components differ from history"
            )
    if optimizer["settings"].get("reuse_cycle_boundary_gradient", False):
        work = optimizer["work"]
        accepted_edges = [
            before["cycle"] != after["cycle"]
            for before, after in zip(rows[1:], rows[2:], strict=False)
            if before["status"] == "accepted"
        ]
        boundary = work["reused_cycle_boundary_gradients"]
        within = work["reused_block_gradients"] - boundary
        if boundary > accepted_edges.count(True) or within > accepted_edges.count(False):
            raise ModernBundleError("Cycle-boundary gradient reuse differs from optimizer history")
    gradient_rows = [(index, row) for index, row in enumerate(rows) if row["gradient_norm"]]
    gradient_points = [
        element for element in root.iter() if element.attrib.get("class") == "gradient-point"
    ]
    if len(gradient_points) != len(gradient_rows):
        raise ModernBundleError("Optimizer convergence SVG gradient history length differs")
    for point, (index, row) in zip(gradient_points, gradient_rows, strict=True):
        try:
            plotted_norm = float(point.attrib["data-gradient-norm"])
            recorded_norm = float(row["gradient_norm"])
        except (KeyError, TypeError, ValueError) as error:
            raise ModernBundleError(
                "Optimizer convergence SVG gradient metadata is invalid"
            ) from error
        if point.attrib.get("data-history-index") != str(index) or plotted_norm != recorded_norm:
            raise ModernBundleError("Optimizer convergence SVG gradient differs from history")
    tolerance_nodes = [
        element for element in root.iter() if "data-gradient-tolerance" in element.attrib
    ]
    expected_tolerance = float(optimizer["settings"]["gradient_tolerance"])
    if expected_tolerance <= 0:
        if tolerance_nodes:
            raise ModernBundleError("Optimizer convergence SVG disabled tolerance differs")
        return
    try:
        plotted_tolerance = (
            float(tolerance_nodes[0].attrib["data-gradient-tolerance"])
            if len(tolerance_nodes) == 1
            else None
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ModernBundleError(
            "Optimizer convergence SVG gradient tolerance is invalid"
        ) from error
    if plotted_tolerance != expected_tolerance:
        raise ModernBundleError("Optimizer convergence SVG gradient tolerance differs")


def _gradient_reuse_work_is_consistent(
    work: dict, decisions: int, line_search_evaluations: int
) -> bool:
    """Check aggregate work for an unbatched run with gradient reuse."""

    paired = work["paired_gradient_evaluations"]
    retries = work["paired_gradient_fallbacks"]
    reused = work["reused_block_gradients"]
    candidates = work["candidate_gradient_evaluations"]
    block_starts = max(1, decisions) - reused
    base_gradients = block_starts + candidates
    return (
        0 <= reused < max(1, decisions)
        and reused + retries <= paired <= candidates <= line_search_evaluations
        and work["objective_evaluations"] == block_starts + line_search_evaluations + retries
        and base_gradients <= work["gradient_evaluations"] <= base_gradients + retries
    )


def verify_modern_atlas_bundle(directory: Path | str) -> dict:
    """Verify schema, sidecar, exact file inventory, hashes, sizes, and VTK geometry."""

    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise ModernBundleError(f"Modern atlas bundle directory does not exist: {root}")
    manifest_path = root / MANIFEST_NAME
    sidecar_path = root / MANIFEST_SIDECAR_NAME
    if not manifest_path.is_file() or not sidecar_path.is_file():
        raise ModernBundleError("Modern atlas bundle manifest or SHA-256 sidecar is missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ModernBundleError(
            f"Modern atlas bundle manifest is not valid JSON: {error}"
        ) from error
    if not isinstance(manifest, dict):
        raise ModernBundleError("Modern atlas bundle manifest must be a JSON object")
    _validate_schema(manifest)
    sidecar_parts = sidecar_path.read_text(encoding="ascii").strip().split()
    if len(sidecar_parts) != 2 or sidecar_parts[1] != MANIFEST_NAME:
        raise ModernBundleError("Modern atlas bundle manifest sidecar is malformed")
    if sidecar_parts[0] != sha256_file(manifest_path):
        raise ModernBundleError("Modern atlas bundle manifest SHA-256 does not match")

    expected_files = {MANIFEST_NAME, MANIFEST_SIDECAR_NAME}
    seen_paths: set[str] = set()
    for record in manifest["artifacts"]:
        relative_path = record["path"]
        if relative_path in seen_paths:
            raise ModernBundleError(f"Duplicate artifact path in manifest: {relative_path}")
        seen_paths.add(relative_path)
        expected_files.add(relative_path)
        artifact_path = _resolve_artifact(root, relative_path)
        if not artifact_path.is_file():
            raise ModernBundleError(f"Modern atlas bundle artifact is missing: {relative_path}")
        if artifact_path.stat().st_size != record["bytes"]:
            raise ModernBundleError(f"Modern atlas bundle artifact size differs: {relative_path}")
        if sha256_file(artifact_path) != record["sha256"]:
            raise ModernBundleError(
                f"Modern atlas bundle artifact SHA-256 differs: {relative_path}"
            )
    actual_files = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    if actual_files != expected_files:
        missing = sorted(expected_files - actual_files)
        extra = sorted(actual_files - expected_files)
        raise ModernBundleError(
            f"Modern atlas bundle file inventory differs: missing={missing}, extra={extra}"
        )

    optimizer_record = manifest["optimizer"]
    if optimizer_record["settings"].get("reuse_next_block_gradient", False):
        settings = optimizer_record["settings"]
        engine = manifest["engine"]
        blocks = settings["block_order"]
        cycles = optimizer_record["cycles_completed"]
        decisions = cycles * len(blocks)
        failed_block = optimizer_record["failed_block"]
        if failed_block is not None:
            if failed_block not in blocks:
                raise ModernBundleError("Failed optimizer block differs from its schedule")
            decisions += blocks.index(failed_block) + 1
        if (
            engine.get("device") != "cpu"
            or engine.get("pairwise_evaluation", {}).get("varifold_backward") != "analytical"
            or manifest["model"]["attachment_type"] != "varifold"
            or settings.get("line_search_condition", "armijo") != "armijo"
            or settings.get("subject_batch_size") is not None
            or len(blocks) < 2
            or settings.get("momenta_updates_per_cycle", 1) != 1
            or not _gradient_reuse_work_is_consistent(
                optimizer_record["work"],
                decisions,
                optimizer_record["total_line_search_evaluations"],
            )
        ):
            raise ModernBundleError("Invalid next-block gradient reuse evidence")
        if settings.get("reuse_cycle_boundary_gradient", False):
            work = optimizer_record["work"]
            boundary = work["reused_cycle_boundary_gradients"]
            within = work["reused_block_gradients"] - boundary
            started_cycles = cycles + int(failed_block is not None)
            failed = optimizer_record["termination_reason"] == "line_search_failed"
            if (
                (failed_block is not None) != failed
                or not 0 <= boundary <= max(0, started_cycles - 1)
                or not 0 <= within <= decisions - started_cycles
            ):
                raise ModernBundleError("Invalid cycle-boundary gradient reuse evidence")
    convergence_plot_value = optimizer_record.get("convergence_plot_path")
    if convergence_plot_value is not None:
        _verify_optimizer_svg(
            _resolve_artifact(root, convergence_plot_value),
            _resolve_artifact(root, optimizer_record["history_path"]),
            optimizer_record,
        )

    deformation_record = manifest["pca"]["deformations"]
    definition_path = _resolve_artifact(root, deformation_record["definition_path"])
    try:
        definition = json.loads(definition_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ModernBundleError(f"Invalid PCA deformation definition: {error}") from error
    expected_definition = {
        key: value for key, value in deformation_record.items() if key != "definition_path"
    }
    if definition != expected_definition:
        raise ModernBundleError("PCA deformation definition differs from the bundle manifest")

    vtk_paths = [
        manifest["template"]["path"],
        *(record["reconstruction_path"] for record in manifest["subjects"]),
        deformation_record["mean_path"],
        *(
            path
            for component in deformation_record["components"]
            for path in (component["minus_path"], component["plus_path"])
        ),
    ]
    for relative_path in vtk_paths:
        vtk_path = _resolve_artifact(root, relative_path)
        try:
            metadata = inspect_vtk(vtk_path)
        except ConfigurationError as error:
            raise ModernBundleError(f"Invalid VTK artifact {vtk_path.name}: {error}") from error
        if metadata.points != manifest["template"]["points"]:
            raise ModernBundleError(f"VTK point count differs from manifest: {vtk_path.name}")
        if metadata.cells != manifest["template"]["triangles"]:
            raise ModernBundleError(f"VTK triangle count differs from manifest: {vtk_path.name}")
    quality_record = manifest["quality"]
    quality_path = _resolve_artifact(root, quality_record["report_path"])
    try:
        quality_report = json.loads(quality_path.read_text(encoding="utf-8"))
        quality_settings = MeshQualitySettings.from_mapping(quality_record["settings"])
        quality_descriptors = [
            {
                "label": "estimated template",
                "role": "template",
                "stage": "estimated",
                "path": str(_resolve_artifact(root, manifest["template"]["path"])),
            },
            *[
                {
                    "label": record["label"],
                    "role": "subject",
                    "stage": "reconstruction",
                    "path": str(_resolve_artifact(root, record["reconstruction_path"])),
                }
                for record in manifest["subjects"]
            ],
            {
                "label": "mean momenta",
                "role": "pca",
                "stage": "mean",
                "path": str(_resolve_artifact(root, deformation_record["mean_path"])),
            },
            *[
                {
                    "label": f"{component['label']} -",
                    "role": "pca",
                    "stage": "minus endpoint",
                    "path": str(_resolve_artifact(root, component["minus_path"])),
                }
                for component in deformation_record["components"]
            ],
            *[
                {
                    "label": f"{component['label']} +",
                    "role": "pca",
                    "stage": "plus endpoint",
                    "path": str(_resolve_artifact(root, component["plus_path"])),
                }
                for component in deformation_record["components"]
            ],
        ]
        reference_path = _resolve_artifact(root, manifest["template"]["path"])
        expected_quality = build_mesh_quality_report(
            root,
            quality_descriptors,
            quality_settings,
            reference_path=reference_path,
        )
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise ModernBundleError(f"Invalid mesh-quality evidence: {error}") from error
    if not mesh_quality_reports_match(quality_report, expected_quality):
        raise ModernBundleError("Mesh-quality JSON differs from recomputed geometry evidence")
    if quality_record["assessed_meshes"] != len(quality_report["meshes"]):
        raise ModernBundleError("Mesh-quality assessed mesh count differs")
    if quality_record["reference_path"] != quality_report["reference_path"]:
        raise ModernBundleError("Mesh-quality reference path differs")
    if quality_record["scientific_boundary"] != quality_report["scientific_boundary"]:
        raise ModernBundleError("Mesh-quality scientific boundary differs")
    quality_csv_path = _resolve_artifact(root, quality_record["csv_path"])
    try:
        with quality_csv_path.open(encoding="utf-8", newline="") as handle:
            quality_rows = list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error) as error:
        raise ModernBundleError(f"Invalid mesh-quality CSV: {error}") from error
    if quality_rows != mesh_quality_csv_rows(quality_report):
        raise ModernBundleError("Mesh-quality CSV differs from validated JSON evidence")
    plots = manifest["pca"]["plots"]
    subject_labels = [record["label"] for record in manifest["subjects"]]
    _verify_static_svg(_resolve_artifact(root, plots["scree_path"]))
    _verify_score_svg(
        _resolve_artifact(root, plots["scores_path"]),
        axes=plots["score_axes"],
        subject_labels=subject_labels,
    )
    if "scores_pc2_pc3_path" in plots:
        secondary_path = plots["scores_pc2_pc3_path"]
        secondary_axes = plots.get("scores_pc2_pc3_axes")
        unavailable_reason = plots.get("scores_pc2_pc3_unavailable_reason")
        if secondary_path is None:
            if secondary_axes is not None or not isinstance(unavailable_reason, str):
                raise ModernBundleError("Unavailable PC2-versus-PC3 plot metadata is inconsistent")
        else:
            if secondary_axes != ["PC2", "PC3"] or unavailable_reason is not None:
                raise ModernBundleError("PC2-versus-PC3 plot metadata is inconsistent")
            _verify_score_svg(
                _resolve_artifact(root, secondary_path),
                axes=secondary_axes,
                subject_labels=subject_labels,
            )
    return manifest
