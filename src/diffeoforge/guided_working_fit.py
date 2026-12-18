"""Explicitly work from an inspected saved field without rewriting its study."""

from time import time_ns

from diffeoforge import guided_feedback as feedback
from diffeoforge import reference_calibration_study as study


def save(directory, identifier, decision):
    snapshot = study.load_reference_calibration_study(directory)
    if (decision.get("expected_starting_choice") is not None
            and feedback.starting_fit_choice(snapshot, identifier)
            != decision["expected_starting_choice"]):
        raise ValueError("The starting-fit decision changed; reopen the current choice.")
    ref = decision["reference"]
    feedback._same_source(snapshot, ref)
    if ref not in [r["reference"] for r in feedback.choices(snapshot, identifier)]:
        raise ValueError("Choose an inspected fit from this form's saved history")
    target = ref["target"]
    scope = decision.get("display_scopes", {}).get(target)
    if decision.get("inspected_subjects") != [target] or not isinstance(scope, str) or not scope:
        raise ValueError("Inspect this exact original and saved reconstruction before continuing")
    from diffeoforge.pilot_regions import validate

    rows = decision["problem_regions"]
    if set(rows) - {target}:
        raise ValueError("Only this inspected form's areas can be edited")
    manifest = study._verify_manifest(snapshot.study_directory)
    validate(rows, {r["filename"]: r["sha256"] for r in manifest["inputs"]["subjects"]})
    from diffeoforge.reconstruction_feedback import verify_review_regions

    if any(r.get("reconstruction") for rr in rows.values() for r in rr):
        parent = feedback.verify_reference(ref)
        candidate = next(c for c in parent.candidates if c.candidate_id == ref["candidate_id"])
        inherited, _ = feedback.region_state(snapshot, identifier, target)
        verify_review_regions(parent, candidate, rows, previous_regions={target: inherited})
    study._append_event(snapshot.study_directory, "guided_starting_fit_selected", dict(
        reference=ref, editing_candidate_id=identifier, problem_regions=rows,
        inspected_subjects=[target], display_scopes={target: scope},
        region_edit=dict(version=2, recorded_at=time_ns(), cleared=[] if rows else [target]),
        anatomical_approval_created=False, optimizer_started=False))
    return study.load_reference_calibration_study(directory)


def edits(snapshot, identifier, target):
    """Validate new working-copy edits independently from fit-quality feedback."""
    for event in study._load_events(snapshot.study_directory):
        if (event["event"] != "guided_starting_fit_selected" or "region_edit" not in event
                or event.get("editing_candidate_id") != identifier):
            continue
        ref = event["reference"]
        feedback._same_source(snapshot, ref)
        if (ref["target"] != target or event["inspected_subjects"] != [target]
                or not event["display_scopes"].get(target)
                or event["anatomical_approval_created"] is not False
                or event["optimizer_started"] is not False):
            raise ValueError("Saved working-fit area identity changed")
        from diffeoforge.pilot_regions import validate

        manifest = study._verify_manifest(snapshot.study_directory)
        rows = validate(event["problem_regions"], {
            r["filename"]: r["sha256"] for r in manifest["inputs"]["subjects"]})
        cleared = event["region_edit"]["cleared"]
        if set(rows) - {target} or cleared != ([] if rows else [target]):
            raise ValueError("Invalid working-fit area edit")
        yield event["region_edit"]["recorded_at"], rows.get(target, []), target in cleared


def _interrupted_comparison(snapshot, reference, marks):
    """A failed comparison did not test a different attachment method."""
    from diffeoforge.pilot_adaptive_run import marker

    record = getattr(snapshot, "attachment_comparison", None) or {}
    bounded = marker(record)
    if not bounded or bounded["seed_reference"] != reference:
        return False
    if (record["guided"].get("feedback") or {}).get("regions") != marks:
        return False
    end = next((e for e in reversed(study._load_events(snapshot.study_directory))
                if e["event"] == "adaptive_fit_finished"), None)
    return bool(end and end["best_reference"] == reference and not end["held_iterations"]
                and end["reason"].startswith("The next controlled stage could not be prepared"))


def inputs(snapshot, identifier, context, *, verified=None):
    from diffeoforge.guided_search import inputs as search_inputs

    feedback.require_starting_fit_choice(snapshot, identifier)
    data = dict(verified) if verified is not None else search_inputs(
        snapshot, identifier, context, allow_continuation=False)
    data.pop("_regional_continuation_preview", None)
    data["references"] = dict(data["references"])
    ref = data["anchor"]
    if not ref:
        raise ValueError("Choose a saved starting fit first")
    parent = feedback.verify_reference(ref)
    data["retry_comparison"] = _interrupted_comparison(snapshot, ref, data["regions"])
    candidate = next(c for c in parent.candidates if c.candidate_id == ref["candidate_id"])
    # Keep the full search history/marks, but measure and plan from the selected
    # geometry. A newer failed result is neither the current seed nor its quality.
    context = dict(context, feedback={**context["feedback"], ref["candidate_id"]: {}})
    data.update(current=candidate, current_reference=ref, baseline=ref,
                required_starting_reference=ref,
                severe=feedback.severe_regression(parent, ref["candidate_id"]), context=context)
    data["references"][ref["directory"]] = parent
    from diffeoforge.regional_continuation import prepare_preview

    data["_regional_continuation_preview"] = prepare_preview(parent, ref["candidate_id"], data)
    return parent, data


def propose(parent, request, data):
    from diffeoforge.guided_search import propose as search_proposal

    ref = data["anchor"]
    result = search_proposal(parent, ref["candidate_id"], request, data,
                             follow_density_successors=False)
    if (result["available"] and (result.get("initialization_reference") != ref
            or result.get("initialization") not in {"learned", "nested", "residual"})):
        return dict(result, available=False, blocked_reason=
            "This adjustment cannot retain the selected saved field. Choose a compatible "
            "adjustment or inspect another starting fit; no fresh restart is prepared.")
    if (result["available"] and result["initialization"] == "nested"
            and parent.attachment_comparison.get("regional_objective")):
        from diffeoforge.config import load_config
        from diffeoforge.regional_fit import read_plan

        plan = read_plan(load_config(data["current"].config_path))
        if not plan or plan.get("residual"):
            return dict(result, available=False, blocked_reason=
                "This fit includes a preserved regional field. Use Improve marked areas "
                "to continue the complete deformation.")
    return result


def trial(snapshot, identifier, request):
    from diffeoforge.guided_strategy import state

    parent, data = inputs(snapshot, identifier, state(snapshot))
    return propose(parent, request, data)
