"""Carry accepted single-form control demand into a separate common-basis test."""
from copy import deepcopy
from functools import wraps

from diffeoforge.guided_density import controls_for, refinement_for
from diffeoforge.pilot_control_capacity import MAX_CONTROLS

VERSION = "accepted-control-demand-v1"
BOUNDED_VERSION = "bounded-shared-control-trial-v2"


def _scoped(function):
    @wraps(function)
    def read(*args, **kwargs):
        from diffeoforge.reference_calibration_study import calibration_verification_scope

        with calibration_verification_scope():
            return function(*args, **kwargs)
    return read


@_scoped
def count(reference, *, seen=None):
    """Count a complete composed field, not only its last local residual."""
    from diffeoforge.guided_feedback import verify_reference

    seen = set() if seen is None else seen
    key = reference["directory"], reference["candidate_id"]
    if key in seen:
        raise ValueError("Cyclic accepted control-demand history")
    seen.add(key)
    parent = verify_reference(reference)
    record = parent.attachment_comparison
    total = controls_for(record, reference["candidate_id"])["count"]
    refinement = refinement_for(record, reference["candidate_id"])
    if refinement.get("initialization") == "residual":
        total += count(refinement["reference"], seen=seen)
    elif record.get("regional_objective") and refinement.get("initialization") == "learned":
        # A continuation refines the last field while retaining its prefix; it
        # does not append that field for every batch of extra iterations.
        ref = refinement["reference"]
        previous = verify_reference(ref)
        previous_count = controls_for(previous.attachment_comparison, ref["candidate_id"])["count"]
        total += count(ref, seen=seen) - previous_count
    return total


@_scoped
def demand(value):
    from diffeoforge import reference_guided_pilot as guided
    from diffeoforge.guided_feedback import verify_reference

    base = verify_reference(value["protocol"]["reference"])
    result = {}
    for row in value["reviews"]:
        ref = dict(row)
        ref["target"] = ref.pop("filename")
        parent = verify_reference(ref)
        if (parent.visual_reviews.get(ref["candidate_id"]) is not True
                or guided.record(parent)["origin"] != guided.record(base)["origin"]):
            raise ValueError("Control demand needs this cohort's accepted individual fit")
        result[ref["target"]] = count(ref)
    return result


@_scoped
def describe(value, *, grow=False):
    import math

    from diffeoforge.guided_feedback import verify_reference

    reference = value["protocol"]["reference"]
    base = verify_reference(reference)
    current = controls_for(base.attachment_comparison, reference["candidate_id"])["count"]
    counts = demand(value)
    required = max(counts.values(), default=current)
    desired = max(required, math.ceil(current * 1.5) if grow else current)
    proposed = min(desired, MAX_CONTROLS)
    request = dict(version=VERSION, protocol=deepcopy(value["protocol"]),
        reviews=deepcopy(value["reviews"]), grow=grow, current_controls=current,
        required_controls=required, target_count=proposed, demand=counts,
        available=current < proposed)
    if desired > proposed:
        # A sum over sequential fields is a sizing heuristic. A single shared
        # field has to prove itself in its own checks, even at the pilot limit.
        request.update(version=BOUNDED_VERSION, bounded=True, desired_controls=desired)
    return request


def validate(request, value):
    if (type(request.get("grow")) is not bool
            or type(request.get("target_count")) is not int
            or request.get("available") is not True
            or request.get("version") == BOUNDED_VERSION and request.get("bounded") is not True
            or request != describe(value, grow=request["grow"])):
        raise ValueError("Common capacity must include the bound accepted single-form demand")


@_scoped
def start_description(request, target, seed):
    """Identify the bound anatomical reference and the actual nested or fresh start."""
    from diffeoforge.guided_feedback import verify_reference
    from diffeoforge.pilot_common_diagnosis import accepted_reference
    from diffeoforge.reference_guided_pilot import record

    ref = accepted_reference(request, target)
    if ref is None:
        raise ValueError("The shared-control test needs the approved fit for this specimen")
    individual = verify_reference(ref)
    approved_number = record(individual)["screen_trials_spent"]
    if seed:
        start_number = record(verify_reference(seed))["screen_trials_spent"]
        start = f"Start from Test {start_number} with zero initial momentum on added controls."
    else:
        start = "Start from the original template with zero initial momentum on all controls."
    if seed == ref:
        return f"{start} This is the approved individual fit for this form."
    composed = False
    if individual.attachment_comparison.get("regional_objective"):
        from diffeoforge.config import load_config
        from diffeoforge.regional_fit import read_plan

        candidate = next(c for c in individual.candidates if c.candidate_id == ref["candidate_id"])
        composed = bool((read_plan(load_config(candidate.config_path)) or {}).get("residual"))
    explanation = (f"Test {approved_number} includes a separate local deformation that this "
                   "shared field cannot copy directly. " if composed else "")
    return (f"{start} {explanation}Compare the result with your approved individual fit "
            f"(Test {approved_number}).")


def choice(value, target, *, grow=False, reference=None, diagnosis=None):
    from diffeoforge.guided_density import extend
    from diffeoforge.pilot_common_diagnosis import accepted_reference
    from diffeoforge.reference_control_density import InsufficientLattice

    request = describe(value, grow=grow)
    old, new = request["current_controls"], request["target_count"]

    def stalled(reason):
        return dict(mode="stalled", available=False, target=target, reference=reference,
            retained_reference=reference or accepted_reference(value, target),
            diagnosis=diagnosis, bounded_exhausted=True,
            current_controls=old, proposed_controls=new,
            label="Inspect the saved fit · " + target,
            reason=reason + " Inspect the saved fit before revising the shared settings.")

    if not request["available"]:
        return stalled(f"The shared model is already at the {MAX_CONTROLS:,}-point pilot limit.")
    # Check the prospective grid before offering a preparation that could fail
    # repeatedly on a very narrow domain. The production writer rechecks it.
    spacing = request["protocol"]["reference"]["values"]["initial_control_point_spacing"] * .8
    try:
        extend(points(value), spacing, target_count=new)
    except InsufficientLattice:
        return stalled(f"The shared grid cannot place {new:,} sufficiently separated controls.")
    if request.get("bounded"):
        reason = (f"The largest individual fit used {request['required_controls']:,} controls "
                  "across its fields. " if request["required_controls"] > MAX_CONTROLS else "")
        reason += (f"Test {new:,} shared controls at the pilot limit for up to 120 iterations. "
                   "Check the result against the approved fit before adopting these settings.")
    else:
        reason = (f"Individual fits used up to {request['required_controls']:,} control points. "
                  f"Test {new:,} shared controls for up to 120 iterations and review the result "
                  "before adopting these settings.")
    return dict(mode="capacity" if reference else "fresh_capacity", target=target,
        available=True, reference=reference, diagnosis=diagnosis,
        capacity_request=request, current_controls=old, proposed_controls=new,
        start_description=start_description(request, target, reference),
        additional_iterations=120,
        label=f"Test shared controls for accepted shapes · {old} → {new} · {target}",
        expected="Look for better agreement while fitted areas stay stable.",
        reason=reason)


def apply(plan, selected):
    """Prepare only; no optimizer, protocol replacement or approval transfer."""
    if not selected["available"]:
        raise ValueError(selected["reason"])
    request = selected["capacity_request"]
    state = plan["strategy"]
    plan["target"] = selected["target"]
    state["common_capacity_request"] = deepcopy(request)
    ref = request["protocol"]["reference"]
    state["control_basis"] = ref
    if selected.get("reference"):
        state.update(baseline=selected["reference"], anchor=selected["reference"],
                     initialization="nested")
        plan.update(phase="refine", goal="density")
    else:
        state.pop("baseline", None)
        state.pop("anchor", None)
        plan.update(phase="refine", goal="density")
    plan["values"] = dict(ref["values"], initial_control_point_spacing=
                           ref["values"]["initial_control_point_spacing"] * .8)
    return plan


def points(value):
    import numpy as np

    from diffeoforge import reference_calibration_study as study
    from diffeoforge.guided_feedback import verify_reference

    reference = value["protocol"]["reference"]
    base = verify_reference(reference)
    controls = controls_for(base.attachment_comparison, reference["candidate_id"])
    return np.loadtxt(study._safe_study_path(base.study_directory, controls["copy"]), ndmin=2)


def verify(info, record, manifest, root):
    from pathlib import Path

    import numpy as np

    from diffeoforge import reference_calibration_study as study
    from diffeoforge import reference_guided_pilot as guided
    from diffeoforge.config import load_config
    from diffeoforge.guided_density import extend
    from diffeoforge.guided_feedback import verify_reference
    from diffeoforge.pilot_common_basis import _physics
    from diffeoforge.pilot_form_progress import compatible, configure

    request = info["strategy"]["common_capacity_request"]
    value = info["strategy"]["form_progress"]
    validate(request, value)
    base = verify_reference(value["protocol"]["reference"])
    candidate = next(c for c in base.candidates
                     if c.candidate_id == value["protocol"]["reference"]["candidate_id"])
    expected_config = load_config(candidate.config_path)
    configure(expected_config, value, expected_config["optimization"]["method"])
    spacing = value["protocol"]["reference"]["values"]["initial_control_point_spacing"] * .8
    expected_values = dict(value["protocol"]["reference"]["values"],
                           initial_control_point_spacing=spacing)
    cp = np.loadtxt(study._safe_study_path(root, record["controls"]["copy"]), ndmin=2)
    previous = info["strategy"]["previous"]
    parent_snapshot = study.load_reference_calibration_study(Path(previous["directory"]))
    parent = guided.record(parent_snapshot)
    prior = (parent.get("strategy") or {}).get("form_progress")
    reviews = {r["filename"]: r for r in (prior or value)["reviews"]}
    retained = {r["filename"]: r for r in parent["approved"]
                if compatible(r, value["protocol"])}
    first = prior and prior["stage"] == "forms" and value["stage"] == "model"
    if first:
        for c in parent_snapshot.candidates:
            if parent_snapshot.visual_reviews.get(c.candidate_id) is True:
                row = guided._approved_record(parent_snapshot, c.candidate_id)
                reviews[row["filename"]] = row
                if compatible(row, value["protocol"]):
                    retained[row["filename"]] = row
    if (record.get("regional_objective") or record["iterations"] != 120
            or info["goal"] not in {"density", "form_model_check"}
            or value["reviews"] != list(reviews.values())
            or (prior and not first and value != prior)
            or any(not compatible(r, value["protocol"]) for r in info["approved"])
            or any(r not in info["approved"] for r in retained.values())
            or record["controls"]["count"] != request["target_count"]
            or record["controls"]["spacing"] != spacing
            or manifest["plan"]["baseline_effective_values"] != expected_values
            or not np.array_equal(cp, extend(points(value), spacing,
                                             target_count=request["target_count"]))
            or _physics(expected_config) != _physics(load_config(
                study._safe_study_path(root, manifest["source_config"]["copy"])))):
        raise ValueError("Shared capacity must preserve its accepted demand, field and reviews")
