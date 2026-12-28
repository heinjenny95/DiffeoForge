"""Cross-check independently verified studies against the atlas they may support."""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from diffeoforge.config import load_config
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_holdout_study import (
    HOLDOUT_MANIFEST,
    ReferenceHoldoutStudySnapshot,
    _trained_model_artifacts,
)
from diffeoforge.reference_template_robustness import (
    TEMPLATE_ROBUSTNESS_MANIFEST,
    ReferenceTemplateRobustnessSnapshot,
    TemplateRobustnessRunState,
)
from diffeoforge.reference_validation import _parameter_values
from diffeoforge.reference_validation_study import (
    VALIDATION_MANIFEST,
    ReferenceValidationStudySnapshot,
    ValidationStudyRunState,
)
from diffeoforge.runs import _read_manifest

Manifest = Mapping[str, Any]


class ScientificReportError(RuntimeError):
    """Raised when source evidence is missing, inconsistent, or unsafe."""


def _subject_hashes(records: list[Manifest]) -> dict[str, str]:
    subjects = {r["filename"]: r["sha256"] for r in records}
    if not subjects or len(subjects) != len(records):
        raise ScientificReportError("Study subject identities are missing or duplicated")
    return subjects


def _check_inputs(
    run: Manifest, subjects: dict[str, str], template: str, units: str,
) -> None:
    protected = {r["path"]: r["sha256"] for r in run["protected_artifacts"]}
    observed = {}
    templates = []
    for record in run["inputs"]:
        path = record["staged_path"]
        digest = record["geometry"]["sha256"]
        if protected.get(path) != digest:
            raise ScientificReportError("Atlas geometry differs from the protected input")
        if record["role"] == "subject":
            name = Path(path).name
            if name in observed:
                raise ScientificReportError("Duplicate atlas subject")
            observed[name] = digest
        elif record["role"] == "template":
            templates.append(digest)
    if observed != subjects:
        raise ScientificReportError("Study subject cohort or input geometry differs from the atlas")
    if templates != [template] or run["effective_config"]["input"]["units"] != units:
        raise ScientificReportError("Study template or coordinate units differ from the atlas")


def _study_run(
    state: TemplateRobustnessRunState | ValidationStudyRunState,
    subjects: dict[str, str],
    template: str,
    units: str,
) -> Manifest:
    if state.status != "completed" or state.run_directory is None or state.evidence is None:
        raise ScientificReportError("Missing completed study run evidence")
    run = _read_manifest(state.run_directory)
    if isinstance(state, ValidationStudyRunState) and (
        state.evidence.run_id != state.run_id
        or state.evidence.cohort_id != state.cohort_id
        or state.evidence.finalist_id != state.finalist_id
    ):
        raise ScientificReportError("Study evidence belongs to another run, cohort or finalist")
    if (run["run_id"] != state.run_directory.name
            or run["source_config"]["sha256"] != sha256_file(state.config_path)):
        raise ScientificReportError("Study run does not match the frozen configuration")
    _check_inputs(run, subjects, template, units)
    return run


def _model(config: Manifest, *, varying_parameters: bool = False) -> dict[str, Any]:
    model = deepcopy(config["model"])
    deformation = model["deformation"]
    for key in ("initial_momenta", "initial_control_points"):
        deformation.pop(key, None)  # Staged paths differ. Compare the actual files separately.
    if varying_parameters:
        model["attachment"].pop("kernel_width")
        model.pop("noise_std")
        for key in ("kernel_width", "initial_control_point_spacing", "timepoints",
                    "initial_momenta_subjects"):
            deformation.pop(key, None)
    return model


def _seeds(run: Manifest) -> dict[str, str]:
    result = {}
    for record in run["protected_artifacts"]:
        directory = Path(record["path"]).parent.as_posix()
        if directory in {"input/control-points", "input/momenta"}:
            if directory in result:
                raise ScientificReportError("Ambiguous initial field in study run")
            result[directory] = record["sha256"]
    return result


def bind_template_study(
    atlas: Manifest, snapshot: ReferenceTemplateRobustnessSnapshot,
) -> str:
    path = snapshot.study_directory / TEMPLATE_ROBUSTNESS_MANIFEST
    study = json.loads(path.read_text(encoding="utf-8"))
    subjects = _subject_hashes(study["subjects"])
    arms = {arm["arm_id"]: arm for arm in study["arms"]}
    if (len({a["template_sha256"] for a in arms.values()}) < 2
            or len(arms) != len(snapshot.runs) or "baseline" not in arms):
        raise ScientificReportError("Template robustness needs distinct arms and a baseline")
    source = atlas["source_config"]["sha256"]
    template = arms["baseline"]["template_sha256"]
    if source != study["source_config"]["sha256"]:
        # A report about an actual experimental arm can use its own starting template.
        matching = [a for a in arms.values() if a["config_sha256"] == source]
        if len(matching) != 1:
            raise ScientificReportError("Template study belongs to another atlas configuration")
        template = matching[0]["template_sha256"]
    config = atlas["effective_config"]
    units = config["input"]["units"]
    _check_inputs(atlas, subjects, template, units)
    for state in snapshot.runs:
        arm = arms[state.arm_id]
        run = _study_run(state, subjects, arm["template_sha256"], units)
        if (state.evidence.run_id != state.arm_id
                or _model(run["effective_config"]) != _model(config)
                or _seeds(run) != _seeds(atlas)):
            raise ScientificReportError("Template study arm uses another model or initial field")
    return sha256_file(path)


def bind_validation_study(
    atlas: Manifest, snapshot: ReferenceValidationStudySnapshot,
) -> str:
    """Verify the shared pilot and the distinct full-cohort and training fits."""
    root = snapshot.study_directory
    path = root / VALIDATION_MANIFEST
    study = json.loads(path.read_text(encoding="utf-8"))
    plan = snapshot.plan
    subjects = {s.filename: s.sha256 for s in plan.subjects}
    if (study["source_config"]["sha256"] != plan.source_config_sha256
            or study["inputs"]["template"]["sha256"] != plan.template_sha256
            or _subject_hashes(study["inputs"]["subjects"]) != subjects
            or set(plan.training_subjects) | set(plan.heldout_subjects) != set(subjects)):
        raise ScientificReportError("Validation cohort or source differs from the frozen plan")
    config = atlas["effective_config"]
    source = load_config(root / study["source_config"]["copy"])
    calibration = config["project"]["parameter_provenance"]["recommendation"]
    pilot = calibration["calibration_result"]
    frozen = source["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
    if (pilot["study_id"] != plan.calibration_study_id
            or pilot["plan_fingerprint"] != plan.calibration_plan_fingerprint
            or any(pilot[k] != frozen[k] for k in ("study_manifest_sha256", "decision_event_hash"))
            or _model(config, varying_parameters=True) != _model(source, varying_parameters=True)):
        raise ScientificReportError("Validation study belongs to another pilot or atlas model")
    template = plan.template_sha256
    seed = pilot.get("full_cohort_initialization")
    if seed:
        # The validation protocol intentionally fits from the original pilot template.
        if (calibration["calibration_plan"]["template_sha256"] != template
                or seed != frozen.get("full_cohort_initialization")):
            raise ScientificReportError("Validation pilot initialization differs from the atlas")
        template = seed["template_sha256"]
        expected_seeds = {"input/control-points": seed["control_points_sha256"]}
        if "initial_momenta_sha256" in seed:
            expected_seeds["input/momenta"] = seed["initial_momenta_sha256"]
        if _seeds(atlas) != expected_seeds:
            raise ScientificReportError("Atlas initial field differs from the frozen pilot")
    specs = {spec.run_id: spec for spec in plan.run_specs}
    finalists = {f.finalist_id: f.values for f in plan.finalists}
    if {r.run_id for r in snapshot.runs} != set(specs) or len(snapshot.runs) != len(specs):
        raise ScientificReportError("Validation run identities differ from the frozen plan")
    expected = subjects
    for state in snapshot.runs:
        spec = specs[state.run_id]
        cohort = {name: subjects[name] for name in spec.subject_filenames}
        if (spec.finalist_id != state.finalist_id or spec.cohort_id != state.cohort_id
                or not cohort.keys() <= set(plan.training_subjects)):
            raise ScientificReportError("Validation run uses an undeclared cohort or finalist")
        run = _study_run(state, cohort, plan.template_sha256, plan.coordinate_unit)
        if (_seeds(run) != ({} if seed else _seeds(atlas))
                or _parameter_values(run["effective_config"]) != finalists[state.finalist_id]
                or _model(run["effective_config"], varying_parameters=True)
                != _model(config, varying_parameters=True)):
            raise ScientificReportError("Validation run differs from its declared model")
        if state.cohort_id == "training-confirmation" and run == atlas:
            expected = cohort
    _check_inputs(atlas, expected, template, plan.coordinate_unit)
    return sha256_file(path)


def bind_holdout_study(
    snapshot: ReferenceHoldoutStudySnapshot, parent: ReferenceValidationStudySnapshot,
) -> str:
    path = snapshot.study_directory / HOLDOUT_MANIFEST
    study = json.loads(path.read_text(encoding="utf-8"))
    plan = parent.plan
    subjects = {s.filename: s.sha256 for s in plan.subjects if s.role == "heldout"}
    if (snapshot.parent_study_id != parent.study_id
            or study["parent"]["plan_fingerprint"] != plan.fingerprint
            or snapshot.heldout_subjects != plan.heldout_subjects
            or _subject_hashes(study["subjects"]) != subjects
            or set(subjects) != set(plan.heldout_subjects)
            or study["finalists"] != [f.as_manifest() for f in plan.finalists]
            or study["parent"]["training_status"] != parent.assessment.status
            or study["parent"]["training_preferred_finalist_id"]
            != parent.assessment.recommended_finalist_id):
        raise ScientificReportError("Holdout differs from its parent study or reserved cohort")
    if snapshot.assessment.status == "confirmed_on_holdout" and (
        parent.assessment.status != "robust_within_search_space"
        or parent.assessment.recommended_finalist_id is None
        or snapshot.assessment.preferred_finalist_id != parent.assessment.recommended_finalist_id
        or snapshot.assessment.agrees_with_training_preference is not True
    ):
        raise ScientificReportError("Holdout confirmation lacks a matching robust preference")
    training = {r.finalist_id: r for r in parent.runs if r.cohort_id == "training-confirmation"}
    models = {m["finalist_id"]: m for m in study["trained_models"]}
    if (set(models) != set(training) or {r.finalist_id for r in snapshot.runs} != set(training)
            or len(snapshot.runs) != len(training)):
        raise ScientificReportError("Holdout does not cover the parent training models")
    for state in snapshot.runs:
        original = training[state.finalist_id]
        model = models[state.finalist_id]
        if (model["training_run_id"] != original.run_id
                or Path(model["training_run_directory"]).resolve() != original.run_directory):
            raise ScientificReportError("Holdout trained model belongs to another parent run")
        _, template, _, controls, _, _ = _trained_model_artifacts(original.run_directory)
        run = _study_run(state, subjects, template, plan.coordinate_unit)
        config = run["effective_config"]
        if (model["template"]["sha256"] != template or model["control_points"]["sha256"] != controls
                or _seeds(run) != {"input/control-points": controls}
                or not config["optimization"]["freeze_template"]
                or not config["optimization"]["freeze_control_points"]
                or _model(config) != _model(load_config(original.config_path))):
            raise ScientificReportError("Holdout model differs from its fixed training basis")
    return sha256_file(path)
