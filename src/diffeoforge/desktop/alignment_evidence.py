"""Verify the stored landmark alignment before opening or reviewing a desktop project."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from diffeoforge.config import ConfigurationError, InputSummary
from diffeoforge.mesh import sha256_file
from diffeoforge.mesh_scaling_contract import scaling_mode_label


@dataclass(frozen=True)
class AlignmentEvidence:
    path: Path
    data: dict[str, Any]
    scaling_label: str


def _verify_fingerprint(evidence: dict[str, Any]) -> None:
    """Reconstruct the preview identity from the recorded sources and settings."""
    from diffeoforge.preprocessing import REFLECTION_WINDING, alignment_fingerprint

    if evidence["landmark_source_sha256"] != evidence["landmark_copy_sha256"]:
        raise ValueError("landmark source and copy differ")
    sources = [
        {
            "source_filename": record["source_filename"],
            "source_sha256": record["source_sha256"],
            "source_format": record["source_format"],
            "source_encoding": record["source_encoding"],
            "aligned_filename": record["filename"],
        }
        for record in evidence["meshes"]
    ]
    winding = evidence.get("reflection_winding")
    expected = alignment_fingerprint(
        landmark_sha256=evidence["landmark_source_sha256"],
        landmark_labels=evidence["landmark_labels"],
        meshes=sources,
        settings=evidence["settings"],
        reflection_winding=winding,
    )
    if expected != evidence["fingerprint"]:
        raise ValueError("alignment fingerprint does not match the recorded inputs and settings")
    if evidence["settings"]["allow_reflection"] and winding != REFLECTION_WINDING:
        import numpy as np

        for record in evidence["meshes"]:
            rotation = np.asarray(record["transform"]["rotation"], dtype=float)
            if rotation.shape != (3, 3) or not np.linalg.det(rotation) > 0:
                raise ValueError("recreate the reflected alignment to preserve surface normals")


def _verify_meshes(
    evidence: dict[str, Any], inputs: InputSummary, *,
    original_template: tuple[str, str] | None = None,
) -> None:
    version = evidence["preprocessing_version"]
    records = evidence["meshes"]
    directory = inputs.input_directory
    fingerprint = evidence["fingerprint"]
    template = (
        directory / original_template[0] if original_template is not None
        else inputs.cohort_template or inputs.template
    )
    cohort = (template, *inputs.subjects)
    root = directory if version == "0.1" else directory.parent
    if version in {"0.2", "0.3"} and (
        (root / "raw").is_symlink() or (root / "aligned-vtk").is_symlink()
    ):
        raise ValueError("alignment raw or aligned directory is a symbolic link")
    prefix = root.name.removeprefix("aligned-")
    if root.name.startswith("aligned-") and not fingerprint.startswith(prefix):
        raise ValueError("alignment directory does not match its fingerprint")
    if (
        not isinstance(records, list)
        or len(records) != len(cohort)
        or any(
            not isinstance(record, dict) or not isinstance(record.get("filename"), str)
            for record in records
        )
    ):
        raise ValueError("alignment evidence lists a different mesh cohort")
    # Converting suffixes to .vtk can change subject sort order. The first mesh
    # must still be the template, and every subject must be present exactly once.
    names = [record["filename"] for record in records]
    if (
        len(set(names)) != len(names)
        or names[0] != cohort[0].name
        or set(names[1:]) != {path.name for path in cohort[1:]}
    ):
        raise ValueError("alignment evidence lists a different mesh cohort")
    from diffeoforge.mesh_check_progress import checking

    by_name = {path.name: path for path in cohort}
    for record in checking(records, "Alignment", name=lambda row: row["filename"]):
        input_path = by_name[record["filename"]]
        aligned_path = (
            directory / record["filename"]
            if version == "0.1"
            else root / "aligned-vtk" / record["filename"]
        )
        if version in {"0.2", "0.3"} and record.get("aligned_path") != (
            f"aligned-vtk/{record['filename']}"
        ):
            raise ValueError("aligned mesh path does not match its canonical filename")
        if original_template is not None and input_path == template:
            # The learned template is independently checked by validate_input_paths.
            # Verify its predecessor against the frozen plan without requiring it
            # to remain on disk. All subjects and raw copies are still required.
            if (
                aligned_path != template or aligned_path.exists() or aligned_path.is_symlink()
                or record.get("aligned_sha256") != original_template[1]
            ):
                raise ValueError("original aligned template differs from pilot evidence")
        elif (
            aligned_path != input_path
            or not aligned_path.is_file()
            or aligned_path.is_symlink()
            or sha256_file(aligned_path) != record.get("aligned_sha256")
        ):
            raise ValueError(f"aligned mesh no longer matches: {aligned_path.name}")
        if version in {"0.2", "0.3"}:
            source_filename = record.get("source_filename")
            if (
                not isinstance(source_filename, str)
                or not source_filename
                or Path(source_filename).name != source_filename
                or record.get("raw_copy_path") != f"raw/{source_filename}"
            ):
                raise ValueError("raw mesh path or source filename is unsafe")
            raw_path = root / "raw" / source_filename
            if (
                not raw_path.is_file()
                or raw_path.is_symlink()
                or sha256_file(raw_path) != record.get("raw_copy_sha256")
                or record.get("raw_copy_sha256") != record.get("source_sha256")
            ):
                raise ValueError(
                    f"raw mesh copy no longer matches: {record.get('source_filename')}"
                )
    landmark_copy = root / "landmarks.csv"
    if (
        not landmark_copy.is_file()
        or landmark_copy.is_symlink()
        or sha256_file(landmark_copy) != evidence.get("landmark_copy_sha256")
    ):
        raise ValueError("landmark copy no longer matches its evidence")
    if not isinstance(evidence["landmark_labels"], list) or len(evidence["landmark_labels"]) < 3:
        raise ValueError("fewer than three landmark labels are recorded")


def _verify_settings(settings: dict[str, Any], version: str) -> str:
    scale = settings["scale_to_unit_centroid_size"]
    reflection = settings["allow_reflection"]
    tolerance = settings["tolerance"]
    max_iterations = settings["max_iterations"]
    if not isinstance(scale, bool) or not isinstance(reflection, bool):
        raise ValueError("invalid Procrustes boolean settings")
    if isinstance(tolerance, bool) or not math.isfinite(float(tolerance)) or float(tolerance) <= 0:
        raise ValueError("invalid Procrustes tolerance")
    if (
        isinstance(max_iterations, bool)
        or not isinstance(max_iterations, int)
        or max_iterations < 1
    ):
        raise ValueError("invalid Procrustes iteration limit")
    scaling_label = (
        scaling_mode_label(settings["scaling_mode"])
        if version == "0.3"
        else (
            "legacy landmark-centroid-size similarity scaling"
            if scale
            else "legacy size-preserving landmark GPA"
        )
    )
    target_size = float(settings.get("target_size", 1.0))
    if (
        isinstance(settings.get("target_size"), bool)
        or not math.isfinite(target_size)
        or target_size <= 0
    ):
        raise ValueError("invalid Procrustes target size")
    return scaling_label


def verified_procrustes_evidence(
    config_path: Path,
    config: Mapping[str, Any],
    inputs: InputSummary,
) -> AlignmentEvidence | None:
    """Require the declared evidence. Legacy projects can have an unbound local receipt."""
    directory = inputs.input_directory
    declaration = config.get("preprocessing", {}).get("procrustes")
    evidence_path = directory / "procrustes.json"
    if declaration is None:
        if not evidence_path.exists() and directory.name == "aligned-vtk":
            evidence_path = directory.parent / "procrustes.json"
        if not evidence_path.exists():
            return None
    try:
        if declaration is not None:
            relative = Path(declaration["evidence_file"])
            project = config_path.parent
            # A selected calibration inherits the project-relative path while its
            # full-cohort input directory is stored as an absolute path.
            if (
                Path(config["input"]["directory"]).is_absolute()
                and directory.name == "aligned-vtk"
                and directory.parent.parent.name == "preprocessing"
            ):
                project = directory.parent.parent.parent
            evidence_path = project / relative
            root = directory.parent if directory.name == "aligned-vtk" else directory
            if (
                relative.anchor
                or ".." in relative.parts
                or evidence_path != root / "procrustes.json"
            ):
                raise ValueError("configured evidence path does not match the input cohort")
        if evidence_path.is_symlink() or not evidence_path.is_file():
            raise ValueError("alignment evidence is missing or linked")
        content = evidence_path.read_bytes()
        if (
            declaration is not None
            and hashlib.sha256(content).hexdigest() != declaration["evidence_sha256"]
        ):
            raise ValueError("alignment evidence checksum differs from the configuration")
        evidence = json.loads(content)
        if not isinstance(evidence, dict) or not isinstance(evidence.get("settings"), dict):
            raise ValueError("invalid alignment report or settings")
        version = evidence.get("preprocessing_version")
        settings = evidence["settings"]
        fingerprint = evidence["fingerprint"]
        if version not in {"0.1", "0.2", "0.3"}:
            raise ValueError("unsupported preprocessing evidence version")
        if evidence.get("method") != "generalized_procrustes":
            raise ValueError("unexpected alignment method")
        if evidence.get("converged") is not True:
            raise ValueError("alignment is not recorded as converged")
        if not isinstance(fingerprint, str) or len(fingerprint) != 64:
            raise ValueError("invalid alignment fingerprint")
        if declaration is not None:
            if fingerprint != declaration["fingerprint"]:
                raise ValueError("alignment fingerprint differs from the configuration")
            for key in (
                "scale_to_unit_centroid_size",
                "scaling_mode",
                "target_size",
                "allow_reflection",
                "tolerance",
                "max_iterations",
            ):
                if settings[key] != declaration[key]:
                    raise ValueError(f"Procrustes {key} differs from the configuration")
        scaling_label = _verify_settings(settings, version)
        original_template = None
        if declaration is not None and inputs.cohort_template is None:
            from diffeoforge.reference_atlas_handoff import initialization, learned_seed

            if learned_seed(config) and initialization(config):
                plan = config["project"]["parameter_provenance"]["recommendation"][
                    "calibration_plan"
                ]
                original_template = (plan["template_filename"], plan["template_sha256"])
        _verify_meshes(evidence, inputs, original_template=original_template)
        if version == "0.3":
            if declaration is not None:
                _verify_fingerprint(evidence)
            sensitivity = evidence.get("scaling_sensitivity")
            sensitivity_path = directory.parent / "scaling-sensitivity.csv"
            if (
                not isinstance(sensitivity, dict)
                or not isinstance(sensitivity.get("modes"), list)
                or not isinstance(sensitivity.get("warnings"), list)
                or sensitivity.get("csv_path") != sensitivity_path.name
                or not sensitivity_path.is_file()
                or sensitivity_path.is_symlink()
                or sha256_file(sensitivity_path) != sensitivity.get("csv_sha256")
            ):
                raise ValueError("scaling-sensitivity evidence does not verify")
    except (KeyError, OSError, TypeError, ValueError, OverflowError) as error:
        raise ConfigurationError(
            f"Landmark-alignment evidence cannot be verified: {evidence_path}: {error}"
        ) from error
    return AlignmentEvidence(evidence_path, evidence, scaling_label)
