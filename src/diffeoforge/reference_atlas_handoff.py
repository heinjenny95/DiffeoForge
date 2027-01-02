"""Fixed-basis individual initialization and supervised atlas handoffs.

All fields initialize one subsequent joint atlas on the same learned basis.
They are never substituted into an existing PCA or treated as final atlas results.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
from pathlib import Path

import numpy as np
import yaml

from diffeoforge.config import ConfigurationError, load_config, validate_input_paths
from diffeoforge.mesh import inspect_vtk, sha256_file
from diffeoforge.reference_checkpoint_schedule import needs_adapter, new_run_config
from diffeoforge.reference_initial_fit_screen import NATIVE_SCREEN, REVIEW_PRIORITY
from diffeoforge.reference_initial_fit_screen import RECEIPT as INITIAL_SCREEN
from diffeoforge.reference_initial_fit_screen import VERSION as INITIAL_SCREEN_VERSION
from diffeoforge.reference_initialization_checkpoint import (
    NATIVE_GENERATIONS,
    PROGRESS,
    select_generation,
    verify_metadata,
)
from diffeoforge.strict_json import load_strict_json_object

METHOD = "preserved_pilot_momenta_fixed_basis_initialization"
REFINEMENT_METHOD = "preserved_atlas_momenta_fixed_basis_refinement"
ZERO_METHOD = "learned_pilot_template_and_controls_zero_full_cohort_momenta"
COLD_INDIVIDUAL_METHOD = "cold_individual_fixed_basis_initialization"
EARLY_CHECK = "early-atlas-check.json"
REVIEW = "early-atlas-review.json"
REVIEW_CHOICE = "early-atlas-review-choice.json"
DIRECT_JOINT_VERSION = "direct-joint-start-v1"
INITIALIZER_TRANSPORT = "keops-heun-2d-initializer-v1"
_INDIVIDUAL_FLOW_CALL = "local_model.exponential = _df_initializer['individual'](model.exponential)"
_DIRECT_JOINT_LIMITATION = (
    "The saved joint pilot fields initialize their ordered specimens. Other specimens "
    "start with zero momenta and are fitted directly in the shared optimization. "
    "This can change atlas fits and does not constitute full-cohort anatomical approval."
)
_SCREEN_KEYS = (
    "initial_fit_screen", "initial_fit_screen_binding", "early_review_choice",
    "early_review_choice_binding", "early_review_binding",
)


def early_review_enabled(plan):
    """Old protected contracts retain their explicit review stop until changed."""
    if cold_individual_start_enabled(plan):
        return False
    enabled = plan.get("early_review_enabled", True)
    if type(enabled) is not bool:
        raise ConfigurationError("Early atlas review must be an explicit boolean choice.")
    return enabled


def learned_seed(config):
    """Include older learned bases which have no individual initialization phase."""
    return (
        config.get("project", {}).get("parameter_provenance", {})
        .get("recommendation", {})
        .get("calibration_result", {})
        .get("full_cohort_initialization")
    )


def initialization(config):
    value = learned_seed(config)
    cold = config.get("project", {}).get("cold_individual_initialization")
    if cold is not None:
        if value:
            raise ConfigurationError("Cold individual fitting cannot reuse a pilot atlas handoff.")
        return cold
    return value if value and value.get("method") in {METHOD, REFINEMENT_METHOD} else None


def _supports_initializer_transport(config, plan):
    from diffeoforge.reference_production import active

    rt = config["runtime"]
    model = config["model"]
    return (
        plan["method"] == METHOD
        and not direct_joint_start_enabled(plan)
        and len(plan["pilot_indices"]) < len(plan["subject_labels"])
        and active(config)
        and rt.get("device") == "cuda"
        and rt.get("kernel_backend") == "keops"
        and rt.get("processes") == 1
        and rt.get("precision") == "float64"
        and config["optimization"]["method"] == "gradient_ascent"
        and model["deformation"].get("use_rk2")
        and model["attachment"]["type"] in ("current", "varifold")
        and "pilot_transport" not in config["project"]["parameter_provenance"]
    )


def _initializer_source():
    from diffeoforge.pilot_transport import accelerated_rk2_source

    return accelerated_rk2_source() + _SERIAL_FLOW


def _initializer_binding():
    return {
        "profile": INITIALIZER_TRANSPORT,
        "source_sha256": hashlib.sha256(_initializer_source().encode()).hexdigest(),
    }


def mark_initializer_transport(config):
    """Seal the individual transport only when writing a new pilot handoff."""
    plan = initialization(config)
    if plan and _supports_initializer_transport(config, plan):
        plan["initializer_transport"] = _initializer_binding()


def _verify_initializer_transport(config, plan):
    if "initializer_transport" in plan and (
        not _supports_initializer_transport(config, plan)
        or plan["initializer_transport"] != _initializer_binding()
    ):
        raise ConfigurationError("Incompatible individual atlas initializer transport.")


def verify_learned_seed(seed, template, controls, momenta):
    """Check the files against the declared basis, independent of cohort selection."""
    try:
        if (seed["method"] not in {ZERO_METHOD, METHOD, REFINEMENT_METHOD}
                or template.is_symlink() or sha256_file(template) != seed["template_sha256"]
                or controls is None or controls.is_symlink()
                or sha256_file(controls) != seed["control_points_sha256"]):
            raise ConfigurationError("Learned full-cohort seed no longer matches pilot evidence.")
        if seed["method"] == ZERO_METHOD:
            if momenta is not None:
                raise ConfigurationError("The learned pilot seed requires zero initial momenta.")
        elif (momenta is None or momenta.is_symlink()
              or sha256_file(momenta) != seed["initial_momenta_sha256"]):
            raise ConfigurationError("Preserved pilot initial momenta changed.")
    except OSError as error:
        raise ConfigurationError(f"Could not verify pilot seed: {error}") from error


def _verify_pilot_geometry(config, pilot_labels, subject_hashes):
    """Bind the momentum rows to the original full-resolution pilot meshes."""
    from diffeoforge.reference_calibration import verify_reference_calibration_plan_provenance

    recommendation = config["project"]["parameter_provenance"]["recommendation"]
    plan = recommendation.get("calibration_plan", {})
    verify_reference_calibration_plan_provenance(plan)
    selected = plan["selected_pilot_subjects"]
    expected = {item["filename"]: item["sha256"] for item in selected}
    if len(expected) != len(selected) or set(pilot_labels) != expected.keys():
        raise ConfigurationError("Momentum rows do not match the selected pilot subjects.")
    for name, digest in expected.items():
        if subject_hashes.get(name) != digest:
            raise ConfigurationError(f"Original pilot subject geometry changed: {name}")


def verify_preserved_subjects(config, seed, labels):
    """Keep the saved pilot rows attached to their original names and geometry."""
    indices = seed["pilot_indices"]
    if (labels != seed["subject_labels"]
            or any(type(i) is not int or i not in range(len(labels)) for i in indices)
            or [labels[index] for index in indices] != seed["pilot_subject_labels"]):
        raise ConfigurationError("Preserved pilot initial momenta or subject identities changed.")
    _verify_pilot_geometry(config, seed["pilot_subject_labels"], seed["subject_sha256"])


def cold_individual_start_enabled(plan):
    return bool(plan and plan.get("method") == COLD_INDIVIDUAL_METHOD)


def verify_cold_individual_start(config, inputs, plan):
    """Bind a fresh all-zero start to its supplied template, controls and cohort."""
    if (inputs.initial_momenta is not None or inputs.initial_control_points is None
            or plan["completed_initialization_indices"]
            or plan["individual_max_iterations"] != config["optimization"]["max_iterations"]):
        raise ConfigurationError(
            "Cold individual fitting requires explicit controls, zero starting momenta, "
            "a fresh start, and the same individual and joint iteration cap."
        )
    if (sha256_file(inputs.template) != plan["template_sha256"]
            or sha256_file(inputs.initial_control_points) != plan["control_points_sha256"]
            or [p.name for p in inputs.subjects] != plan["subject_labels"]
            or {p.name: sha256_file(p) for p in inputs.subjects} != plan["subject_sha256"]):
        raise ConfigurationError("Cold individual template, controls, or cohort binding changed.")


def configure_preserved_pilot(config, *, root, seed, config_directory):
    """Bind exactly ordered pilot rows to a new full-cohort initial field."""
    from diffeoforge.reference_pca import read_deformetrica_momenta
    from diffeoforge.reference_pca_deformations import _write_momenta

    if not needs_adapter(new_run_config(config)):
        raise ConfigurationError("Preserved pilot initialization requires compact checkpoints.")

    basis = root / seed["files"]["momenta"]["copy"]
    if sha256_file(basis) != seed["files"]["momenta"]["sha256"]:
        raise ConfigurationError("Pilot momentum seed changed.")
    fields = read_deformetrica_momenta(basis)
    for role in ("template", "control_points"):
        if sha256_file(root / seed["files"][role]["copy"]) != seed["files"][role]["sha256"]:
            raise ConfigurationError("Pilot template or control-point seed changed.")
    labels = seed["subject_labels"]
    if len(labels) != len(set(labels)) or fields.shape[0] != len(labels):
        raise ConfigurationError("Pilot momentum identities are inconsistent.")
    directory = Path(config["input"]["directory"])
    if not directory.is_absolute():
        directory = (config_directory / directory).resolve()
    original = config["project"]["parameter_provenance"]["recommendation"]["calibration_plan"][
        "template_filename"
    ]
    subjects = sorted(
        p.resolve()
        for p in directory.glob(config["input"]["subject_pattern"])
        if p.is_file() and p.suffix.lower() == ".vtk" and p.name != original
    )
    names = [p.name for p in subjects]
    if not set(labels) <= set(names) or len(names) != len(set(names)):
        raise ConfigurationError("Full-cohort names do not contain the exact pilot subjects.")
    subject_hashes = {p.name: sha256_file(p) for p in subjects}
    _verify_pilot_geometry(config, labels, subject_hashes)
    values = np.zeros((len(names), *fields.shape[1:]), dtype=np.float64)
    indices = []
    for row, name in enumerate(labels):
        index = names.index(name)
        values[index] = fields[row]
        indices.append(index)
    target = root / "full-cohort-momenta.txt"
    if target.exists():
        if not np.array_equal(read_deformetrica_momenta(target), values):
            raise ConfigurationError("Existing full-cohort momentum seed differs.")
    else:
        _write_momenta(target, values)
    deformation = config["model"]["deformation"]
    deformation.update(
        initial_momenta=os.path.relpath(target, config_directory).replace("\\", "/"),
        initial_momenta_subjects=names,
    )
    result = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
    result["full_cohort_initialization"] = {
        "method": METHOD,
        "source_run_directory": seed["source_run_directory"],
        "source_run_manifest_sha256": seed["source_manifest_sha256"],
        "template_sha256": seed["files"]["template"]["sha256"],
        "control_points_sha256": seed["files"]["control_points"]["sha256"],
        "pilot_momenta_sha256": seed["files"]["momenta"]["sha256"],
        "initial_momenta_sha256": sha256_file(target),
        "subject_labels": names,
        "subject_sha256": subject_hashes,
        "pilot_indices": indices,
        "pilot_subject_labels": labels,
        "individual_max_iterations": int(config["optimization"]["max_iterations"]),
        "early_review_iteration": 10,
        "early_review_enabled": False,
        "completed_initialization_indices": [],
        "early_review_approved": False,
        "limitation": "Pilot rows initialize the common joint model; each other specimen "
        "is fitted against that fixed template/control basis first. Initializer completion "
        "and early pilot review do not establish full-cohort anatomical acceptance.",
    }


def _saved_pilot_run(snapshot, expected_sha256):
    """Use the verified selection, never an old machine's absolute atlas path."""
    from diffeoforge.reference_adaptive_calibration import learned_seed_run
    from diffeoforge.reference_calibration_study import completed_pilot_refinement_view

    final = completed_pilot_refinement_view(snapshot.study_directory, restore_reviews=False)
    selected = snapshot.selected_candidate_ids[final.current_stage.stage_id]
    source = learned_seed_run(final, selected)
    if sha256_file(source / "manifest.json") != expected_sha256:
        raise ConfigurationError("Cannot locate the exact selected pilot momentum source.")
    return source


def upgrade_saved_pilot_config(config_path):
    """Create a linked configuration; never rewrite a completed pilot or run."""
    from diffeoforge.reference_calibration_study import (
        STUDY_MANIFEST,
        load_reference_calibration_study,
    )
    from diffeoforge.reference_pca import load_reference_momenta

    path = Path(config_path).resolve()
    config = load_config(path)
    plan = initialization(config)
    if cold_individual_start_enabled(plan):
        raise ConfigurationError("A cold individual fit has no saved pilot handoff to upgrade.")
    if plan:
        validate_input_paths(config, path)
        return path
    study = path.parent.parent
    snapshot = load_reference_calibration_study(study)
    if snapshot.final_config_path != path:
        raise ConfigurationError("Choose the completed pilot's bound atlas configuration.")
    old = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"][
        "full_cohort_initialization"
    ]
    source = _saved_pilot_run(snapshot, old["source_run_manifest_sha256"])
    inputs = load_reference_momenta(source)
    root = study / "selected-seed"
    seed = {
        "files": {
            role: {"copy": f"adaptive-seed/{role}{suffix}", "sha256": digest}
            for role, suffix, digest in (
                ("template", ".vtk", old["template_sha256"]),
                ("control_points", ".txt", old["control_points_sha256"]),
                ("momenta", ".txt", sha256_file(inputs.momenta_path)),
            )
        },
        "subject_labels": list(inputs.subject_labels),
        "source_run_directory": str(source),
        "source_manifest_sha256": old["source_run_manifest_sha256"],
    }
    upgraded = copy.deepcopy(config)
    configure_preserved_pilot(upgraded, root=root, seed=seed, config_directory=path.parent)
    upgraded["project"]["parameter_provenance"]["recommendation"]["calibration_result"][
        "handoff_upgrade"
    ] = {
        "source_config_sha256": sha256_file(path),
        "source_study_manifest_sha256": sha256_file(study / STUDY_MANIFEST),
    }
    target = path.with_name("atlas-pilot-preserved.yaml")
    from diffeoforge.initialization import _CONFIG_MARKER

    rendered = _CONFIG_MARKER + "\n" + yaml.safe_dump(upgraded, sort_keys=False, allow_unicode=True)
    if target.exists():
        if target.read_text(encoding="utf-8") != rendered:
            raise ConfigurationError("Existing upgraded pilot configuration differs.")
    else:
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(rendered)
    validate_input_paths(upgraded, target)
    return target


def direct_joint_start_enabled(plan):
    return bool(plan and plan.get("direct_joint_start"))


def direct_joint_source_path(path, receipt):
    name = receipt["source_config_filename"]
    if (
        not name.endswith(".yaml")
        or name in {".yaml", path.name}
        or any(ord(character) < 32 or character in '/\\:*?"<>|' for character in name)
    ):
        raise ConfigurationError("Direct joint start has an unsafe source configuration name.")
    linked = path.with_name(name)
    if linked.is_symlink() or not linked.is_file():
        raise ConfigurationError("Direct joint start requires its saved source configuration.")
    if sha256_file(linked) != receipt["source_config_sha256"]:
        raise ConfigurationError("Direct joint source configuration changed.")
    return linked


def _direct_joint_configuration(source, path):
    selected = copy.deepcopy(source)
    plan = initialization(selected)
    if (
        not plan or plan["method"] != METHOD or direct_joint_start_enabled(plan)
        or plan.get("completed_initialization_indices") or plan.get("early_review_approved")
        or any(key in plan for key in (
            "initial_fit_screen_binding", "early_review_binding", "early_review_choice_binding",
        ))
    ):
        raise ConfigurationError("Direct joint start requires an unused saved pilot handoff.")
    for key in _SCREEN_KEYS:
        plan.pop(key, None)
    plan.pop("initializer_transport", None)
    plan["early_review_enabled"] = False
    plan["limitation"] = _DIRECT_JOINT_LIMITATION
    plan["direct_joint_start"] = {
        "version": DIRECT_JOINT_VERSION,
        "source_config_filename": path.name,
        "source_config_sha256": sha256_file(path),
    }
    return selected


def choose_direct_joint_start(config_path, *, enabled):
    """Choose a linked direct start without changing the saved pilot or prior choices."""
    if type(enabled) is not bool:
        raise ConfigurationError("Direct joint start must be an explicit boolean choice.")
    path = Path(config_path).resolve()
    config = load_config(path)
    plan = initialization(config)
    if direct_joint_start_enabled(plan):
        validate_input_paths(config, path)
        return path if enabled else direct_joint_source_path(path, plan["direct_joint_start"])
    if not enabled:
        return path
    selected = _direct_joint_configuration(config, path)
    return _write_linked_atlas_config(
        selected, path.with_name(f"{path.stem}-direct-joint.yaml")
    )


def _initialization_contract(config):
    normalized = new_run_config(config)
    policy = normalized["project"].pop("atlas_stop", {})
    if "project_convergence_tolerance" in policy:
        from diffeoforge.reference_atlas_stop import NATIVE_PRESETS

        if normalized["optimization"]["convergence_tolerance"] not in NATIVE_PRESETS.values():
            raise ConfigurationError("The chosen joint optimizer tolerance is not an atlas preset.")
        normalized["optimization"]["convergence_tolerance"] = policy[
            "project_convergence_tolerance"]
    return normalized


def verify_direct_joint_start(config, config_path, inputs, plan):
    """Reverify this opt-in against the saved visual decision and immutable pilot bytes."""
    from diffeoforge.reference_calibration_study import (
        STUDY_MANIFEST,
        _load_events,
        load_reference_calibration_study,
    )
    from diffeoforge.reference_pca import load_reference_momenta, read_deformetrica_momenta

    path = Path(config_path).resolve()
    source = direct_joint_source_path(path, plan["direct_joint_start"])
    source_config = load_config(source)
    expected = _direct_joint_configuration(source_config, source)
    if _initialization_contract(expected) != _initialization_contract(config):
        raise ConfigurationError("Direct joint configuration differs from its saved pilot handoff.")

    study = source.parent.parent
    try:
        snapshot = load_reference_calibration_study(study)
    except (OSError, ValueError) as error:
        raise ConfigurationError(f"Direct joint pilot could not be verified: {error}") from error
    if snapshot.status != "completed" or snapshot.final_config_path is None:
        raise ConfigurationError("Direct joint start requires a completed pilot.")
    canonical = load_config(snapshot.final_config_path)
    source_recommendation = source_config["project"]["parameter_provenance"]["recommendation"]
    result = source_recommendation["calibration_result"]
    canonical_result = canonical["project"]["parameter_provenance"]["recommendation"][
        "calibration_result"
    ]
    if result["study_manifest_sha256"] != sha256_file(study / STUDY_MANIFEST):
        raise ConfigurationError("Direct joint start is linked to a different pilot study.")
    source_plan = initialization(source_config)
    canonical_plan = canonical_result.get("full_cohort_initialization", {})
    for key in ("source_run_manifest_sha256", "template_sha256", "control_points_sha256"):
        if source_plan[key] != canonical_plan.get(key):
            raise ConfigurationError("Direct joint start uses a different saved pilot basis.")
    normalized_source = copy.deepcopy(source_config)
    normalized_result = normalized_source["project"]["parameter_provenance"]["recommendation"][
        "calibration_result"
    ]
    normalized_result.pop("handoff_upgrade", None)
    normalized_result["full_cohort_initialization"] = canonical_plan
    if not initialization(canonical):
        for key in ("initial_momenta", "initial_momenta_subjects"):
            normalized_source["model"]["deformation"].pop(key, None)
    if _initialization_contract(normalized_source) != _initialization_contract(canonical):
        raise ConfigurationError("Direct joint start changes the completed pilot parameters.")
    if initialization(canonical) and plan["initial_momenta_sha256"] != canonical_plan[
        "initial_momenta_sha256"
    ]:
        raise ConfigurationError("Direct joint start uses a different full-cohort momentum seed.")
    stage_id = snapshot.plan.stages[-1].stage_id
    identifier = snapshot.selected_candidate_ids[stage_id]
    decision = next((
        event for event in _load_events(study)
        if event["event_hash"] == result["decision_event_hash"]
    ), {})
    if (
        decision.get("event") != "stage_selected"
        or decision.get("stage_id") != stage_id
        or decision.get("candidate_id") != identifier
        or decision.get("visual_approvals", {}).get(identifier) is not True
    ):
        raise ConfigurationError("Direct joint start requires the selected pilot's saved approval.")

    pilot = load_reference_momenta(plan["source_run_directory"])
    pilot_indices = plan["pilot_indices"]
    labels = plan["subject_labels"]
    if (
        pilot.source_hashes["manifest.json"] != plan["source_run_manifest_sha256"]
        or pilot.momenta_record["sha256"] != plan["pilot_momenta_sha256"]
        or tuple(plan["pilot_subject_labels"]) != pilot.subject_labels
        or any(index >= len(labels) for index in pilot_indices)
        or tuple(labels[index] for index in pilot_indices) != pilot.subject_labels
        or {subject.filename for subject in snapshot.plan.selected_pilot_subjects}
        != set(pilot.subject_labels)
    ):
        raise ConfigurationError("Direct joint pilot momentum source or specimen binding changed.")
    source_templates = [
        record for record in pilot.run_report.inventory
        if "__EstimatedParameters__Template_" in Path(record["path"]).name
        and Path(record["path"]).suffix.lower() == ".vtk"
    ]
    if (
        [record["sha256"] for record in source_templates] != [plan["template_sha256"]]
        or pilot.control_points_record["sha256"] != plan["control_points_sha256"]
        or sha256_file(inputs.template) != plan["template_sha256"]
        or inputs.initial_control_points is None
        or sha256_file(inputs.initial_control_points) != plan["control_points_sha256"]
        or {p.name: sha256_file(p) for p in inputs.subjects} != plan["subject_sha256"]
    ):
        raise ConfigurationError(
            "Direct joint start template, controls or full-cohort geometry changed."
        )
    momenta = read_deformetrica_momenta(inputs.initial_momenta)
    other = sorted(set(range(len(labels))) - set(pilot_indices))
    if (
        not np.array_equal(momenta[pilot_indices], pilot.momenta)
        or np.any(momenta[other] != 0)
    ):
        raise ConfigurationError(
            "Direct joint momenta must retain the saved pilot rows and zero other rows."
        )


def staged_direct_joint_source(receipt):
    return Path("config", "pilot-handoff", receipt["source_config_filename"])


def _pilot_model_parameters(config):
    # Preparation resolves file paths. Check the actual files by hash instead.
    model = copy.deepcopy(config["model"])
    for key in ("initial_control_points", "initial_momenta"):
        if key in model["deformation"]:
            model["deformation"][key] = True
    return model


def verify_individual_pilot_start(config, config_path, plan):
    """Keep linked setup choices on the pilot's recorded model and ordered fields."""
    from diffeoforge.reference_calibration_study import (
        STUDY_MANIFEST,
        _load_events,
        _verified_calibration_output,
    )

    if plan["method"] != METHOD:
        return
    _verify_initializer_transport(config, plan)
    result = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
    path = Path(config_path).resolve()
    root = path.parent.parent
    # Historical standalone starts without a final review record have no
    # associated study folder. Keep their existing seed/geometry checks.
    if not result.get("final_pilot_completion") and (
        path.parent.name != "selected" or not (root / STUDY_MANIFEST).is_file()
    ):
        return
    if (not (root / STUDY_MANIFEST).is_file()
            or sha256_file(root / STUDY_MANIFEST) != result["study_manifest_sha256"]):
        raise ConfigurationError("Open the saved atlas setup inside the completed pilot study.")
    completed = [event for event in _load_events(root) if event["event"] == "study_completed"]
    if not completed:
        raise ConfigurationError("The pilot has no recorded atlas setup.")
    saved = _verified_calibration_output(
        root, completed[-1], "final_config", "Final calibrated configuration",
    )
    canonical = load_config(saved)
    original = learned_seed(canonical)
    model = _pilot_model_parameters(config)
    # An explicit upgrade from a historical zero start adds the pilot rows.
    # Its original control basis and source still have to match.
    if original and original["method"] == ZERO_METHOD and result.get("handoff_upgrade"):
        model["deformation"].pop("initial_momenta", None)
        model["deformation"].pop("initial_momenta_subjects", None)
        identity = ("source_run_manifest_sha256", "control_points_sha256", "template_sha256")
    else:
        identity = (
            "method", "source_run_manifest_sha256", "template_sha256", "control_points_sha256",
            "pilot_momenta_sha256", "initial_momenta_sha256", "pilot_subject_labels",
            "pilot_indices", "subject_labels", "subject_sha256",
        )
    if (not original or any(original.get(key) != plan.get(key) for key in identity)
            or original.get("initializer_transport") != plan.get("initializer_transport")
            or model != _pilot_model_parameters(canonical)
            or any(config["optimization"].get(key) != canonical["optimization"].get(key)
                   for key in ("freeze_template", "freeze_control_points"))):
        raise ConfigurationError(
            "Atlas model or initial fields differ from the saved pilot handoff. "
            "Reopen the original atlas setup."
        )


def verify_prepared_learned_seed(run, manifest):
    """Reconcile the protected copies with the saved handoff, even on an offline resume."""
    config = manifest["effective_config"]
    seed = learned_seed(config)
    if not seed:
        return
    protected = {r["path"]: r["sha256"] for r in manifest["protected_artifacts"]}
    source = load_config(run / "config/source-config.yaml")
    saved = learned_seed(source)
    # A resume can change review state, but preserves these initialization records.
    if (protected.get("config/source-config.yaml") != manifest["source_config"]["sha256"]
            or _pilot_model_parameters(source) != _pilot_model_parameters(config)
            or not saved or any(saved.get(key) != seed.get(key) for key in (
                "method", "source_run_manifest_sha256", "template_sha256",
                "control_points_sha256", "initial_momenta_sha256", "pilot_momenta_sha256",
                "source_momenta_sha256", "pilot_indices", "pilot_subject_labels",
                "subject_labels", "subject_sha256", "initializer_transport",
            ))):
        raise ConfigurationError("Prepared model or seed differs from the saved handoff.")
    _verify_initializer_transport(config, seed)
    if "initializer_transport" in seed:
        path = run / "engine/sitecustomize.py"
        body = path.read_text(encoding="utf-8") if path.is_file() else ""
        if (body.count(_INDIVIDUAL_FLOW_CALL) != 1
                or f"exec({_initializer_source()!r}, _df_initializer)" not in body
                or protected.get("engine/sitecustomize.py") != sha256_file(path)):
            raise ConfigurationError("Prepared individual atlas initializer transport changed.")
    for prefix, digests in (
        ("input/template/", [seed["template_sha256"]]),
        ("input/control-points/", [seed["control_points_sha256"]]),
        ("input/momenta/", [] if seed["method"] == ZERO_METHOD
         else [seed["initial_momenta_sha256"]]),
    ):
        if [digest for path, digest in protected.items() if path.startswith(prefix)] != digests:
            raise ConfigurationError("Prepared pilot seed binding changed.")
    for item in manifest["inputs"]:
        if protected.get(item["staged_path"]) != item["geometry"]["sha256"]:
            raise ConfigurationError("Prepared pilot mesh differs from the inspected geometry.")
    if seed["method"] != ZERO_METHOD:
        subjects = [item for item in manifest["inputs"] if item["role"] == "subject"]
        labels = [Path(item["staged_path"]).name for item in subjects]
        verify_preserved_subjects(source, seed, labels)
        if (config["model"]["deformation"].get("initial_momenta_subjects") != labels
                or {Path(s["staged_path"]).name: s["geometry"]["sha256"] for s in subjects}
                != seed["subject_sha256"]):
            raise ConfigurationError("Prepared pilot cohort geometry or order changed.")


def verify_prepared_direct_joint_start(run, manifest):
    """Use the protected prepared copies without requiring the original pilot directory."""
    from diffeoforge.reference_atlas_stop import (
        GRADIENT_CONVERGENCE,
        MORPHOSPACE_STABILITY,
        independent,
        independent_policy,
    )
    from diffeoforge.reference_production import default_stop
    from diffeoforge.reference_quality_continuation import read_continuation_origin

    plan = initialization(manifest["effective_config"])
    if not direct_joint_start_enabled(plan):
        return
    receipt = plan["direct_joint_start"]
    protected = {r["path"]: r["sha256"] for r in manifest["protected_artifacts"]}
    source = staged_direct_joint_source(receipt)
    if protected.get(source.as_posix()) != receipt["source_config_sha256"]:
        raise ConfigurationError("Prepared direct joint start lost its source configuration.")
    expected = _direct_joint_configuration(load_config(run / source), run / source)
    prepared = new_run_config(load_config(run / "config/source-config.yaml"))
    saved = manifest["effective_config"]["project"].get("atlas_stop")
    implicit = "atlas_stop" not in prepared["project"]
    default_stop(prepared, len(plan["subject_labels"]), historical=not independent(saved))
    expected_stop = prepared["project"].get("atlas_stop")
    # Early v3 preparations pinned this exact default only in the manifest.
    # Never infer a different rule from the tolerance or override a source choice.
    prior_defaults = (
        independent_policy(GRADIENT_CONVERGENCE),
        independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=False),
    )
    if implicit and independent(expected_stop) and saved in prior_defaults:
        expected_stop = saved

    origin = read_continuation_origin(run, manifest)
    if origin is not None:
        expected_stop = origin["policy"]
    if (
        _initialization_contract(expected) != _initialization_contract(prepared)
        or initialization(expected) != plan
        or expected_stop != manifest["effective_config"]["project"].get("atlas_stop")
    ):
        raise ConfigurationError("Prepared direct joint start differs from its saved handoff.")
    inputs = {
        Path(r["staged_path"]).name: r["geometry"]["sha256"]
        for r in manifest["inputs"] if r["role"] == "subject"
    }
    if inputs != plan["subject_sha256"] or list(inputs) != plan["subject_labels"]:
        raise ConfigurationError("Prepared direct joint cohort geometry or order changed.")
    for prefix, digest in (
        ("input/template/", plan["template_sha256"]),
        ("input/control-points/", plan["control_points_sha256"]),
        ("input/momenta/", plan["initial_momenta_sha256"]),
    ):
        if [value for key, value in protected.items() if key.startswith(prefix)] != [digest]:
            raise ConfigurationError("Prepared direct joint seed binding changed.")


def verify_prepared_cold_individual_start(run, manifest):
    """Verify the sealed cohort from prepared files, independent of the source project."""
    config = manifest["effective_config"]
    plan = initialization(config)
    if not cold_individual_start_enabled(plan):
        return
    source = load_config(run / "config/source-config.yaml")
    fresh_plan = {**plan, "completed_initialization_indices": []}
    protected = {record["path"]: record["sha256"] for record in manifest["protected_artifacts"]}
    completed = plan["completed_initialization_indices"]
    if (protected.get("config/source-config.yaml") != manifest["source_config"]["sha256"]
            or initialization(source) != fresh_plan
            or source["optimization"]["max_iterations"] != plan["individual_max_iterations"]
            or (completed and "resume/resume.json" not in protected)
            or len(completed) != len(set(completed))
            or any(type(index) is not int or not 0 <= index < len(plan["subject_labels"])
                   for index in completed)):
        raise ConfigurationError("Prepared cold individual source or resume binding changed.")
    subjects = {
        Path(record["staged_path"]).name: protected.get(record["staged_path"])
        for record in manifest["inputs"] if record["role"] == "subject"
    }
    if list(subjects) != plan["subject_labels"] or subjects != plan["subject_sha256"]:
        raise ConfigurationError("Prepared cold individual cohort geometry or order changed.")
    for prefix, digests in (
        ("input/template/", [plan["template_sha256"]]),
        ("input/control-points/", [plan["control_points_sha256"]]),
        ("input/momenta/", []),
    ):
        if [digest for path, digest in protected.items() if path.startswith(prefix)] != digests:
            raise ConfigurationError("Prepared cold individual template or seed binding changed.")


def choose_early_review(config_path, *, enabled):
    """Save a linked launch choice without rewriting the completed pilot config."""
    if type(enabled) is not bool:
        raise ConfigurationError("Early atlas review must be an explicit boolean choice.")
    path = Path(config_path).resolve()
    config = load_config(path)
    plan = initialization(config)
    if not plan:
        raise ConfigurationError("This configuration has no preserved-pilot atlas handoff.")
    if cold_individual_start_enabled(plan) and enabled:
        raise ConfigurationError("Early pilot review is unavailable for a cold individual start.")
    if direct_joint_start_enabled(plan) and enabled:
        raise ConfigurationError("Early pilot review is unavailable for a direct joint start.")
    if early_review_enabled(plan) == enabled:
        return path
    plan["early_review_enabled"] = enabled
    plan["early_review_choice"] = {"source_config_sha256": sha256_file(path)}
    target = path.with_name(f"{path.stem}-early-review-{'on' if enabled else 'off'}.yaml")
    return _write_linked_atlas_config(config, target)


def choose_initial_fit_screen(config_path, *, enabled):
    """Record the starting-fit review choice for a new atlas in a linked configuration."""
    if type(enabled) is not bool:
        raise ConfigurationError("Starting-fit review must be an explicit boolean choice.")
    path = Path(config_path).resolve()
    config = load_config(path)
    plan = initialization(config)
    if not plan or plan["method"] != METHOD:
        if enabled:
            raise ConfigurationError("Starting-fit review requires a saved pilot atlas setup.")
        return path
    if direct_joint_start_enabled(plan) and enabled:
        raise ConfigurationError("Starting-fit review is unavailable for a direct joint start.")
    if bool(plan.get("initial_fit_screen")) == enabled:
        return path
    if plan.get("initial_fit_screen_binding"):
        raise ConfigurationError("The starting-fit review choice is already bound to a run.")
    if enabled:
        plan["initial_fit_screen"] = INITIAL_SCREEN_VERSION
    else:
        plan.pop("initial_fit_screen")
    suffix = "fit-screen" if enabled else "no-fit-screen"
    return _write_linked_atlas_config(config, path.with_name(f"{path.stem}-{suffix}.yaml"))


def _write_linked_atlas_config(config, target):
    from diffeoforge.atomic_io import write_text_safely
    from diffeoforge.initialization import _CONFIG_MARKER

    rendered = _CONFIG_MARKER + "\n" + yaml.safe_dump(config, sort_keys=False, allow_unicode=True)
    # Repeated changes to the review options append a suffix at each step.
    # Keep sibling paths usable once a component outgrows filesystem limits.
    if len(target.name.encode("utf-8")) > 255:
        digest = hashlib.sha256(rendered.encode("utf-8")).hexdigest()[:24]
        target = target.with_name(f"atlas-setup-{digest}.yaml")
    validate_input_paths(config, target)
    if not target.is_symlink() and not target.exists():
        # A partial exclusive write would poison every retry of the same
        # choice. Flush in private, then publish without replacing a winner.
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".df-setup-") as work:
            staged = Path(work) / "setup.yaml"
            write_text_safely(staged, rendered, overwrite=False)
            try:
                if os.name == "nt":
                    staged.rename(target)
                else:
                    os.link(staged, target)
                return target
            except FileExistsError:
                pass
    if target.is_symlink() or target.read_text(encoding="utf-8") != rendered:
        raise ConfigurationError("Existing linked atlas configuration differs.")
    return target


def read_early_check(run_directory, *, verified_report=None):
    """Verify terminal inventory, exact checkpoint and both sets of pilot meshes."""
    from diffeoforge.result_report import collect_run_report

    run = Path(run_directory).resolve()
    report = verified_report if verified_report is not None else collect_run_report(run)
    if any(c.status != "pass" for c in report.checks):
        raise ConfigurationError("Early atlas evidence failed verification.")
    return verify_early_check_files(run, report.manifest["effective_config"])


def is_initial_fit_review(run_directory):
    """Identify the review wording only; continuation verifies the full receipt."""
    path = Path(run_directory) / "output" / EARLY_CHECK
    try:
        return load_strict_json_object(path.read_bytes(), path, label="Early atlas check").get(
            "phase"
        ) == "initialization"
    except (OSError, ValueError):
        return False


def verify_early_check_files(run_directory, config):
    """Check the checkpoint receipt, including before terminal inventory is sealed."""
    run = Path(run_directory).resolve()
    plan = initialization(config)
    if not plan:
        raise ConfigurationError("This run has no preserved-pilot initialization contract.")
    path = run / "output" / EARLY_CHECK
    value = load_strict_json_object(path.read_bytes(), path, label="Early atlas check")
    if value.get("phase") == "initialization":
        if (value.get("checkpoint_sha256") != sha256_file(run / "output/deformetrica-state.p")
                or not value.get("pilot_indices")):
            raise ConfigurationError("Flagged initial fits differ from the review checkpoint.")
        _verify_initial_screen(run, plan, value)
        return value
    if (
        value.get("version") != "0.1"
        or value.get("pilot_indices") != plan["pilot_indices"]
        or value.get("checkpoint_sha256") != sha256_file(run / "output/deformetrica-state.p")
        or value.get("subject_labels") != plan["subject_labels"]
        or value.get("pilot_momenta_preserved_exactly") is not True
        or type(value.get("iteration")) is not int
        or not 0 <= value["iteration"] <= plan["early_review_iteration"]
    ):
        raise ConfigurationError(
            "Early atlas check differs from its checkpoint or subject binding."
        )
    for item in value["meshes"]:
        for kind in ("before", "after"):
            if item[kind].get("index") != item["index"]:
                raise ConfigurationError("Early atlas mesh index differs from its pilot record.")
            relative = Path(item[kind]["path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise ConfigurationError("Unsafe early atlas mesh path.")
            mesh = run / "output" / relative
            if mesh.is_symlink() or sha256_file(mesh) != item[kind]["sha256"]:
                raise ConfigurationError("Early atlas mesh changed.")
            inspect_vtk(mesh)
    if [r["index"] for r in value["meshes"]] != plan["pilot_indices"]:
        raise ConfigurationError("Early atlas mesh identities do not match the pilot.")
    return value


def _verify_initial_screen(run, plan, value):
    """Bind every screened initializer row and any displayed meshes to the saved state."""
    screened = [i for i in range(len(plan["subject_labels"])) if i not in plan["pilot_indices"]]
    if (
        plan.get("initial_fit_screen") != INITIAL_SCREEN_VERSION
        or value.get("version") != INITIAL_SCREEN_VERSION
        or value.get("phase") != "initialization" or value.get("iteration") != 0
        or value.get("subject_labels") != plan["subject_labels"]
        or value.get("checkpoint_sha256") != sha256_file(run / "output/atlas-initialized-state.p")
        or [row["index"] for row in value["screened"]] != screened
    ):
        raise ConfigurationError("Initial fit screen differs from its saved cohort or state.")
    flagged, required = [], []
    for row in value["screened"]:
        threshold = row["distance_threshold"]
        if not np.isfinite(threshold) or threshold <= 0:
            raise ConfigurationError("An initial-fit screen threshold is invalid.")
        for patch in row["patches"]:
            point = np.asarray(patch["peak_point"], dtype=float)
            if (patch["direction"] not in {"missing_surface", "extra_surface"}
                    or point.shape != (3,) or not np.isfinite(point).all()
                    or not np.isfinite(patch["peak_distance"])
                    or patch["peak_distance"] < threshold
                    or not 0 < patch["area_fraction"] <= 1):
                raise ConfigurationError("An initial-fit inspection marker is invalid.")
        priority = max((p["peak_distance"] / threshold * p["area_fraction"]**0.5
                        for p in row["patches"]), default=0.)
        if not np.isclose(priority, row["priority"], rtol=1e-12, atol=1e-15):
            raise ConfigurationError("An initial-fit review priority is inconsistent.")
        if row["patches"]:
            flagged.append(row["index"])
        if priority >= REVIEW_PRIORITY:
            required.append(row["index"])
    if (value["pilot_indices"] != required
            or [row["index"] for row in value["meshes"]] != flagged):
        raise ConfigurationError("Flagged initial fit review is incomplete or inconsistent.")
    for row in value["meshes"]:
        relative = Path(row["after"]["path"])
        mesh = run / "output" / relative
        if (relative != Path(f'initial-fit-review/fit-{row["index"]:04d}.vtk') or mesh.is_symlink()
                or row["after"]["index"] != row["index"]
                or sha256_file(mesh) != row["after"]["sha256"]):
            raise ConfigurationError("An initial-fit review mesh changed.")
        inspect_vtk(mesh)


def record_early_review(run_directory, *, approved, inspected_subjects, notes=""):
    from diffeoforge.atomic_io import write_text_safely

    run = Path(run_directory).resolve()
    if type(approved) is not bool:
        raise ConfigurationError("Early atlas approval must be an explicit boolean decision.")
    check = read_early_check(run)
    expected = {check["subject_labels"][i] for i in check["pilot_indices"]}
    if approved and set(inspected_subjects) != expected:
        raise ConfigurationError(
            "Inspect all required specimens before continuing the joint atlas."
        )
    record = {
        "version": "0.1",
        "approved": bool(approved),
        "checkpoint_sha256": check["checkpoint_sha256"],
        "check_sha256": sha256_file(run / "output" / EARLY_CHECK),
        "inspected_subjects": sorted(inspected_subjects),
        "notes": str(notes),
    }
    target = run / "analysis" / REVIEW
    target.parent.mkdir(exist_ok=True)
    write_text_safely(target, json.dumps(record, indent=2) + "\n", overwrite=True)


def record_early_review_choice(run_directory, *, enabled):
    """Record an optional-check decision, never an anatomical approval."""
    from diffeoforge.atomic_io import write_text_safely

    if enabled is not False:
        raise ConfigurationError("Use anatomical review to approve an enabled early check.")
    run = Path(run_directory).resolve()
    check = read_early_check(run)
    if check.get("phase") == "initialization":
        raise ConfigurationError("Flagged initial fits require a recorded visual review.")
    review_path = run / "analysis" / REVIEW
    if review_path.is_file():
        review = load_strict_json_object(review_path.read_bytes(), review_path,
                                        label="Early atlas review")
        if review.get("approved") is not True:
            raise ConfigurationError("A rejected early atlas review cannot be skipped.")
    target = run / "analysis" / REVIEW_CHOICE
    record = {
        "version": "0.1", "early_review_enabled": False,
        "checkpoint_sha256": check["checkpoint_sha256"],
        "check_sha256": sha256_file(run / "output" / EARLY_CHECK),
        "decision": "researcher_continues_without_optional_early_review",
        "anatomical_approval": False,
    }
    target.parent.mkdir(exist_ok=True)
    write_text_safely(target, json.dumps(record, indent=2) + "\n", overwrite=True)


_AUTO_GENERATION = object()


def configure_resume(config, source_run, *, generation=_AUTO_GENERATION):
    """Bind phase continuation to inventoried initialization and explicit review."""
    plan = initialization(config)
    if not plan or direct_joint_start_enabled(plan):
        return
    source_run = Path(source_run)
    guard = source_run / "output" / EARLY_CHECK
    cold = cold_individual_start_enabled(plan)
    if cold and any(
        (source_run / "output" / name).exists() for name in (EARLY_CHECK, INITIAL_SCREEN)
    ):
        raise ConfigurationError("Cold individual fitting has no scheduled early pilot checks.")
    if guard.exists():
        check = read_early_check(source_run)
        review_path = source_run / "analysis" / REVIEW
        if not review_path.is_file():
            if check.get("phase") == "initialization":
                raise ConfigurationError("Review the flagged initial fits before the joint atlas.")
            choice_path = source_run / "analysis" / REVIEW_CHOICE
            if not choice_path.is_file():
                raise ConfigurationError("Review the early atlas check before resuming, or "
                                         "explicitly continue without the optional check.")
            choice = load_strict_json_object(choice_path.read_bytes(), choice_path,
                                            label="Optional early-review choice")
            if (choice.get("version") != "0.1"
                    or choice.get("early_review_enabled") is not False
                    or choice.get("anatomical_approval") is not False
                    or choice.get("decision") !=
                    "researcher_continues_without_optional_early_review"
                    or choice.get("checkpoint_sha256") != check["checkpoint_sha256"]
                    or choice.get("check_sha256") != sha256_file(guard)):
                raise ConfigurationError("Optional early-review choice is invalid or stale.")
            plan["early_review_enabled"] = False
            plan["completed_initialization_indices"] = list(range(len(plan["subject_labels"])))
            plan["early_review_choice_binding"] = {
                "choice_sha256": sha256_file(choice_path),
                "check_sha256": sha256_file(guard),
                "checkpoint_sha256": check["checkpoint_sha256"],
            }
            return
        review = load_strict_json_object(
            review_path.read_bytes(), review_path, label="Early atlas review"
        )
        required = sorted(check["subject_labels"][i] for i in check["pilot_indices"])
        if (
            review.get("approved") is not True
            or review.get("checkpoint_sha256") != check["checkpoint_sha256"]
            or review.get("check_sha256") != sha256_file(guard)
            or review.get("inspected_subjects") != required
        ):
            raise ConfigurationError("Early atlas review is rejected, incomplete or stale.")
        plan["completed_initialization_indices"] = list(range(len(plan["subject_labels"])))
        binding = {
            "review_sha256": sha256_file(review_path),
            "check_sha256": sha256_file(guard),
            "checkpoint_sha256": check["checkpoint_sha256"],
        }
        if check.get("phase") == "initialization":
            plan["initial_fit_screen_binding"] = binding
        else:
            plan["early_review_approved"] = True
            plan["early_review_binding"] = binding
    else:
        if generation is _AUTO_GENERATION:
            generation = select_generation(source_run, plan)
        if generation is not None:
            plan["completed_initialization_indices"] = list(generation.indices)
            return
        progress_path = source_run / "output" / PROGRESS
        if not progress_path.exists():
            return
        progress = load_strict_json_object(
            progress_path.read_bytes(), progress_path, label="Atlas initialization progress"
        )
        joint = progress.get("version") == "0.2"
        if joint:
            verify_metadata(progress, plan, "joint")
            initialized = source_run / "output/atlas-initialized-state.p"
            if (not initialized.is_file() or initialized.is_symlink()
                    or sha256_file(initialized) != progress.get("checkpoint_sha256")):
                raise ConfigurationError("The initialized atlas checkpoint changed.")
        elif progress.get("version") != "0.1":
            raise ConfigurationError("Unknown initializer progress version.")
        if progress.get("subject_labels") != plan["subject_labels"]:
            raise ConfigurationError("Initializer progress is not bound to the saved checkpoint.")
        indices = progress.get("completed_indices")
        if not isinstance(indices, list) or any(
            type(i) is not int or i not in range(len(plan["subject_labels"])) for i in indices
        ) or len(indices) != len(set(indices)):
            raise ConfigurationError("Initializer progress contains invalid subject indices.")
        if not joint and progress.get("checkpoint_sha256") != sha256_file(
            source_run / "output/deformetrica-state.p"
        ):
            initialized = source_run / "output/atlas-initialized-state.p"
            if (early_review_enabled(plan)
                    or set(indices) != set(range(len(plan["subject_labels"])))
                    or not initialized.is_file()
                    or sha256_file(initialized) != progress.get("checkpoint_sha256")):
                raise ConfigurationError(
                    "Initializer progress is not bound to the saved checkpoint."
                )
        plan["completed_initialization_indices"] = indices
        screen_path = source_run / "output" / INITIAL_SCREEN
        if screen_path.exists():
            screened = load_strict_json_object(screen_path.read_bytes(), screen_path,
                                               label="Initial fit screen")
            _verify_initial_screen(source_run, plan, screened)
            if screened["pilot_indices"]:
                raise ConfigurationError("Flagged initial fits have no sealed review checkpoint.")
            plan["initial_fit_screen_binding"] = {
                "check_sha256": sha256_file(screen_path),
                "checkpoint_sha256": screened["checkpoint_sha256"],
            }
        elif (joint and plan.get("initial_fit_screen")
              and not plan.get("initial_fit_screen_binding")):
            raise ConfigurationError("The required initial fit screen is missing.")


def adapter_source(config, *, resume_hashes=None):
    plan = initialization(config)
    if not plan:
        return ""
    _verify_initializer_transport(config, plan)
    early_review_enabled(plan)
    if config["optimization"]["method"] != "gradient_ascent":
        raise ConfigurationError("Preserved-pilot initialization requires GradientAscent.")
    if not needs_adapter(config):
        raise ConfigurationError("Preserved-pilot initialization requires compact checkpoints.")
    if direct_joint_start_enabled(plan):
        return ""
    if plan["method"] == REFINEMENT_METHOD and not (
        config["optimization"]["freeze_template"]
        and config["optimization"]["freeze_control_points"]
    ):
        raise ConfigurationError("Saved-atlas refinement requires a frozen template and controls.")
    screen = ""
    if plan.get("initial_fit_screen") == INITIAL_SCREEN_VERSION:
        screen = (
            "\n_DF_INITIAL_SCREEN_VERSION = " + repr(INITIAL_SCREEN_VERSION)
            + "\n_DF_INITIAL_SCREEN_WIDTH = " + repr(config["model"]["attachment"]["kernel_width"])
            + "\n_DF_INITIAL_REVIEW_PRIORITY = " + repr(REVIEW_PRIORITY)
            + "\n" + NATIVE_SCREEN + SCREEN_ADAPTER
        )
    if cold_individual_start_enabled(plan):
        plan = dict(plan, early_review_enabled=False, early_review_approved=False, pilot_indices=[])
    policy = config["project"].get("atlas_stop", {})
    individual_tolerance = policy.get("project_convergence_tolerance")
    adapter = ADAPTER
    if "initializer_transport" in plan:
        adapter = (
            "\n_df_initializer = {}\n"
            f"exec({_initializer_source()!r}, _df_initializer)\n"
            + _ADAPTER_START
            + f"        {_INDIVIDUAL_FLOW_CALL}\n"
            + _ADAPTER_END
        )
    if individual_tolerance is not None:
        adapter = adapter.replace("convergence_tolerance=self.convergence_tolerance,",
                                  f"convergence_tolerance={individual_tolerance!r},")
    return ("\n_DF_ATLAS_PLAN = " + repr(plan)
            + "\n_DF_ATLAS_RESUME_HASHES = " + repr(resume_hashes or {}) + "\n"
            + screen + adapter)


SCREEN_ADAPTER = """
def _df_screen_initial_fits(estimator, labels, pilot):
    def read_mesh(path):
        reader = vtk.vtkPolyDataReader()
        reader.SetFileName(path)
        reader.Update()
        poly = reader.GetOutput()
        if poly.GetNumberOfPolys() <= 0:
            raise ValueError("Initial fit screen could not read a staged surface")
        return poly

    indices = [i for i in range(len(labels)) if i not in pilot]
    root = _df_os.path.abspath(_df_os.path.join(estimator.output_dir, ".."))
    output = estimator.output_dir
    review_dir = _df_os.path.join(output, "initial-fit-review")
    screened, meshes = [], []
    if indices:
        import xml.etree.ElementTree as ET
        import torch
        import vtk
        from vtk.util.numpy_support import numpy_to_vtk

        engine = _df_os.path.join(root, "engine")
        filename = ET.parse(_df_os.path.join(engine, "model.xml")).findtext(
            "template/object/filename")
        material = read_mesh(_df_os.path.normpath(_df_os.path.join(engine, filename)))
        model = estimator.statistical_model
        device, _ = _df_utilities.get_best_device(model.gpu_mode)
        data, points, controls, momenta = model._fixed_effects_to_torch_tensors(
            False, device=device)
        exponential = model.exponential
        with torch.no_grad():
            exponential.set_initial_template_points(points)
            exponential.set_initial_control_points(controls)
            for number, index in enumerate(indices, 1):
                _df_log.info("DiffeoForge initial fit screen: specimen %s of %s (%s)",
                             number, len(indices), labels[index])
                if labels[index] != _df_os.path.basename(labels[index]):
                    raise ValueError("Unsafe initial fit screen subject label")
                original = read_mesh(_df_os.path.join(root, "input", "subjects", labels[index]))
                exponential.set_initial_momenta(momenta[index])
                exponential.update()
                deformed = model.template.get_deformed_data(exponential.get_template_points(), data)
                coordinates = deformed["landmark_points"].detach().cpu().numpy()
                if coordinates.shape != (material.GetNumberOfPoints(), 3):
                    raise ValueError("Initial fit screen source connectivity differs")
                moved = vtk.vtkPoints()
                moved.SetData(numpy_to_vtk(coordinates, deep=True))
                fitted = vtk.vtkPolyData()
                fitted.ShallowCopy(material)
                fitted.SetPoints(moved)
                result = _df_initial_residuals(original, fitted, _DF_INITIAL_SCREEN_WIDTH)
                screened.append(dict(index=index, **result))
                if result["patches"]:
                    _df_os.makedirs(review_dir, exist_ok=True)
                    name = "fit-%04d.vtk" % index
                    model.template.write(review_dir, [name],
                                         {"landmark_points": coordinates})
                    relative = "initial-fit-review/" + name
                    meshes.append(dict(index=index, after=dict(index=index, path=relative,
                        sha256=_df_digest(_df_os.path.join(output, relative)))))
    required = [row["index"] for row in screened
                if row["priority"] >= _DF_INITIAL_REVIEW_PRIORITY]
    value = dict(version=_DF_INITIAL_SCREEN_VERSION, phase="initialization",
                 subject_labels=labels, pilot_indices=required,
                 iteration=int(estimator.current_iteration), screened=screened, meshes=meshes,
                 checkpoint_sha256=_df_digest(estimator.state_file))
    if required:
        _df_json_atomic(_df_os.path.join(output, "early-atlas-check.json"), value)
        _df_log.info("DiffeoForge initial fit screen: %s required reviews, %s additional "
                     "comparisons. Checkpoint saved before any joint iterations.",
                     len(required), len(meshes) - len(required))
        raise KeyboardInterrupt
    _df_json_atomic(_df_os.path.join(output, "initial-fit-screen.json"), value)
    _df_log.info("DiffeoForge initial fit screen finished: %s checked, %s advisory comparisons. "
                 "Starting the joint atlas.", len(indices), len(meshes))
"""


_SERIAL_FLOW = """
import copy
import weakref
from functools import partial

import torch


def individual(original):
    # Never install a class-wide override or retain a graph through a bound
    # method cycle. The atlas and its screen keep the original exponential.
    if (not original.use_rk2_for_shoot or not original.use_rk2_for_flow
            or original.dense_mode or original.flow.__module__ != "_df_production"):
        raise RuntimeError("Expected the production sparse RK2 atlas flow")
    local = copy.copy(original)
    local.flow = partial(heun_flow, weakref.proxy(local))
    return local
"""


# Runs in the pinned reference interpreter. Both initialization stages use
# the estimator and arithmetic installed by the run's numerical profile.
_ADAPTER_START = NATIVE_GENERATIONS + """
import copy as _df_copy
import hashlib as _df_hashlib
import json as _df_json
import numpy as _df_np
from deformetrica.support import utilities as _df_utilities

def _df_digest(path):
    digest = _df_hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            digest.update(chunk)
    return digest.hexdigest()

def _df_json_atomic(path, value):
    fd, temporary = _df_tempfile.mkstemp(
        prefix=".df-initialization-", dir=_df_os.path.dirname(path))
    try:
        with _df_os.fdopen(fd, "w") as stream:
            _df_json.dump(value, stream, sort_keys=True, allow_nan=False)
            stream.flush()
            _df_os.fsync(stream.fileno())
        _df_os.replace(temporary, path)
    finally:
        if _df_os.path.exists(temporary):
            _df_os.unlink(temporary)

def _df_pilot_shapes(estimator, phase):
    model = estimator.statistical_model
    device, _ = _df_utilities.get_best_device(model.gpu_mode)
    data, points, controls, momenta = model._fixed_effects_to_torch_tensors(False, device=device)
    exponential = model.exponential
    exponential.set_initial_template_points(points)
    exponential.set_initial_control_points(controls)
    root = _df_os.path.join(estimator.output_dir, "early-atlas-" + phase)
    _df_os.makedirs(root, exist_ok=True)
    result = []
    for index in _DF_ATLAS_PLAN["pilot_indices"]:
        exponential.set_initial_momenta(momenta[index])
        exponential.update()
        deformed = model.template.get_deformed_data(exponential.get_template_points(), data)
        names = ["pilot-%04d" % index + ext for ext in model.objects_name_extension]
        model.template.write(
            root, names, {k: v.detach().cpu().numpy() for k, v in deformed.items()})
        path = _df_os.path.join(root, names[0])
        relative = _df_os.path.relpath(path, estimator.output_dir).replace("\\\\", "/")
        result.append({"index": index, "path": relative,
                       "sha256": _df_digest(path)})
    return result

_df_atlas_base_update = _df_ga.update

def _df_atlas_update(self, *args, **kwargs):
    screen_required = (_DF_ATLAS_PLAN.get("initial_fit_screen")
                       and not _DF_ATLAS_PLAN.get("initial_fit_screen_binding"))
    if (getattr(self, "_df_individual_initialization", False)
            or _DF_ATLAS_PLAN["early_review_approved"]
            or (not _DF_ATLAS_PLAN.get("early_review_enabled", True)
                and not screen_required
                and set(_DF_ATLAS_PLAN["completed_initialization_indices"])
                == set(range(len(_DF_ATLAS_PLAN["subject_labels"]))))):
        return _df_atlas_base_update(self, *args, **kwargs)
    labels = _DF_ATLAS_PLAN["subject_labels"]
    if list(self.dataset.subject_ids) != labels:
        raise RuntimeError("Fixed-basis initialization subject order differs")
    # A joint checkpoint can precede the early-review receipt. Keep the
    # original pre-joint shapes and never re-serialize restored optimizer state.
    if _DF_ATLAS_PLAN.get("early_review_enabled", True) and not screen_required:
        progress = _df_resume_receipt(self, "atlas-initialization.json")
        if progress.get("version") == "0.2" and progress.get("phase") == "joint":
            resume = _df_os.path.join(self.output_dir, "..", "resume")
            before = progress["before"]
            for item in before:
                _df_copy_initial_file(_df_os.path.join(resume, item["path"]),
                                      _df_os.path.join(self.output_dir, item["path"]),
                                      item["sha256"])
            return _df_early_joint_update(self, labels, before, *args, **kwargs)
    model = self.statistical_model
    pilot = set(_DF_ATLAS_PLAN["pilot_indices"])
    preserved = model.get_momenta()[_DF_ATLAS_PLAN["pilot_indices"]].copy()
    completed = set(_DF_ATLAS_PLAN["completed_initialization_indices"]) | pilot
    cold = _DF_ATLAS_PLAN["method"] == "cold_individual_fixed_basis_initialization"
    if cold and _df_np.any(model.get_momenta()[sorted(set(range(len(labels))) - completed)] != 0):
        raise RuntimeError("An unfinished cold individual fit must start with zero momenta")
    if _DF_ATLAS_PLAN["method"] == "preserved_atlas_momenta_fixed_basis_refinement":
        # Every row already comes from the declared, hash-bound full-cohort seed.
        # Use it directly in the common optimizer; do not refit other rows first.
        completed.update(range(len(labels)))
    self.current_parameters = self._get_parameters()
    recent = []
    receipt, state = _df_publish_initializer(self, labels, completed, recent)
    for index, label in enumerate(labels):
        if index in completed:
            continue
        _df_log.info("DiffeoForge initialization: specimen %s of %s (%s); %s",
                     index + 1, len(labels), label,
                     "fixed initial basis" if cold else "fixed pilot basis")
        local_model = _df_copy.copy(model)
"""
_ADAPTER_END = """        local_model.fixed_effects = dict(model.fixed_effects)
        local_model.fixed_effects["momenta"] = model.get_momenta()[index:index + 1].copy()
        local_model.number_of_subjects = 1
        local_model.number_of_processes = 1
        local_model.freeze_template = True
        local_model.freeze_control_points = True
        local_dataset = _df_copy.copy(self.dataset)
        local_dataset.subject_ids = [label]
        local_dataset.deformable_objects = [self.dataset.deformable_objects[index]]
        local_dataset.times = [self.dataset.times[index]]
        local_dataset.number_of_subjects = 1
        optimizer = _df_ga(
            statistical_model=local_model, dataset=local_dataset,
            optimization_method_type="GradientAscent",
            max_iterations=_DF_ATLAS_PLAN["individual_max_iterations"],
            convergence_tolerance=self.convergence_tolerance,
            initial_step_size=self.initial_step_size,
            scale_initial_step_size=self.scale_initial_step_size,
            max_line_search_iterations=self.max_line_search_iterations,
            line_search_shrink=self.line_search_shrink, line_search_expand=self.line_search_expand,
            print_every_n_iters=self.print_every_n_iters,
            save_every_n_iters=self.save_every_n_iters,
            output_dir=self.output_dir, state_file=self.state_file, load_state_file=False)
        optimizer._df_individual_initialization = True
        optimizer.write = lambda: None
        optimizer._dump_state_file = lambda: None
        optimizer.print = lambda: _df_log.info(
            "DiffeoForge initialization: specimen %s of %s; optimizer iteration %s / %s",
            index + 1, len(labels), optimizer.current_iteration, optimizer.max_iterations)
        native_logger = _df_logging.getLogger("deformetrica.core.estimators.gradient_ascent")
        saved_handlers, saved_propagate = native_logger.handlers[:], native_logger.propagate
        individual_log = _df_os.path.join(self.output_dir, "initializer-%04d.log" % index)
        handler = _df_logging.FileHandler(individual_log, mode="w")
        native_logger.handlers, native_logger.propagate = [handler], False
        try:
            _df_atlas_base_update(optimizer)
        finally:
            native_logger.handlers, native_logger.propagate = saved_handlers, saved_propagate
            handler.close()
        _df_log.info("DiffeoForge initialization completed: specimen %s of %s; "
                     "%s optimizer iterations; native stop evidence in %s",
                     index + 1, len(labels), optimizer.current_iteration,
                     _df_os.path.basename(individual_log))
        field = local_model.get_momenta()[0]
        if not _df_np.isfinite(field).all():
            raise RuntimeError("Non-finite individual initialization")
        model.get_momenta()[index] = field
        completed.add(index)
        self.current_parameters = self._get_parameters()
        receipt, state = _df_publish_initializer(self, labels, completed, recent)
    if not _df_np.array_equal(preserved, model.get_momenta()[_DF_ATLAS_PLAN["pilot_indices"]]):
        raise RuntimeError("Pilot momentum fields changed during individual initialization")
    review_enabled = _DF_ATLAS_PLAN.get("early_review_enabled", True)
    before = _df_pilot_shapes(self, "before") if review_enabled else None
    _df_copy_initial_file(state, self.state_file, receipt["checkpoint_sha256"])
    _df_copy_initial_file(state, _df_os.path.join(self.output_dir, "atlas-initialized-state.p"),
                          receipt["checkpoint_sha256"])
    if screen_required:
        if self.current_iteration != 0:
            raise RuntimeError("Initial fit screening requires the pre-joint checkpoint")
        _df_screen_initial_fits(self, labels, pilot)
    _df_json_atomic(_df_os.path.join(self.output_dir, "atlas-initialization.json"),
                    dict(receipt, phase="joint", before=before))
    if not review_enabled:
        _df_log.info("DiffeoForge joint atlas: initialized %s of %s specimens; "
                     "optional early review disabled; continuing native optimization",
                     len(completed), len(labels))
        return _df_atlas_base_update(self, *args, **kwargs)
    return _df_early_joint_update(self, labels, before, *args, **kwargs)

def _df_early_joint_update(self, labels, before, *args, **kwargs):
    if self.current_iteration > _DF_ATLAS_PLAN["early_review_iteration"]:
        raise RuntimeError("The checkpoint is past its required early review")
    _df_log.info("DiffeoForge joint atlas: initialized %s of %s specimens; "
                 "early review at iteration %s",
                 len(labels), len(labels), _DF_ATLAS_PLAN["early_review_iteration"])
    previous_callback = self.callback
    def stop_for_review(*callback_args, **callback_kwargs):
        if self.current_iteration >= _DF_ATLAS_PLAN["early_review_iteration"]:
            return False
        if previous_callback is not None:
            return previous_callback(*callback_args, **callback_kwargs)
        return True
    due = _df_resume_receipt(self, "early-atlas-pending.json")
    if due:
        if (due["iteration"] != self.current_iteration
                or due["checkpoint_sha256"] != _df_digest(self.state_file)):
            raise RuntimeError("The restored early-review checkpoint changed")
    elif self.current_iteration < _DF_ATLAS_PLAN["early_review_iteration"]:
        self.callback = stop_for_review
        try:
            _df_atlas_base_update(self, *args, **kwargs)
        finally:
            self.callback = previous_callback
        terminal = getattr(getattr(self, "_df_ms_session", None), "terminal", None)
        if terminal is None:
            self.current_parameters = self._get_parameters()
            self._dump_state_file()
        elif terminal["checkpoint_sha256"] != _df_digest(self.state_file):
            raise RuntimeError("The accepted optimizer checkpoint changed before early review")
    # Native convergence can precede the scheduled review iteration. Seal
    # that stop before starting the potentially slow pilot mesh export.
    _df_json_atomic(_df_os.path.join(self.output_dir, "early-atlas-pending.json"),
                    dict(version="0.1", iteration=int(self.current_iteration),
                         checkpoint_sha256=_df_digest(self.state_file)))
    after = _df_pilot_shapes(self, "after")
    _df_json_atomic(_df_os.path.join(self.output_dir, "early-atlas-check.json"),
                    {"version": "0.1", "subject_labels": labels,
                     "pilot_indices": _DF_ATLAS_PLAN["pilot_indices"],
                     "pilot_momenta_preserved_exactly": True,
                     "iteration": int(self.current_iteration),
                     "checkpoint_sha256": _df_digest(self.state_file),
                     "meshes": [{"index": b["index"], "before": b, "after": a}
                                for b, a in zip(before, after)]})
    _df_log.info("DiffeoForge early atlas check ready; review all pilot fits before continuing. "
                 "No complete flow export started.")
    raise KeyboardInterrupt

_df_ga.update = _df_atlas_update
"""

ADAPTER = _ADAPTER_START + _ADAPTER_END
