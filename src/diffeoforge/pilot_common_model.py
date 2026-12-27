"""Keep common-model work on one protocol and reuse the same form's saved field."""
from copy import deepcopy
from pathlib import Path

from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.config import load_config
from diffeoforge.mesh import sha256_file

LEGACY_VERSION = "common-model-warm-step-v1"
PREVIOUS_VERSION = "common-model-warm-step-v2"
VERSION = "common-model-warm-step-v3"
EFFORT_VERSION = "guided-warm-effort-v1"


def optimization_context(snapshot, context, references):
    """Bind optional recovery to the same common-model stop as the primary route.

    Opening an older starting fit must not erase a newer no-improvement decision.
    This read-only result is computed with the other verified proposal inputs.
    """
    from diffeoforge.pilot_form_progress import compatible, marker
    from diffeoforge.reference_attachment_comparison import ITERATIONS

    choice = context.get("common_recovery")
    if not choice:
        return {}
    value = marker(snapshot)
    if not value or value["stage"] != "model":
        return {}
    result = {}
    for ref in references:
        if not ref or ref["target"] != choice["target"]:
            continue
        candidate_origin = choice.get("candidate_origin")
        if candidate_origin:
            from diffeoforge.guided_feedback import verify_reference

            parent = verify_reference(ref)
            step = (guided.record(parent).get("strategy") or {}).get("common_candidate_step")
            if ref == candidate_origin or step and step["capacity_origin"] == candidate_origin:
                result[(ref["directory"], ref["candidate_id"])] = dict(
                    additional_iterations=ITERATIONS,
                    blocked_reason="Use the bounded common-candidate action to retain its "
                                   "field, comparison, experiment budget and saved approvals.")
                continue
        row = dict(ref)
        row["filename"] = row.pop("target")
        if compatible(row, value["protocol"]):
            result[(ref["directory"], ref["candidate_id"])] = dict(
                additional_iterations=ITERATIONS,
                blocked_reason=choice.get("reason", "")
                if choice["mode"] in {"stalled", "feedback", "review", "approved",
                                      "capacity", "fresh_capacity", "prepared", "adopt",
                                      "inspect_alignment", "candidate_refine", "accepted_warm"}
                else "")
    return result


def _reviewed_common_fit(snapshot, identifier):
    from diffeoforge.pilot_multiscale_study import marker as multiscale_marker

    multiscale = multiscale_marker(snapshot.attachment_comparison)
    return (snapshot.visual_reviews.get(identifier) is True
            and not (multiscale and multiscale["stage"] == "capture"))


def approvals(snapshot, context, value):
    from diffeoforge.pilot_form_progress import compatible

    rows = [*guided.record(snapshot)["approved"],
            *(case["approval"] for case in context["cases"] if case.get("approval"))]
    for candidate in snapshot.candidates:
        if _reviewed_common_fit(snapshot, candidate.candidate_id):
            rows.append(guided._approved_record(snapshot, candidate.candidate_id))
    return list({row["filename"]: row for row in rows
                 if compatible(row, value["protocol"])}.values())


def _saved(snapshot, target, protocol):
    from diffeoforge.guided_feedback import inspected, reference
    from diffeoforge.pilot_form_progress import compatible

    info = guided.record(snapshot)
    result, seen = [], set()
    for entry in [*info["history"], None]:
        if entry and sha256_file(Path(entry["directory"]) / study.STUDY_MANIFEST) != entry[
                "manifest_sha256"]:
            raise ValueError("Saved common-model history changed")
        parent = (study.load_reference_calibration_study(Path(entry["directory"]))
                  if entry else snapshot)
        if parent.study_directory in seen:
            continue
        seen.add(parent.study_directory)
        other = guided.record(parent)
        if (other["origin"] != info["origin"] or other["target"] != target
                or parent.attachment_comparison.get("regional_objective")):
            continue
        for candidate in parent.candidates:
            try:
                ref = reference(parent, candidate.candidate_id)
            except ValueError:
                continue
            row = dict(ref)
            row["filename"] = row.pop("target")
            if compatible(row, protocol):
                result.append((parent, candidate, ref, inspected(parent, candidate.candidate_id)))
    return result


def _candidate_already_transferred(snapshot, transfer, value):
    """Keep a rejected same-grid refinement in its bounded candidate family.

    Candidate verification binds the target and frozen controls to the origin.
    A prior transfer can prevent another detour, never initialize or approve a fit.
    """
    from diffeoforge.guided_feedback import verify_reference
    from diffeoforge.pilot_common_projection import contract, default_directory, offer, status

    info = guided.record(snapshot)
    step = (info.get("strategy") or {}).get("common_candidate_step")
    if not step or info["target"] != transfer["target"]:
        return False
    origin = step["capacity_origin"]
    parent = verify_reference(origin)
    prior = offer(parent, target=transfer["target"], value=value,
                  approved_reference=transfer["approved_reference"])
    if (not prior or prior["basis_reference"] != origin
            or prior["approved_regions_sha256"] != transfer["approved_regions_sha256"]):
        return False
    path = default_directory(parent, prior)
    if not path.exists():
        return False
    if contract(path)["choice"] != prior:
        raise ValueError("The previous common transfer belongs to a different candidate.")
    evidence = status(path)
    return (evidence["projection"] == "completed"
            and (not evidence["can_fit_original"] or evidence["original"] == "completed"))


def preview(snapshot, context, target, *, value=None, adopting=False):
    from diffeoforge.pilot_common_diagnosis import accepted_reference
    from diffeoforge.pilot_form_progress import marker
    from diffeoforge.pilot_multiscale_choice import choice

    value = value or marker(snapshot)
    if not value or value["stage"] != "model" or not target:
        return None
    from diffeoforge.pilot_common_projection import default_directory, offer, status

    # A transfer is a separate action bound to the *saved* basis. During an
    # explicit adoption the new basis does not exist in the ledger yet. Prepare
    # the next direct shared check, never a transfer against the old protocol.
    transfer = None if adopting else offer(snapshot, target=target, value=value)
    if transfer:
        path = default_directory(snapshot, transfer)
        if not path.exists() and _candidate_already_transferred(snapshot, transfer, value):
            transfer = None
    if transfer:
        evidence = status(path) if path.exists() else {}
        finished = (evidence.get("original") == "completed" and (
            evidence.get("approved") is False
            or evidence.get("original_retention", {}).get("status") != "comparable"
            or evidence.get("original_numerical", {}).get("passed") is not True))
        blocked = (evidence.get("projection") == "completed" and
                   not evidence.get("can_fit_original"))
        if not (finished or blocked):
            return transfer
    # A rejected projection is never used as a seed. A measured regression on
    # the active basis can corroborate an earlier rejection of the direct fit.
    lost_shape = bool(
        transfer and blocked and transfer.get("basis_reference")
        and transfer["basis_reference"] == value["protocol"]["reference"]
        and evidence.get("projection_numerical", {}).get("passed") is True
        and evidence.get("projection_retention", {}).get("status") == "regression"
    )
    previous = _preview(snapshot, context, target, value=value, lost_shape=lost_shape)
    result = choice(snapshot, value, target, previous)
    if transfer:
        fallback = dict(mode="stalled", available=False, target=target,
                        retained_reference=transfer["approved_reference"],
                        label="Inspect the approved individual fit",
                        reason="Review the common model before another parameter trial.")
        result = result or fallback
        if finished and evidence.get("approved") is False:
            why = "You rejected the fit to the original."
        else:
            phase = "original" if finished else "projection"
            retained = evidence.get(phase + "_retention", {}).get("status")
            if lost_shape and result["mode"] == "capacity":
                why = ("The earlier fit on these controls needed improvement. "
                       "The transfer also increased surface distances.")
            elif retained == "regression":
                why = "Surface distances increased compared with the approved individual fit."
            elif retained == "unmeasured":
                why = "The transfer could not verify all reviewed anatomy."
            else:
                why = "The transfer failed numerical checks."
        result = dict(result, transfer_experiment=transfer, transfer_issue=why,
                      reason=why + " " + result.get("reason", "Inspect the saved evidence."))
    ref = (result or {}).get("review_reference") or (result or {}).get("reference")
    if ref and result["mode"] in {
            "candidate_refine", "capacity", "broad_detail", "stalled", "feedback"}:
        event = next((e for e in reversed(study._load_events(Path(ref["directory"])))
                      if e["event"] == "guided_fit_feedback" and e["current"] == ref), None)
        approved = accepted_reference(value, ref["target"])
        if (event and event.get("common_review") and event["comparison"] == approved
                and event["outcome"] == "worse"):
            result = dict(result, reason="You rated this common fit worse than the approved "
                          "individual fit on this specimen. " + result["reason"])
    return result


def _preview(snapshot, context, target, *, value=None, lost_shape=False):
    from diffeoforge.guided_progress import iteration_limited
    from diffeoforge.pilot_form_progress import is_common_check, marker
    from diffeoforge.reference_attachment_comparison import ITERATIONS

    value = value or marker(snapshot)
    if not value or value["stage"] != "model" or not target:
        return None
    from diffeoforge.pilot_common_capacity import choice as capacity_choice
    from diffeoforge.pilot_common_capacity import describe

    tests = _diagnostic_tests(snapshot, target, value)
    saved = _saved(snapshot, target, value["protocol"])
    capacity_result = (tests[-1][0] if tests and tests[-1][1]["kind"] == "capacity" else None)
    approved = next((ref for parent, candidate, ref, _ in reversed(saved)
                     if parent.visual_reviews.get(candidate.candidate_id) is True), None)
    if approved:
        return dict(mode="approved", available=False, target=target, reference=approved,
                    label="Common-model fit already approved · " + target,
                    reason="This matching result is already approved. Continue to the next "
                           "missing common-model check; no repeat is needed.")
    from diffeoforge import pilot_common_warm_start as warm

    # Local corrections can reuse the same control sites in several fields.
    # Their summed count alone says nothing about a fit on the shared grid.
    # An individual rejection before a local repair is not a failed common
    # check. Keep actual shared trials (including unreviewed ones) in order.
    saved = [item for item in saved if lost_shape or is_common_check(guided.record(item[0]))
             or item[0].visual_reviews.get(item[1].candidate_id) is not False]
    pending_review = (saved and saved[-1][0].study_directory == snapshot.study_directory
                      and saved[-1][1].candidate_id not in snapshot.visual_reviews)
    if capacity_result and not pending_review:
        return _capacity_status(capacity_result, target, snapshot=snapshot, value=value)
    seed = warm.seed_evidence(value, target)
    if seed:
        choice = warm.preview(snapshot, value, target, seed["reference"], evidence=seed)
        if (choice["mode"] != "accepted_warm" or choice["kind"] != "warm"
                or not saved or saved[-1][3]):
            return choice
    if not saved:
        from diffeoforge.pilot_common_basis import preview as basis_preview

        transfer = basis_preview(snapshot, target, value["protocol"])
        if transfer:
            return transfer
        return dict(mode="fresh", available=True, target=target,
                    label="Check shared settings from the original template · " + target,
                    reason="This check starts from the original template with zero momenta. "
                           "A verified compatible individual field is unavailable on this basis.")
    parent, candidate, ref, inspected = saved[-1]
    label = f"Test {guided.record(parent)['screen_trials_spent']}"
    if not inspected:
        return dict(mode="review", available=True, target=target, reference=ref,
                    test_number=guided.record(parent)["screen_trials_spent"],
                    label="Review saved common-model fit · " + target,
                    reason="This matching result already exists. Review it before another fit.")
    from diffeoforge.pilot_common_candidate import family as candidate_family
    from diffeoforge.pilot_common_candidate import preview as candidate_preview
    from diffeoforge.pilot_common_diagnosis import alignment_advice, diagnose, recommend
    from diffeoforge.pilot_common_review import (
        current_progress_feedback,
        inspected_start,
        starting_reference,
    )

    if candidate_family(snapshot, ref):
        return candidate_preview(snapshot, parent, target, value, ordinary_basis=True)

    feedback = [event for event in study._load_events(parent.study_directory)
                if event["event"] == "guided_fit_feedback"
                and event["current"]["candidate_id"] == candidate.candidate_id]
    alignment = alignment_advice(snapshot, parent, ref, feedback, value)
    if alignment:
        return dict(alignment, test_number=guided.record(parent)["screen_trials_spent"])
    rejected = parent.visual_reviews.get(candidate.candidate_id) is False
    if rejected:
        from diffeoforge.guided_feedback import severe_regression

        subjects = (candidate.metrics or {}).get("attachment_comparison", {}).get("subjects", {})
        if (subjects.get(target, {}).get("warnings")
                or severe_regression(parent, candidate.candidate_id)):
            return dict(mode="stalled", available=False, target=target, reference=ref,
                        retained_reference=ref, label="Inspect the saved fit · " + target,
                        reason="Check numerical warnings before testing more shared controls.")
        capacity = describe(value)
        if (capacity["available"]
                and capacity["demand"].get(target, 0) > capacity["current_controls"]):
            return capacity_choice(value, target, reference=ref)
    earlier = [r for r in saved[:-1] if r[3]]
    # Independent branches may share a seed. Their chronological order does not
    # describe progress from the field that initialized this trial.
    start = starting_reference(parent, candidate.candidate_id)
    previous = earlier[-1][2] if earlier else None
    if start and start["target"] == target:
        previous = inspected_start(start)
    diagnosis = diagnose(snapshot, value, ref, previous)
    strategy = guided.record(parent).get("strategy") or {}
    optimization = strategy.get("optimization") or {}
    step = strategy.get("common_model_step") or (
        optimization if optimization.get("version") == EFFORT_VERSION
        and optimization.get("common_model") is True else None)
    if step and start and previous and not feedback and not diagnosis:
        return dict(mode="feedback", available=True, target=target, reference=ref,
                    review_reference=ref,
                    label="Compare with the previous common-model fit · " + target,
                    reason="Tell us whether this continuation improved the shape before "
                    "another continuation. Your earlier suitable individual fit stays saved.")
    progress_event = current_progress_feedback(snapshot, parent, ref, feedback)
    progress = progress_event["outcome"] if progress_event else None
    stalled = bool(step and progress in {"same", "worse"})
    can_rate_start = bool(start and previous == start)
    prior_steps = [(guided.record(p).get("strategy") or {}) for p, _, _, _ in saved]
    iteration_tests = sum(bool(s.get("common_model_step") or
        (s.get("optimization") or {}).get("common_model")) for s in prior_steps)
    recommendation = recommend(diagnosis, capped=iteration_limited(candidate),
        iteration_tests=iteration_tests,
        density_tested=any(t["kind"] == "capacity" for _, t in tests),
        veto=progress in {"same", "worse", "unsure"} or (not progress and not can_rate_start))
    if recommendation and recommendation["kind"] == "capacity" and rejected:
        choice = capacity_choice(value, target, reference=ref, diagnosis=diagnosis)
        if choice["available"] and not choice["capacity_request"].get("bounded"):
            choice.update(reason=recommendation["reason"], expected=recommendation["expected"])
        return choice
    if recommendation and recommendation["kind"] == "detail":
        if is_common_check(guided.record(parent)) and parent.visual_reviews.get(
                candidate.candidate_id) is False:
            return candidate_preview(snapshot, parent, target, value, ordinary_basis=True)
        return dict(mode="feedback", available=True, target=target, reference=ref,
                    review_reference=ref, diagnosis=diagnosis,
                    label="Review saved common-model fit · " + target,
                    reason="Record whether this common result is suitable before testing a "
                           "finer attachment width.")
    if recommendation and recommendation["kind"] in {"inspect", "stalled"}:
        accepted = recommendation["kind"] == "inspect"
        retained = diagnosis["accepted"] if accepted else ref
        retained_number = (diagnosis["accepted_test_number"] if accepted else
                           guided.record(parent)["screen_trials_spent"])
        title = "Inspect accepted individual fit" if accepted else "Inspect retained common fit"
        return dict(mode="stalled", available=False, target=target, reference=ref,
                    diagnosis=diagnosis, retained_reference=retained,
                    retained_test_number=retained_number,
                    label=f"{title} · Test {retained_number} · {target}",
                    reason=recommendation["reason"])
    if not diagnosis:
        from diffeoforge.guided_feedback import region_state

        regions, _ = region_state(parent, candidate.candidate_id, target)
        if any(row.get("purpose", "problem") == "problem" for row in regions):
            return dict(mode="stalled", available=False, target=target, reference=ref,
                        retained_reference=ref, retained_test_number=guided.record(parent)[
                            "screen_trials_spent"], bounded_exhausted=True,
                        label="Inspect the saved marked areas · " + target,
                        reason="There is no comparable measurement of improvement at the open "
                               "marks. Inspect their saved overlay before another fit.")
    if not iteration_limited(candidate) or stalled or iteration_tests >= 2:
        from diffeoforge.guided_feedback import verify_reference
        from diffeoforge.pilot_common_diagnosis import accepted_reference

        retained = step["reference"] if stalled else ref
        retained_number = guided.record(verify_reference(retained))["screen_trials_spent"]
        return dict(mode="stalled", available=False, target=target, reference=ref,
                    retained_reference=retained, retained_test_number=retained_number,
                    accepted_reference=accepted_reference(value, target),
                    label=f"Inspect retained common fit · Test {retained_number} · {target}",
                    reason="This shared-model result stopped or did not improve. Open the "
                           "retained common fit and review the remaining mismatch.")
    if progress != 'better' or not progress_event.get('event_hash'):
        if not can_rate_start:
            return dict(mode="stalled", available=False, target=target, reference=ref,
                        retained_reference=ref,
                        retained_test_number=guided.record(parent)["screen_trials_spent"],
                        label="Inspect the remaining mismatch · " + target,
                        reason="This trial has no reviewed starting fit for a progress comparison. "
                               "The available measurements do not support another short run. "
                               "Inspect the saved fit against the original.")
        return dict(mode="feedback", available=True, target=target, reference=ref,
                    review_reference=ref, diagnosis=diagnosis,
                    requested_comparison=start,
                    label="Review progress from the starting fit · " + target,
                    reason="Compare this result with its starting fit to judge what changed. "
                           "You can record an improvement and still request more work.")
    from diffeoforge.pilot_iteration_accounting import branch_total, total

    recorded = total(candidate.metrics)
    previous = branch_total(parent, candidate)
    return dict(mode="continue", available=True, target=target, reference=ref,
                diagnosis=diagnosis,
                expected=(recommendation or {}).get("expected"),
                additional_iterations=ITERATIONS, previous_iterations=previous,
                previous_recorded_iterations=recorded,
                human_feedback=dict(reference=ref, event_hash=progress_event['event_hash'],
                                    outcome=progress),
                label=f"Continue common-model fit from {label} · +{ITERATIONS} · {target}",
                reason=(f"Saved-field branch: {previous} iterations; the last native counter "
                        f"is {candidate.metrics['final_iteration']} and the older branch "
                        f"summary recorded {recorded}. Historical counters remain unchanged. "
                        if previous != recorded else "")
                + ((recommendation["reason"] + " ") if recommendation else
                   "Accepted-shape comparison is unavailable; this is an optional capped "
                   "continuation, not an automatic diagnosis. ")
                + f"Keep the saved field and common settings. Up to {ITERATIONS} new "
                f"iterations ({previous} already recorded); optimizer history restarts. "
                "Earlier suitable fits and common approvals remain saved.")


def _capacity_status(tested, target, diagnosis=None, *, snapshot=None, value=None):
    from diffeoforge.guided_feedback import reference

    if snapshot is not None and value is not None:
        from diffeoforge.pilot_common_candidate import preview

        return preview(snapshot, tested, target, value)
    other = tested.candidates[0]
    if other.status != "completed":
        return dict(mode="prepared", available=False, target=target, diagnosis=diagnosis,
            label="Complete the prepared control-point comparison · " + target,
            reason="A separate capacity test is already prepared or running. Use its "
                   "normal Run/check controls; another test is not prepared automatically.")
    try:
        tested_ref = reference(tested, other.candidate_id)
    except ValueError:
        return dict(mode="stalled", available=False, target=target, diagnosis=diagnosis,
            label="Inspect the saved control-point comparison · " + target,
            reason="The saved capacity test has no complete technically valid field. "
                   "Inspect its retained result and checks; it is not repeated automatically.")
    return dict(mode="review" if other.candidate_id not in tested.visual_reviews else "stalled",
        available=other.candidate_id not in tested.visual_reviews, target=target,
        reference=tested_ref, diagnosis=diagnosis, comparison_kind="capacity",
        test_number=guided.record(tested)["screen_trials_spent"],
        label="Review saved control-point comparison · " + target,
        reason="This separate capacity test already exists. Inspect it and, if suitable, "
               "explicitly adopt its settings as a shared-model revision. Earlier shape "
               "and common-model approvals stay saved under their original protocol.")


def apply_plan(snapshot, proposed, plan, context, *, adopting=False):
    """Prepare the selected common test without transferring anatomical approval."""
    choice = preview(snapshot, context, proposed["target"], value=proposed["marker"],
                     adopting=adopting)
    if not choice or choice["mode"] == "fresh":
        return plan
    if choice["mode"] == "broad_detail":
        from diffeoforge.pilot_multiscale_study import adopted_family, apply

        value = proposed["marker"]
        return apply(plan, snapshot, value, model=adopted_family(value))
    if choice["mode"] == "basis":
        from diffeoforge.pilot_common_basis import apply

        return apply(plan, choice, proposed["marker"]["protocol"])
    if choice["mode"] == "accepted_warm":
        from diffeoforge.pilot_common_warm_start import apply

        return apply(plan, choice, proposed["marker"]["protocol"])
    if choice["mode"] == "candidate_refine":
        from diffeoforge.pilot_common_candidate import apply

        return apply(plan, choice)
    if choice["mode"] not in {"continue", "capacity", "fresh_capacity"}:
        raise ValueError(choice["reason"])
    if choice.get("capacity_request"):
        from diffeoforge.pilot_common_capacity import apply

        return apply(plan, choice)
    state = plan["strategy"]
    if choice.get("diagnosis"):
        state["common_diagnosis_test"] = dict(version="accepted-shape-common-test-v1",
            kind="capacity" if choice["mode"] == "capacity" else "iterations",
            accepted=choice["diagnosis"]["accepted"], seed=choice["reference"],
            protocol=deepcopy(proposed["marker"]["protocol"]), additional_iterations=120,
            approval_transferred=False)
    if choice["mode"] == "capacity":
        state.update(baseline=choice["reference"], anchor=choice["reference"],
                     control_basis=choice["reference"], initialization="nested")
        plan.update(phase="refine", goal="density", values=dict(choice["reference"]["values"],
            initial_control_point_spacing=choice["reference"]["values"][
                "initial_control_point_spacing"] * .8))
        return plan
    state.update(baseline=choice["reference"], anchor=choice["reference"],
                 common_model_step=dict(version=VERSION, reference=choice["reference"],
                     protocol=deepcopy(proposed["marker"]["protocol"]),
                     additional_iterations=choice["additional_iterations"],
                     previous_iterations=choice["previous_iterations"],
                     human_feedback=deepcopy(choice['human_feedback']),
                     approval_transferred=False))
    plan.update(phase="refine", goal="common_continue")
    return plan


def _diagnostic_tests(snapshot, target, value):
    """Read bound history; navigating to an earlier fit cannot reset the experiment budget."""
    result, seen = [], set()
    for entry in [*guided.record(snapshot)["history"], None]:
        parent = snapshot
        if entry:
            root = Path(entry["directory"])
            if sha256_file(root / study.STUDY_MANIFEST) != entry["manifest_sha256"]:
                raise ValueError("Common diagnostic history changed")
            parent = study.load_reference_calibration_study(root)
        if parent.study_directory in seen:
            continue
        seen.add(parent.study_directory)
        info = guided.record(parent)
        strategy = info.get("strategy") or {}
        marker = strategy.get("common_diagnosis_test")
        capacity = strategy.get("common_capacity_request")
        if capacity:
            marker = dict(kind="capacity", protocol=capacity["protocol"], accepted=next(
                (dict(r, target=r["filename"]) for r in capacity["reviews"]
                 if r["filename"] == target), {}))
        accepted = next((r for r in value["reviews"] if r["filename"] == target), None)
        if (marker and info["target"] == target and marker["protocol"] == value["protocol"]
                and marker["accepted"]["directory"] == (accepted or {}).get("directory")):
            result.append((parent, marker))
    return result


def matches_review_handoff(info, parent):
    """Keep the original ledger and any newly approved specimen we just left."""
    from diffeoforge.pilot_form_progress import compatible, is_common_check

    prior = guided.record(parent)
    value = info["strategy"]["form_progress"]
    if value != (prior.get("strategy") or {}).get("form_progress"):
        return False
    expected = prior["approved"]
    # A same-specimen refinement carries the saved rows unchanged. After a
    # deferral, the previous study may have gained its own review *after*
    # its immutable manifest was written. Bind exactly this one extra row.
    if (prior["target"] != info["target"] and prior["origin"] == info["origin"]
            and value["stage"] == "model" and is_common_check(prior)
            and parent.plan.pilot_subject_count == 1 and len(parent.candidates) == 1
            and not any(r["filename"] == prior["target"] for r in expected)):
        cid = parent.candidates[0].candidate_id
        if _reviewed_common_fit(parent, cid):
            row = guided._approved_record(parent, cid)
            if row["filename"] == prior["target"] and compatible(row, value["protocol"]):
                expected = [*expected, row]
    return info["approved"] == expected


def verify_diagnostic(info, record, manifest, root):
    from diffeoforge.guided_feedback import verify_reference

    marker = info["strategy"]["common_diagnosis_test"]
    accepted, seed = (verify_reference(marker[k]) for k in ("accepted", "seed"))
    expected_goal = "density" if marker["kind"] == "capacity" else "common_continue"
    old = guided.record(seed)
    value = info["strategy"]["form_progress"]
    approved_row = next((r for r in value["reviews"] if r["filename"] == info["target"]), {})
    approved_ref = dict(approved_row)
    if approved_ref:
        approved_ref["target"] = approved_ref.pop("filename")
    seed_row = dict(marker["seed"])
    seed_row["filename"] = seed_row.pop("target")
    from diffeoforge.pilot_form_progress import compatible

    if (marker["version"] != "accepted-shape-common-test-v1"
            or marker["kind"] not in {"iterations", "capacity"}
            or marker["additional_iterations"] != 120 or record["iterations"] != 120
            or marker["approval_transferred"] is not False or info["goal"] != expected_goal
            or accepted.visual_reviews.get(marker["accepted"]["candidate_id"]) is not True
            or marker["accepted"] != approved_ref
            or not compatible(seed_row, value["protocol"])
            or any(r["target"] != info["target"] for r in (marker["accepted"], marker["seed"]))
            or any(origin != info["origin"] for origin in
                   (guided.record(accepted)["origin"], old["origin"]))
            or value["protocol"] != marker["protocol"]
            or record.get("regional_objective")
            or record.get("refinement", {}).get("reference") != marker["seed"]):
        raise ValueError("Accepted-shape comparison must preserve its bound source and allowance")
    previous = info["strategy"]["previous"]
    parent = study.load_reference_calibration_study(Path(previous["directory"]))
    if not matches_review_handoff(info, parent):
        raise ValueError("Common diagnostic test changed saved approvals or protocol")
    current_config = physics(load_config(study._safe_study_path(
        root, manifest["source_config"]["copy"])))
    original_config = physics(load_config(next(c for c in seed.candidates
        if c.candidate_id == marker["seed"]["candidate_id"]).config_path))
    if marker["kind"] == "capacity":
        for config in (current_config, original_config):
            config["model"]["deformation"].pop("initial_control_point_spacing", None)
    if current_config != original_config:
        raise ValueError("Common diagnostic test changed unrelated model or numerical settings")


def physics(config):
    model, optimization = deepcopy(config["model"]), deepcopy(config["optimization"])
    for key in ("initial_control_points", "initial_momenta", "initial_momenta_subjects"):
        model["deformation"].pop(key, None)
    optimization.pop("max_iterations", None)
    return dict(model=model, optimization=optimization, runtime=config["runtime"])


def verify(info, record, manifest, root):
    from diffeoforge.guided_feedback import verify_reference
    from diffeoforge.guided_progress import iteration_limited
    from diffeoforge.pilot_common_review import seed_outcome
    from diffeoforge.pilot_form_progress import compatible
    from diffeoforge.pilot_iteration_accounting import branch_total, total
    from diffeoforge.reference_attachment_comparison import ITERATIONS

    marker = info["strategy"]["common_model_step"]
    ref = marker["reference"]
    parent = verify_reference(ref)
    candidate = next(c for c in parent.candidates if c.candidate_id == ref["candidate_id"])
    row = dict(ref)
    row["filename"] = row.pop("target")
    config = load_config(study._safe_study_path(root, manifest["source_config"]["copy"]))
    previous = (total(candidate.metrics) if marker["version"] == LEGACY_VERSION
                else branch_total(parent, candidate))
    if marker['version'] == VERSION:
        human = marker.get('human_feedback') or {}
        event = next((e for e in study._load_events(parent.study_directory)
            if e.get('event_hash') == human.get('event_hash')
            and e['event'] == 'guided_fit_feedback'), None)
        if (not event or human.get('reference') != ref or event['current'] != ref
                or human.get('outcome') != 'better' or seed_outcome(event) != 'better'):
            raise ValueError('A common continuation needs its bound explicit Better feedback')
    if (marker["version"] not in {LEGACY_VERSION, PREVIOUS_VERSION, VERSION}
            or marker["approval_transferred"] is not False
            or marker["protocol"] != info["strategy"]["form_progress"]["protocol"]
            or not compatible(row, marker["protocol"]) or not iteration_limited(candidate)
            or marker["previous_iterations"] != previous
            or marker["additional_iterations"] != ITERATIONS or record["iterations"] != ITERATIONS
            or config["optimization"]["max_iterations"] != ITERATIONS
            or info["goal"] != "common_continue" or info["phase"] != "refine"
            or info["target"] != ref["target"] or parent.plan.pilot_subject_count != 1
            or guided.record(parent)["origin"] != info["origin"]
            or record.get("regional_objective") or info["strategy"].get("regional_recipe")
            or record["refinement"].get("initialization") != "learned"
            or record["refinement"]["reference"] != ref
            or info["strategy"].get("baseline") != ref
            or manifest["plan"]["baseline_effective_values"] != ref["values"]
            or physics(config) != physics(load_config(candidate.config_path))):
        raise ValueError("Common-model successor must retain the exact saved field and protocol")
