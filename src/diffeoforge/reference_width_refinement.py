"""Axis-separated pilot refinement after a Validation Lab width boundary."""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

import yaml

from diffeoforge.atomic_io import write_text_safely
from diffeoforge.config import InputSummary, load_config, validate_input_paths, validate_schema
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_handoff import (
    direct_joint_source_path,
    direct_joint_start_enabled,
    learned_seed,
)
from diffeoforge.reference_calibration import (
    ReferenceCalibrationPlan,
    bind_axis_separated_width_refinement_plan,
    propose_axis_separated_width_refinement,
    reference_calibration_plan_from_provenance,
)
from diffeoforge.reference_calibration_study import (
    ReferenceCalibrationStudySnapshot,
    create_reference_calibration_study,
    load_reference_calibration_study,
)
from diffeoforge.reference_calibration_study import _verify_manifest as _verify_pilot_manifest
from diffeoforge.reference_pca import read_deformetrica_control_points
from diffeoforge.reference_sensitivity_assessment import (
    SENSITIVITY_ASSESSMENT_JSON,
    verify_reference_sensitivity_assessment,
)
from diffeoforge.reference_study_budget import verify_study_iteration_budget
from diffeoforge.reference_validation_study import (
    VALIDATION_EVENTS,
    VALIDATION_MANIFEST,
    ReferenceValidationStudySnapshot,
    _copy_bound,
    _safe_path,
    _verify_manifest,
    load_reference_validation_study,
)
from diffeoforge.runs import publish_directory_exclusive
from diffeoforge.strict_json import load_strict_json_object

WIDTH_REFINEMENT_VERSION = "0.1"
WIDTH_REFINEMENT_MANIFEST = "width-refinement.json"
WIDTH_REFINEMENT_DIGEST = "width-refinement.sha256"
_SENSITIVITY_COPY = "seed/history/sensitivity.json"
WIDTH_PARAMETERS = (
    "attachment_kernel_width",
    "deformation_kernel_width",
    "initial_control_point_spacing",
)


class ReferenceWidthRefinementError(RuntimeError):
    """Raised when a width-refinement pilot cannot be frozen safely."""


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


def _canonical_hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _calibration_plan(config: dict[str, Any]):
    try:
        provenance = config["project"]["parameter_provenance"]["recommendation"][
            "calibration_plan"
        ]
    except (KeyError, TypeError) as error:
        raise ReferenceWidthRefinementError(
            "Validation source config has no bound calibration plan"
        ) from error
    return reference_calibration_plan_from_provenance(provenance)


def _set_widths(
    config: dict[str, Any],
    *,
    values: dict[str, float],
    template_diagonal: float,
) -> None:
    config["model"]["attachment"]["kernel_width"] = values[
        "attachment_kernel_width"
    ]
    config["model"]["deformation"]["kernel_width"] = values[
        "deformation_kernel_width"
    ]
    config["model"]["deformation"]["initial_control_point_spacing"] = values[
        "initial_control_point_spacing"
    ]
    provenance = config["project"]["parameter_provenance"]
    for name, value in values.items():
        provenance["ratios"][name] = float(value) / template_diagonal
        provenance["sources"][name] = "absolute_override"


def default_reference_width_refinement_directory(
    validation_study_directory: Path | str,
) -> Path:
    """Return the deterministic sibling for the first local refinement pilot."""

    source = Path(validation_study_directory).expanduser().resolve()
    return source.parent / f"{source.name}-width-refinement-01"


def _validated_source(
    validation: ReferenceValidationStudySnapshot,
) -> tuple[dict[str, Any], InputSummary, Path, dict[str, str], Path]:
    """Resolve the frozen YAML from its original directory, including extensions."""
    directory = validation.study_directory
    manifest = _verify_manifest(directory)
    template = _safe_path(directory, manifest["inputs"]["template"]["copy"])
    # An extension's original_path identifies its parent's archival copy.
    while "extension_source" in manifest:
        directory = Path(manifest["extension_source"]["study_directory"]).resolve()
        manifest = _verify_manifest(directory)
    record = manifest["source_config"]
    source = Path(record["original_path"])
    saved = _safe_path(directory, record["copy"])
    if (
        not source.is_absolute()
        or not source.is_file()
        or sha256_file(source) != validation.plan.source_config_sha256
        or record["sha256"] != validation.plan.source_config_sha256
    ):
        raise ReferenceWidthRefinementError(
            "Original calibration configuration changed or is absent"
        )
    config = dict(load_config(saved))
    # Never re-seal whatever happens to occupy an external path today.
    # The validation manifest binds explicit files, the pilot binds learned ones.
    handoff = learned_seed(config)
    digests = {}
    deformation = config["model"]["deformation"]
    for key, digest_key in (
        ("initial_control_points", "control_points_sha256"),
        ("initial_momenta", "initial_momenta_sha256"),
    ):
        if not deformation.get(key):
            continue
        if handoff:
            digests[key] = handoff[digest_key]
        else:
            bound = manifest["inputs"].get("initialization", {}).get(key)
            if not bound:
                raise ReferenceWidthRefinementError(
                    "Unbound starting field. Prepare a new validation study first."
                )
            deformation[key] = str(_safe_path(directory, bound["copy"]))
            digests[key] = bound["sha256"]
    # A direct start must still match its linked YAML, completed pilot,
    # approval and exact ordered momenta before any paths or widths change.
    inputs = validate_input_paths(config, source)
    expected = {subject.filename: subject.sha256 for subject in validation.plan.subjects}
    if {path.name: sha256_file(path) for path in inputs.subjects} != expected:
        raise ReferenceWidthRefinementError("Source cohort differs from the validation study")
    if handoff and handoff.get("subject_sha256", expected) != expected:
        raise ReferenceWidthRefinementError("Seed cohort differs from the validation study")
    if not handoff and sha256_file(inputs.template) != validation.plan.template_sha256:
        raise ReferenceWidthRefinementError("Source template differs from the validation study")
    # validate_input_paths parses the control rows only when momenta are supplied.
    if inputs.initial_control_points is not None and inputs.initial_momenta is None:
        with inputs.initial_control_points.open(encoding="utf-8") as handle:
            count = sum(bool(line.strip()) for line in handle)
        read_deformetrica_control_points(inputs.initial_control_points, expected_count=count)
    return config, inputs, template, digests, source


def _write_checked_config(path: Path, config: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    validate_schema(config)
    write_text_safely(
        path, yaml.safe_dump(config, sort_keys=False, allow_unicode=True), overwrite=False,
    )
    validate_input_paths(load_config(path), path)


def _fresh_initialization(config: dict[str, Any]) -> None:
    """Keep the original decision and its learned fields out of new fits."""
    config["project"].pop("cold_individual_initialization", None)
    config["project"]["parameter_provenance"]["recommendation"].pop("calibration_result", None)
    for key in ("initial_control_points", "initial_momenta", "initial_momenta_subjects"):
        config["model"]["deformation"].pop(key, None)


def _freeze_seed(
    root: Path,
    seed: dict[str, Any],
    inputs: InputSummary,
    template: Path,
    validation: ReferenceValidationStudySnapshot,
    digests: dict[str, str],
    *,
    source: Path,
    refinement_plan: ReferenceCalibrationPlan,
) -> tuple[Path, Path, dict[str, str]]:
    """Preserve the full seed separately from the original-grid pilot."""
    directory = root / "seed"
    files = {}

    def stage(path: Path, relative: str, digest: str) -> str:
        destination = directory / relative
        _copy_bound(path, destination, digest)
        files[destination.relative_to(root).as_posix()] = digest
        return relative

    # Keep nested cohorts in their original discovery order for momentum rows.
    expected = {subject.filename: subject.sha256 for subject in validation.plan.subjects}
    for path in inputs.subjects:
        relative = path.relative_to(inputs.input_directory).as_posix()
        stage(path, f"subjects/{relative}", expected[path.name])
    original_template = stage(
        template, f"template/{template.name}", validation.plan.template_sha256,
    )
    seed["input"].update(directory="subjects", template=original_template)
    seed["output"]["directory"] = "./runs"
    handoff = learned_seed(seed)
    if handoff:
        seed["input"]["template"] = stage(
            inputs.template, "initial/template.vtk", handoff["template_sha256"],
        )
    deformation = seed["model"]["deformation"]
    for key, digest in digests.items():
        deformation[key] = stage(getattr(inputs, key), f"initial/{key}.txt", digest)
    if direct_joint_start_enabled(handoff):
        # A direct start is valid only beside the completed pilot that was
        # reviewed. Keep both original YAML files byte-for-byte as evidence.
        # The portable configuration must be usable without that pilot.
        receipt = handoff["direct_joint_start"]
        linked = direct_joint_source_path(source, receipt)
        validate_input_paths(load_config(linked), linked)
        stage(source, f"history/{source.name}", validation.plan.source_config_sha256)
        stage(linked, f"history/{linked.name}", receipt["source_config_sha256"])
        _fresh_initialization(seed)
        seed["input"]["template"] = original_template
    seed_path = directory / "atlas-width-refinement.yaml"
    _write_checked_config(seed_path, seed)
    files[seed_path.relative_to(root).as_posix()] = sha256_file(seed_path)

    # Validation Lab used the original cohort template. A fixed learned grid
    # would override the spacing sweep and full-cohort rows cannot initialize
    # a subset. Keep those bytes in the verified seed, outside the pilot.
    pilot = copy.deepcopy(seed)
    _fresh_initialization(pilot)
    _set_widths(
        pilot,
        values={name: refinement_plan.effective_values[name] for name in WIDTH_PARAMETERS},
        template_diagonal=float(validation.plan.template_diagonal),
    )
    pilot["project"]["parameter_provenance"]["recommendation"][
        "calibration_plan"
    ] = refinement_plan.provenance
    # The source copy in study/source/ has the same depth as seed/pilot/.
    pilot["input"].update(
        directory="../../seed/subjects", template=f"../../seed/{original_template}",
    )
    pilot_path = directory / "pilot" / "atlas.yaml"
    _write_checked_config(pilot_path, pilot)
    files[pilot_path.relative_to(root).as_posix()] = sha256_file(pilot_path)
    return seed_path, pilot_path, files


def _parent_identity(parent: ReferenceValidationStudySnapshot) -> dict[str, object]:
    directory = parent.study_directory
    return {
        "validation_study_directory": str(directory),
        "validation_study_id": parent.study_id,
        "validation_plan_fingerprint": parent.plan.fingerprint,
        "config_sha256": parent.plan.source_config_sha256,
        "validation_manifest_sha256": sha256_file(directory / VALIDATION_MANIFEST),
        "validation_events_sha256": sha256_file(directory / VALIDATION_EVENTS),
        "preferred_finalist_id": parent.assessment.recommended_finalist_id,
    }


def verify_width_proposal(
    parent: ReferenceValidationStudySnapshot,
    pilot: ReferenceCalibrationStudySnapshot,
    center: dict[str, float],
) -> str:
    """Bind the original, unmodified pilot plan to this exact completed Lab."""
    root = pilot.study_directory.parent
    path = root / WIDTH_REFINEMENT_MANIFEST
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    data = load_strict_json_object(raw, path, label="Width refinement")
    if (
        digest != (root / WIDTH_REFINEMENT_DIGEST).read_text(encoding="ascii").strip()
        or data.pop("fingerprint") != _canonical_hash(data)
        or data["version"] != WIDTH_REFINEMENT_VERSION
        or data["status"] != "planned_not_executed"
    ):
        raise ReferenceWidthRefinementError("Width refinement manifest failed verification")
    source = data["source"]
    identity = _parent_identity(parent)
    if any(source[key] != value for key, value in identity.items()):
        raise ReferenceWidthRefinementError("Width refinement belongs to another Validation Lab")
    manifest = _verify_pilot_manifest(pilot.study_directory)
    execution = data["execution"]
    files = manifest["portable_inputs"]
    if (
        pilot.study_directory != root / "study" or execution["study_directory"] != "study"
        or execution["study_id"] != pilot.study_id
        or execution["plan_fingerprint"] != pilot.plan.fingerprint
        or execution["pilot_max_iterations"] != manifest["pilot_max_iterations"]
        or execution["pilot_subject_count"] != pilot.plan.pilot_subject_count
        or execution["files"] != files
        or execution["pilot_config"] != "seed/pilot/atlas.yaml"
        or execution["pilot_config_sha256"] != files["seed/pilot/atlas.yaml"]
        or files["seed/pilot/atlas.yaml"] != manifest["source_config"]["sha256"]
        or execution["seed_config"] != "seed/atlas-width-refinement.yaml"
        or execution["seed_config_sha256"] != files["seed/atlas-width-refinement.yaml"]
    ):
        raise ReferenceWidthRefinementError("Width refinement execution differs from its pilot")
    # New bundles seal the already verified assessment with the pilot. Older
    # bundles require the original assessment if no portable copy was saved.
    sensitivity = (
        root / _SENSITIVITY_COPY if _SENSITIVITY_COPY in files else
        Path(source["sensitivity_assessment_directory"]) / SENSITIVITY_ASSESSMENT_JSON
    )
    raw = sensitivity.read_bytes()
    fingerprint = hashlib.sha256(raw).hexdigest()
    evidence = load_strict_json_object(raw, sensitivity, label="Sensitivity assessment")
    boundary = evidence["search_boundary"]
    if (
        fingerprint != source["sensitivity_assessment_sha256"]
        or evidence["source"]["study_id"] != parent.study_id
        or evidence["source"]["validation_manifest_sha256"]
        != identity["validation_manifest_sha256"]
        or evidence["source"]["validation_events_sha256"] != identity["validation_events_sha256"]
        or boundary["recommended_finalist_id"] != identity["preferred_finalist_id"]
        or not set(WIDTH_PARAMETERS) <= {
            item["parameter"] for item in boundary["parameters"] if item["location"] == "minimum"
        }
    ):
        raise ReferenceWidthRefinementError("Width refinement sensitivity or boundary changed")
    saved = _verify_manifest(parent.study_directory)["source_config"]["copy"]
    plan = _calibration_plan(load_config(_safe_path(parent.study_directory, saved)))
    proposal = propose_axis_separated_width_refinement(
        plan, selected_values={name: center[name] for name in WIDTH_PARAMETERS},
        source_assessment_fingerprint=fingerprint,
    )
    if (
        data["proposal"] != proposal.as_manifest()
        or pilot.plan.provenance
        != bind_axis_separated_width_refinement_plan(plan, proposal).provenance
    ):
        raise ReferenceWidthRefinementError("Pilot differs from the seven proposed width fits")
    return digest


def create_reference_width_refinement_study(
    validation_study_directory: Path | str,
    sensitivity_assessment_directory: Path | str,
    destination: Path | str,
    *,
    pilot_max_iterations: int = 150,
) -> ReferenceCalibrationStudySnapshot:
    """Freeze a seven-candidate local width pilot without starting a process."""

    validation = load_reference_validation_study(validation_study_directory)
    if validation.status != "completed" or validation.assessment is None:
        raise ReferenceWidthRefinementError(
            "Width refinement requires a completed Validation Lab study"
        )
    sensitivity = verify_reference_sensitivity_assessment(
        sensitivity_assessment_directory
    )
    report = sensitivity.manifest
    source = report["source"]
    if Path(str(source["validation_study_directory"])).resolve() != (
        validation.study_directory
    ):
        raise ReferenceWidthRefinementError(
            "Sensitivity assessment belongs to another Validation Lab study"
        )
    boundary = report["search_boundary"]
    if boundary.get("at_tested_boundary") is not True:
        raise ReferenceWidthRefinementError(
            "Sensitivity assessment does not report a width search boundary"
        )
    selected_id = boundary.get("recommended_finalist_id")
    if (
        not isinstance(selected_id, str)
        or selected_id != validation.assessment.recommended_finalist_id
    ):
        raise ReferenceWidthRefinementError(
            "Sensitivity and Validation Lab preferred finalists differ"
        )
    boundary_by_name = {
        str(item["parameter"]): str(item["location"])
        for item in boundary.get("parameters", [])
    }
    invalid_boundaries = {
        name: boundary_by_name.get(name)
        for name in WIDTH_PARAMETERS
        if boundary_by_name.get(name) != "minimum"
    }
    if invalid_boundaries:
        raise ReferenceWidthRefinementError(
            "This refinement path requires all three widths at the tested minimum: "
            + ", ".join(
                f"{name}={location or 'missing'}"
                for name, location in invalid_boundaries.items()
            )
        )
    finalist = next(
        (item for item in validation.plan.finalists if item.finalist_id == selected_id),
        None,
    )
    if finalist is None:
        raise ReferenceWidthRefinementError("Preferred Validation Lab finalist is absent")
    center = {name: float(finalist.values[name]) for name in WIDTH_PARAMETERS}

    validation.require_executable_design()
    config, inputs, template, digests, source_path = _validated_source(validation)
    plan = _calibration_plan(config)
    sensitivity_fingerprint = sha256_file(
        sensitivity.artifact_directory / SENSITIVITY_ASSESSMENT_JSON
    )
    proposal = propose_axis_separated_width_refinement(
        plan,
        selected_values=center,
        source_assessment_fingerprint=sensitivity_fingerprint,
    )
    refinement_plan = bind_axis_separated_width_refinement_plan(plan, proposal)
    original = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
    history = {
        "study_id": original["study_id"],
        "decision_event_hash": original["decision_event_hash"],
        "selected_values": original["selected_values"],
        "validation_study_id": validation.study_id,
        "preferred_finalist_id": selected_id,
        "source_config_sha256": validation.plan.source_config_sha256,
    }

    seed = copy.deepcopy(config)
    seed["project"]["name"] = f"{config['project']['name']} width refinement"
    target = Path(destination).expanduser().resolve()
    if target.exists():
        raise FileExistsError(f"Width-refinement destination exists: {target}")
    if (
        isinstance(pilot_max_iterations, bool)
        or not isinstance(pilot_max_iterations, int)
        or pilot_max_iterations < 1
    ):
        raise ReferenceWidthRefinementError(
            "pilot_max_iterations must be a positive integer"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".width-") as work:
        root = Path(work)
        seed_path, pilot_path, files = _freeze_seed(
            root, seed, inputs, template, validation, digests,
            source=source_path, refinement_plan=refinement_plan,
        )
        _copy_bound(
            sensitivity.artifact_directory / SENSITIVITY_ASSESSMENT_JSON,
            root / _SENSITIVITY_COPY, sensitivity_fingerprint,
        )
        files[_SENSITIVITY_COPY] = sensitivity_fingerprint
        snapshot = create_reference_calibration_study(
            pilot_path,
            root / "study",
            pilot_max_iterations=pilot_max_iterations,
            portable_inputs=files,
            width_refinement_history=history,
        )
        for candidate in snapshot.candidates:
            config = load_config(candidate.config_path)
            verify_study_iteration_budget(config, pilot_max_iterations)
            validate_input_paths(config, candidate.config_path)
        manifest = {
            "version": WIDTH_REFINEMENT_VERSION,
            "status": "planned_not_executed",
            "proposal": proposal.as_manifest(),
            "history": history,
            "source": {
                **_parent_identity(validation),
                "sensitivity_assessment_directory": str(
                    sensitivity.artifact_directory
                ),
                "sensitivity_assessment_sha256": sensitivity_fingerprint,
            },
            "execution": {
                "study_directory": "study",
                "study_id": snapshot.study_id,
                "plan_fingerprint": snapshot.plan.fingerprint,
                "pilot_subject_count": snapshot.plan.pilot_subject_count,
                "pilot_max_iterations": pilot_max_iterations,
                "seed_config": "seed/atlas-width-refinement.yaml",
                "seed_config_sha256": sha256_file(seed_path),
                "pilot_config": pilot_path.relative_to(root).as_posix(),
                "pilot_config_sha256": sha256_file(pilot_path),
                "files": files,
                "initialization": (
                    "Original validation template, a fresh grid for each spacing and zero "
                    "initial momenta. The full-cohort seed is retained separately."
                ),
            },
            "decision_scope": (
                "Axis-separated numerical screening on the immutable calibration pilot. "
                "A retained candidate still requires full-training and heldout confirmation."
            ),
        }
        manifest["fingerprint"] = _canonical_hash(manifest)
        manifest_path = root / WIDTH_REFINEMENT_MANIFEST
        write_text_safely(manifest_path, _canonical_json(manifest), overwrite=False)
        write_text_safely(
            root / WIDTH_REFINEMENT_DIGEST,
            sha256_file(manifest_path) + "\n",
            overwrite=False,
        )
        # A long preparation may outlive a change to an earlier staged file.
        # Recheck the sealed seed and candidate hashes before exposing either.
        load_reference_calibration_study(root / "study")
        publish_directory_exclusive(root, target)
    return load_reference_calibration_study(target / "study")

