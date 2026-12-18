"""Retain individual shape decisions without inventing common-model coverage."""

from copy import deepcopy
from pathlib import Path

from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.config import load_config
from diffeoforge.mesh import sha256_file

VERSION = "individual-form-progress-v1"


def marker(snapshot):
    result = (guided.record(snapshot).get("strategy") or {}).get("form_progress")
    for event in study._load_events(snapshot.study_directory):
        if event["event"] == "guided_form_reviews_saved":
            result = event["form_progress"]
    return deepcopy(result) if result else None


def is_common_check(info):
    strategy = info.get("strategy") or {}
    return (info.get("goal") in {"form_model_check", "common_continue"}
            or any(strategy.get(key) for key in (
                "shared_model_check", "common_diagnosis_test", "common_capacity_request",
                "common_model_step", "common_candidate_step", "common_basis_step",
                "common_multiscale", "approved_projection"))
            or bool((strategy.get("optimization") or {}).get("common_model")))


def individual_reviews(value, context, pilot_order):
    """Fill gaps in the individual ledger from verified same-pilot history."""
    rows = {row["filename"]: row for row in value["reviews"]}
    for case in reversed(context["cases"]):
        row = case.get("approval")
        if case.get("individual") and row and row["filename"] in pilot_order:
            rows.setdefault(row["filename"], row)
    return list(rows.values())


def retain_review_for_trial(snapshot, identifier, strategy):
    """Carry an approved last individual form into a separately prepared trial.

    A review can be complete before Next has serialized it in the form ledger.
    Retain that decision before leaving for a contrast; existing individual
    references and the shared protocol keep their recorded meaning.
    """
    saved = strategy.get("form_progress")
    if (not saved or snapshot.plan.pilot_subject_count != 1
            or is_common_check(guided.record(snapshot))
            or snapshot.visual_reviews.get(identifier) is not True):
        return strategy
    row = guided._approved_record(snapshot, identifier)
    if any(r["filename"] == row["filename"] for r in saved["reviews"]):
        return strategy
    result = dict(strategy, form_progress=deepcopy(saved))
    result["form_progress"]["reviews"].append(row)
    return result


def _protocol(snapshot, identifier, *, use_direct=True):
    from diffeoforge.guided_density import controls_for
    from diffeoforge.guided_feedback import reference, verify_reference
    from diffeoforge.reference_surface_gather import double_surface

    current = next(c for c in snapshot.candidates if c.candidate_id == identifier)
    config = load_config(current.config_path)
    approved = reference(snapshot, identifier)
    parent, ref, seen = snapshot, approved, set()
    while parent.attachment_comparison.get("regional_objective"):
        key = ref["directory"], ref["candidate_id"]
        if key in seen:
            raise ValueError("Cyclic saved-field history")
        seen.add(key)
        ref = parent.attachment_comparison.get("refinement", {}).get("reference")
        if not ref:
            raise ValueError("A verified original-basis starting protocol is required")
        parent = verify_reference(ref)
        if guided.record(parent)["origin"] != guided.record(snapshot)["origin"]:
            raise ValueError("Original-basis protocol belongs to another cohort")
    if parent.plan.pilot_subject_count != 1:
        raise ValueError("Choose a saved single-form original-basis protocol")
    basis_candidate = next(c for c in parent.candidates if c.candidate_id == ref["candidate_id"])
    basis_config = load_config(basis_candidate.config_path)
    if not all(basis_config["optimization"][k]
               for k in ("freeze_template", "freeze_control_points")):
        raise ValueError("The original-basis protocol must keep template and controls fixed")
    result = dict(reference=ref,
        integration={k: config["model"]["deformation"][k] for k in ("timepoints", "use_rk2")},
        precision=(basis_config if double_surface(config) else config)["runtime"]["precision"],
        tolerance=config["optimization"]["convergence_tolerance"])
    if use_direct and snapshot.attachment_comparison.get("regional_objective"):
        from diffeoforge.pilot_common_basis import transferable_direct_field
        from diffeoforge.pilot_common_warm_start import reviewed_warnings
        from diffeoforge.regional_fit import declaration

        # Most corrections keep the original settings. If a reviewed direct field
        # actually changed them, use its verified basis and values for the new protocol.
        if ((approved["values"] != ref["values"] or approved["method"] != ref["method"]
             or controls_for(snapshot.attachment_comparison, identifier)["sha256"] !=
                 controls_for(parent.attachment_comparison, ref["candidate_id"])["sha256"])
                and declaration(config) and transferable_direct_field(config)
                and reviewed_warnings(current, approved["target"], regional=True) is not None):
            result.update(reference=approved, settings_source="approved_direct_field")
    return result


def compatible(row, protocol):
    from diffeoforge.guided_density import controls_for
    from diffeoforge.guided_feedback import verify_reference

    parent = study.load_reference_calibration_study(Path(row["directory"]))
    reference = protocol["reference"]
    basis = verify_reference(reference)
    candidate = next(c for c in parent.candidates if c.candidate_id == row["candidate_id"])
    config = load_config(candidate.config_path)
    return (not parent.attachment_comparison.get("regional_objective")
        and parent.plan.pilot_subject_count == 1
        and row["method"] == reference["method"]
        and row["values"] == reference["values"]
        and all(config["optimization"][k] for k in ("freeze_template", "freeze_control_points"))
        and controls_for(parent.attachment_comparison, row["candidate_id"])["sha256"]
        == controls_for(basis.attachment_comparison, reference["candidate_id"])["sha256"]
        and study._verify_manifest(parent.study_directory)["inputs"]["template"]["sha256"]
        == study._verify_manifest(basis.study_directory)["inputs"]["template"]["sha256"]
        and all(config["model"]["deformation"][k] == v
                for k, v in protocol["integration"].items())
        and config["runtime"]["precision"] == protocol["precision"]
        and config["optimization"]["convergence_tolerance"] == protocol["tolerance"])


def verify_marker(value, origin, pilot_order):
    from diffeoforge.guided_feedback import verify_reference

    if (value.get("version") != VERSION or value.get("stage") not in {"forms", "model"}
            or value.get("common_approval_created") is not False):
        raise ValueError("Invalid individual-form progress record")
    rows = value["reviews"]
    if len({r["filename"] for r in rows}) != len(rows):
        raise ValueError("Duplicate individual-form approval")
    guided.verify_approvals(rows)
    origin_review = value["origin_review"]
    guided.verify_approvals([origin_review])
    origin_snapshot = study.load_reference_calibration_study(Path(origin_review["directory"]))
    protocol = value["protocol"]
    direct = protocol.get("settings_source") == "approved_direct_field"
    if protocol != _protocol(origin_snapshot, origin_review["candidate_id"], use_direct=direct):
        raise ValueError("The retained starting protocol or its original review changed")
    parent = verify_reference(protocol["reference"])
    if ((parent.attachment_comparison.get("regional_objective") and not direct)
            or parent.plan.pilot_subject_count != 1
            or guided.record(parent)["origin"] != origin):
        raise ValueError("Common starting protocol requires the verified original basis")
    for row in rows:
        saved = study.load_reference_calibration_study(Path(row["directory"]))
        if row["filename"] not in pilot_order or guided.record(saved)["origin"] != origin:
            raise ValueError("Individual-form approval belongs to another cohort")
    if (set(protocol["integration"]) != {"timepoints", "use_rk2"}
            or type(protocol["integration"]["timepoints"]) is not int
            or protocol["integration"]["timepoints"] < 2
            or type(protocol["integration"]["use_rk2"]) is not bool
            or protocol["precision"] not in {"float32", "float64"}
            or not 0 < protocol["tolerance"] <= 1):
        raise ValueError("Invalid retained numerical protocol")


def _reviewed_source(snapshot, identifier, starting_fit):
    if not starting_fit:
        return snapshot, identifier
    from diffeoforge.guided_feedback import _same_source, selection

    reference = selection(snapshot, identifier)
    if not reference:
        raise ValueError("Choose an inspected starting fit first")
    return _same_source(snapshot, reference), reference["candidate_id"]


def uses_starting_progress(snapshot, identifier):
    accepted, _ = _reviewed_source(snapshot, identifier, True)
    strategy = guided.record(snapshot).get("strategy") or {}
    return bool(marker(snapshot) or accepted.attachment_comparison.get("regional_objective")
                or strategy.get("correction_policy") == guided.ATLAS_FIRST)


def _next_untried(snapshot, identifier, context, saved):
    """Offer one untouched comparison on the current grid, never a retry or revision."""
    from diffeoforge.guided_feedback import reference
    from diffeoforge.pilot_common_capacity import describe
    from diffeoforge.pilot_common_model import approvals
    from diffeoforge.pilot_common_projection import default_directory
    from diffeoforge.pilot_multiscale_study import adopted_family
    from diffeoforge.pilot_multiscale_study import marker as multiscale_marker

    info = guided.record(snapshot)
    order, protocol = info["pilot_order"], saved["protocol"]
    recovery = context.get("common_recovery") or {}
    if (recovery.get("mode") == "project_approved"
            and default_directory(snapshot, recovery).exists()):
        raise ValueError("Finish the pending transfer before preparing another check.")
    if ({r["filename"] for r in saved["reviews"]} != set(order)
            or len(snapshot.candidates) != 1 or multiscale_marker(snapshot.attachment_comparison)
            or adopted_family(saved) or describe(saved)["available"]
            or not compatible(reference(snapshot, identifier), protocol)):
        raise ValueError("This fit cannot advance with unchanged shared settings.")
    common = approvals(snapshot, context, saved)
    tried = {info["target"], *(r["filename"] for r in common)}
    # Approvals alone would cycle among rejected specimens. Count failed and
    # incomplete attempts too, but never confuse a different grid with this one.
    for entry in info["history"]:
        root = Path(entry["directory"])
        if sha256_file(root / study.STUDY_MANIFEST) != entry["manifest_sha256"]:
            raise ValueError("Saved pilot history changed")
        parent = study.load_reference_calibration_study(root)
        other = guided.record(parent)
        if other["origin"] != info["origin"]:
            raise ValueError("Saved pilot history belongs to another source cohort")
        if (other["target"] in tried or other["phase"] == "joint"
                or parent.attachment_comparison.get("regional_objective")):
            continue
        for item in parent.current_stage.candidates:
            method = parent.attachment_comparison["methods"][item.candidate_id]
            row = dict(directory=str(root), candidate_id=item.candidate_id,
                       method=method, values=item.values)
            if (method == protocol["reference"]["method"]
                    and item.values == protocol["reference"]["values"]
                    and compatible(row, protocol)):
                tried.add(other["target"])
                break
    pos = order.index(info["target"])
    target = next((name for name in [*order[pos + 1:], *order[:pos]] if name not in tried), None)
    if target is None:
        raise ValueError("No untested specimens remain. Review the unresolved fits.")
    return dict(available=True, action="form_model_check", keep_settings=True, marker=saved,
                target=target, joint=False, common=common, shapes=len(order),
                checked=len(common), total=len(order))


def proposal(snapshot, identifier, context, *, model=False, starting_fit=False, revise=False,
             preview_common=True, defer_common=False):
    info = guided.record(snapshot)
    if snapshot.plan.pilot_subject_count != 1 or info["phase"] == "joint":
        raise ValueError("Review an individual form before continuing to another")
    saved = marker(snapshot)
    if saved:
        verify_marker(saved, info["origin"], info["pilot_order"])
    if defer_common:
        from diffeoforge.guided_feedback import verify_reference
        from diffeoforge.pilot_common_diagnosis import accepted_reference

        if (not saved or saved["stage"] != "model" or not is_common_check(info)
                or snapshot.visual_reviews.get(identifier) is not False
                or not any(c.candidate_id == identifier and c.status == "completed"
                           for c in snapshot.candidates)):
            raise ValueError("Review this common fit before moving to another specimen.")
        ref = accepted_reference(saved, info["target"])
        if not ref:
            raise ValueError("This specimen needs an approved individual fit first.")
        accepted, accepted_id = verify_reference(ref), ref["candidate_id"]
    else:
        accepted, accepted_id = _reviewed_source(snapshot, identifier, starting_fit)
    from diffeoforge.pilot_multiscale_study import marker as multiscale_marker

    multiscale = multiscale_marker(accepted.attachment_comparison)
    if multiscale and multiscale["stage"] == "capture":
        raise ValueError("Complete the declared detail stage before adopting or advancing "
                         "this common model. The checked capture stays saved.")
    if accepted.plan.pilot_subject_count != 1 or guided.record(accepted)["phase"] == "joint":
        raise ValueError("Choose a reviewed individual starting fit")
    row = guided._approved_record(accepted, accepted_id)
    value = deepcopy(saved) if saved else dict(version=VERSION, reviews=[], origin_review=row,
                         protocol=_protocol(accepted, accepted_id),
                         stage="forms", common_approval_created=False)
    value["reviews"] = individual_reviews(value, context, info["pilot_order"])
    # A different individual result never silently replaces the shared protocol.
    # Explicit model revision is separate from recording that shape's suitability.
    if revise:
        if (not saved or accepted.attachment_comparison.get("regional_objective")
                or compatible(row, value["protocol"])):
            raise ValueError("Choose an approved ordinary fit with different shared settings")
        value.update(origin_review=row, protocol=_protocol(accepted, accepted_id), stage="model")
    common_result = is_common_check(guided.record(accepted))
    # Common-model review must not erase the accepted individual comparison target.
    if not common_result and not (revise and any(
            r["filename"] == row["filename"] for r in value["reviews"])):
        value["reviews"] = list({r["filename"]: r for r in [*value["reviews"], row]}.values())
    order = info["pilot_order"]
    reviewed = {r["filename"] for r in value["reviews"]}
    all_reviewed = reviewed == set(order)
    shared_grid = (info.get("strategy") or {}).get("correction_policy") == guided.ATLAS_FIRST
    # An old mixed-stage study can already have a checked common candidate.
    # Keep its result, but resume the individual sequence for unseen specimens.
    if defer_common and all_reviewed:
        return _next_untried(snapshot, identifier, context, saved)
    if not all_reviewed and (not model or revise):
        value["stage"] = "forms"
    elif model or shared_grid:
        value["stage"] = "model"
    start = None
    if (value["stage"] == "model" and saved and saved["stage"] == "forms"
            and len(value["reviews"]) == len(info["pilot_order"])):
        from diffeoforge.pilot_common_start import prepare

        value, start = prepare(snapshot, value)
    candidates = [*info["approved"], *(r["approval"] for r in context["cases"]
                                      if r.get("approval")), row]
    common = list({r["filename"]: r for r in candidates
                   if compatible(r, value["protocol"])}.values())
    checked = {r["filename"] for r in common}
    pos = order.index(info["target"])
    ordered = [*order[pos + 1:], *order[:pos + 1]]
    covered = checked if value["stage"] == "model" else reviewed
    eligible = (reviewed if value["stage"] == "model" else set(order)) - covered
    target = next((name for name in ordered if name in eligible), None)
    if start and target:
        target = max((name for name in ordered if name in eligible),
                     key=lambda name: start["demand"].get(name, 0))
    joint = all_reviewed and checked == set(order)
    if value["stage"] == "model":
        from diffeoforge.pilot_common_capacity import describe

        capacity = describe(value)
        if capacity["target_count"] > capacity["current_controls"]:
            target = max(capacity["demand"], key=capacity["demand"].get)
            joint = False  # Existing approvals remain valid on their recorded smaller basis.
    if joint and starting_fit:
        from diffeoforge.guided_accepted_fit import rejected_joint
        from diffeoforge.guided_joint_initialization import references

        blocked = rejected_joint(snapshot, value["protocol"]["reference"],
                                 proposed_references=references(common))
        if blocked:
            raise ValueError(blocked)
    recorded = bool(saved and any(r == row for r in saved["reviews"]))
    if target is None and not joint and recorded and value["stage"] == "forms":
        # All shapes were explicitly saved; the next opt-in action checks the
        # common protocol. It never relabels regional approval as atlas coverage.
        return proposal(snapshot, identifier, context, model=True, starting_fit=starting_fit,
                        preview_common=preview_common)
    result = dict(available=True, target=target, marker=value, common=common,
                  shapes=len(reviewed), checked=len(common), total=len(order), joint=joint,
                  action="form_model_check" if value["stage"] == "model" else "next_form")
    if joint:
        result.update(label=f"Prepare joint check · {len(order)} specimens",
                      transfer_note="Every selected specimen has an approved fit with the "
                                    "shared settings. You can now test them together.")
    elif target and value["stage"] == "model":
        result.update(label=f"Check shared settings on {target} · 1 specimen",
                      transfer_note="Check whether the shared settings preserve the anatomy "
                                    f"you approved for {target}.")
    elif target:
        result.update(label=f"Prepare individual fit · {target}",
                      transfer_note=f"{target} needs an individual review before the joint check.")
    else:
        result["label"] = "Save suitable fit → finish individual reviews"
    if start:
        result["common_start"] = start
    if value["stage"] == "model" and target and preview_common:
        from diffeoforge.pilot_common_model import preview

        choice = preview(snapshot, context, target, value=value, adopting=revise)
        result["common_reuse"] = choice
        if (choice.get("capacity_request") or {}).get("bounded"):
            result.update(label=choice["label"], transfer_note=choice["reason"])
        elif choice["mode"] in {"fresh", "fresh_capacity", "capacity", "accepted_warm"}:
            result["transfer_note"] = choice.get("start_description") or choice["reason"]
        # Inspection, adoption and specialized experiments must keep their actual action.
        if choice["mode"] == "project_approved":
            result["label"] = f"Open approved-shape transfer · {target} · 1 specimen"
        elif choice["mode"] not in {
                "fresh", "fresh_capacity", "basis", "capacity", "accepted_warm"}:
            result["label"] = choice["label"]
        result["available"] = choice["available"]
        if not result["available"]:
            result["reason"] = choice["reason"]
    return result


def transfer_marker(snapshot, target, approved_reference=None):
    """Reopen the exact recorded or pending individual review for a transfer.

    The first approved local fit may not have a form ledger until Next. Derive
    that ledger from the same reviews without launching another proposal preview.
    """
    from diffeoforge.guided_feedback import reference, selection, verify_reference
    from diffeoforge.guided_strategy import _context
    from diffeoforge.pilot_common_diagnosis import accepted_reference

    info = guided.record(snapshot)
    saved = marker(snapshot)
    if saved:
        verify_marker(saved, info["origin"], info["pilot_order"])
    can_derive = (
        (info.get("strategy") or {}).get("correction_policy") == guided.ATLAS_FIRST
        and info["target"] == target and snapshot.plan.pilot_subject_count == 1
        and info["phase"] != "joint" and not is_common_check(info)
    )
    if can_derive:
        choices = []
        for candidate in snapshot.candidates:
            identifier = candidate.candidate_id
            if snapshot.visual_reviews.get(identifier) is True:
                current = reference(snapshot, identifier)
                if approved_reference is None or approved_reference == current:
                    choices.append((identifier, False))
                    continue
            if (candidate.status == "completed" and approved_reference is not None
                    and selection(snapshot, identifier) == approved_reference):
                parent = verify_reference(approved_reference)
                if parent.visual_reviews.get(approved_reference["candidate_id"]) is True:
                    choices.append((identifier, True))
        if len(choices) == 1:
            identifier, starting = choices[0]
            cases, _ = _context(snapshot)
            proposed = proposal(snapshot, identifier, {"cases": cases}, model=True,
                                starting_fit=starting, preview_common=False)
            value = proposed["marker"]
            if (proposed["target"] == target and value["stage"] == "model" and
                    (approved_reference is None or accepted_reference(value, target)
                     == approved_reference)):
                verify_marker(value, info["origin"], info["pilot_order"])
                return value
    if saved and (approved_reference is None or
                  accepted_reference(saved, target) == approved_reference):
        return saved
    return None


def advances_another_specimen(snapshot, identifier, proposed):
    """Local seed conflicts stay with their specimen, including at the last review."""
    info = guided.record(snapshot)
    return bool(proposed and proposed.get("available") and not proposed.get("joint")
                and proposed.get("action") in {"next_form", "form_model_check"}
                and (proposed.get("common_reuse") or {}).get("target", proposed.get("target"))
                == proposed.get("target")
                and proposed.get("target") and proposed["target"] != info["target"]
                and snapshot.visual_reviews.get(identifier) is True and not is_common_check(info))


def preview(snapshot, identifier, context, *, starting_fit=False, defer_common=False):
    try:
        return proposal(snapshot, identifier, context, starting_fit=starting_fit,
                        defer_common=defer_common)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        return dict(available=False, reason=str(error))


def configure(config, value, cohort_method):
    from diffeoforge.reference_finite_accepted_guard import clear_runtime_markers

    config["project"]["parameter_provenance"].pop("regional_fit", None)
    clear_runtime_markers(config)
    config["optimization"]["method"] = cohort_method
    config["optimization"]["convergence_tolerance"] = value["protocol"]["tolerance"]
    config["model"]["deformation"].update(value["protocol"]["integration"])
    config["runtime"]["precision"] = value["protocol"]["precision"]


def verify(info, record, manifest, root):
    from diffeoforge.reference_attachment_comparison import ITERATIONS

    value = info["strategy"]["form_progress"]
    verify_marker(value, info["origin"], info["pilot_order"])
    if (info["strategy"].get("approved_projection")
            or info["strategy"].get("common_capacity_request")
            or info["strategy"].get("common_basis_step")
            or info["strategy"].get("common_candidate_step")
            or info["strategy"].get("common_multiscale")):
        return  # Independently bound demand/basis/allowance verification follows.
    if info.get("goal") not in {"next_form", "form_model_check"}:
        return
    protocol = value["protocol"]
    config = load_config(study._safe_study_path(root, manifest["source_config"]["copy"]))
    if (record.get("regional_objective") or record.get("refinement")
            or record["iterations"] != ITERATIONS
            or info["phase"] != "validate" or info["target"] in {
                r["filename"] for r in value["reviews"]} and value["stage"] == "forms"
            or info["strategy"].get("baseline") or info["strategy"].get("anchor")
            or info["strategy"].get("control_basis") != protocol["reference"]
            or manifest["plan"]["baseline_effective_values"] != protocol["reference"]["values"]
            or config["runtime"]["precision"] != protocol["precision"]
            or config["optimization"]["convergence_tolerance"] != protocol["tolerance"]
            or any(config["model"]["deformation"][k] != v
                   for k, v in protocol["integration"].items())):
        raise ValueError("Next-form check must retain its declared shared starting protocol")


def transition(snapshot, identifier, *, model=False, starting_fit=False, common_target=None,
               revise=False, defer_common=False, defer_target=None):
    from diffeoforge.guided_strategy import state

    with study.calibration_verification_scope():
        snapshot = study.load_reference_calibration_study(snapshot.study_directory)
        info = guided.record(snapshot)
        context = state(snapshot)
        if common_target is None:
            proposed = proposal(snapshot, identifier, context, model=model,
                                starting_fit=starting_fit, revise=revise, defer_common=defer_common)
        else:
            from diffeoforge.pilot_common_model import approvals

            value = marker(snapshot)
            if not value or value["stage"] != "model" or common_target not in info["pilot_order"]:
                raise ValueError("Choose a missing check in the current common model")
            verify_marker(value, info["origin"], info["pilot_order"])
            common = approvals(snapshot, context, value)
            from diffeoforge.pilot_common_capacity import describe

            capacity = describe(value)
            shortfall = capacity["target_count"] > capacity["current_controls"]
            if common_target in {r["filename"] for r in common} and not shortfall:
                raise ValueError("This form already has common-model approval; no repeat needed")
            proposed = dict(target=common_target, marker=value, common=common, joint=False,
                            action="form_model_check")
        value = proposed["marker"]
        if defer_target is not None and (not proposed.get("keep_settings")
                                         or proposed["target"] != defer_target):
            raise ValueError("The next specimen changed. Review the current pilot first.")
        if (not (starting_fit or revise or defer_common or common_target is not None)
                and not advances_another_specimen(snapshot, identifier, proposed)):
            from diffeoforge.guided_feedback import require_starting_fit_choice

            require_starting_fit_choice(snapshot, identifier)
        decision = "adaptive_defer_common" if defer_common else "adaptive_" + proposed["action"]
        if proposed["target"] is None and not proposed["joint"]:
            plan = None
        else:
            source, _ = guided._origin(snapshot.study_directory)
            strategy = dict(info.get("strategy") or {})
            for key in ("baseline", "anchor", "regional_recipe", "regional_continuation",
                        "optimization", "failure_parent_recovery", "shared_model_check",
                        "search_family", "common_model_step", "control_capacity_request",
                        "common_diagnosis_test", "common_basis_step", "common_capacity_request",
                        "common_candidate_step", "common_multiscale", "approved_projection",
                        "adaptive_fit", "automatic_regions", "matched_manual_regions"):
                strategy.pop(key, None)
            previous = dict(directory=str(snapshot.study_directory),
                manifest_sha256=sha256_file(snapshot.study_directory / study.STUDY_MANIFEST))
            strategy.update(form_progress=value, previous=previous, preference=None,
                            control_basis=value["protocol"]["reference"])
            plan = dict(source=source, previous=snapshot,
                phase="joint" if proposed["joint"] else "validate", target=proposed["target"],
                methods=(value["protocol"]["reference"]["method"],),
                values=value["protocol"]["reference"]["values"], approved=proposed["common"],
                history=[*info["history"],
                         dict(previous, outcome=decision)],
                spent=info["screen_trials_spent"], strategy=strategy,
                goal=None if proposed["joint"] else proposed["action"], feedback=None)
            if (value["stage"] == "model" and proposed["target"]
                    and not proposed.get("keep_settings")):
                from diffeoforge.pilot_common_model import apply_plan

                plan = apply_plan(snapshot, proposed, plan, context, adopting=revise)
    if plan is None:
        study._append_event(snapshot.study_directory, "guided_form_reviews_saved", dict(
            form_progress=value, anatomical_approval_created=False, optimizer_started=False))
        return study.load_reference_calibration_study(snapshot.study_directory)
    result = guided._batch(**plan)
    study._append_event(snapshot.study_directory, "guided_pilot_decision", dict(
        action=decision, candidate_id=identifier,
        next_directory=str(result.study_directory),
        next_manifest_sha256=sha256_file(result.study_directory / study.STUDY_MANIFEST),
        anatomical_approval_created=False, optimizer_started=False))
    return result
