"""Prepare a separate correction from a saved choice after a stopped adaptive fit."""

from copy import deepcopy
from pathlib import Path

from diffeoforge import guided_working_fit
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.mesh import sha256_file


def _verified(snapshot, identifier):
    """Only an explicit post-stop selection can bind the next preparation."""
    from diffeoforge.reference_qualification_resume import pending

    mark = adaptive.marker(snapshot.attachment_comparison)
    if (not mark or len(snapshot.candidates) != 1
            or snapshot.candidates[0].candidate_id != identifier
            or snapshot.candidates[0].status != "interrupted" or pending(snapshot)):
        return None
    root = snapshot.study_directory
    pointer = root / "fit-search-latest.json"
    if pointer.exists() or pointer.is_symlink():
        return None
    events = study._load_events(root)
    end = adaptive._current_finish(events)
    if not end or events[-1]["event"] != "guided_starting_fit_selected":
        return None
    choice = events[-1]
    if (choice.get("editing_candidate_id") != identifier or not choice.get("region_edit")
            or any(e["event"] != "guided_starting_fit_selected"
                   for e in events[events.index(end) + 1:])):
        return None
    attempts = [e for e in events if e.get("candidate_id") == identifier
                and e["event"] in {"candidate_started", "candidate_interrupted"}]
    if (len(attempts) < 2 or attempts[-2]["event"] != "candidate_started"
            or attempts[-1]["event"] != "candidate_interrupted"
            or attempts[-1]["sequence"] >= end["sequence"]
            or any(e.get("stage_id") != snapshot.current_stage.stage_id
                   or e.get("attempt") != snapshot.candidates[0].attempts for e in attempts[-2:])
            or attempts[-1].get("phase") == "qualification"
            or attempts[-1].get("completed_native_fit")):
        raise ValueError("Check the interrupted attempt before preparing a new correction.")
    _, state, context = adaptive._context(mark)
    if (not state.active or state.active["plan"] != mark["plan"]
            or state.held != mark["plan"]["iterations"]
            or state.active["binding"] != adaptive._child_binding(snapshot, mark)
            or adaptive._can_resume_checks(snapshot, mark, state, end)):
        raise ValueError("The interrupted attempt cannot be verified. Check the saved fit.")
    retained = adaptive.finished_reference(snapshot)
    target = context["target"]
    if (not retained or choice["reference"] != retained or retained["target"] != target
            or context["methods"] != [retained["method"]]):
        raise ValueError("Select the retained fit for this specimen before preparing a correction.")
    edits = list(guided_working_fit.edits(snapshot, identifier, target))
    if not edits or edits[-1][0] != choice["region_edit"]["recorded_at"]:
        raise ValueError("Review and save the marked areas on the retained fit.")
    _, marks, cleared = edits[-1]
    recipe = context["strategy"]["regional_recipe"]
    if cleared or not adaptive.eligible(dict(goal=context["goal"], regions=marks,
                                            regional_recipe=recipe, reference=retained)):
        raise ValueError("Mark at least one surface area to improve before preparing a correction.")
    if (marks != context["feedback"]["regions"] and
            (recipe.get("protected_capture") or recipe.get("previous_focus_regions"))):
        raise ValueError("Restore the original marks before repeating this capture.")
    offer = dict(selection_sha256=choice["event_hash"], previous_head=state.head,
                 interrupted_sha256=end["event_hash"], marks_sha256=policy.digest(marks),
                 preparation_sha256=state.baseline["preparation_sha256"])
    return offer, context, retained, marks


def preview(snapshot, identifier):
    try:
        verified = _verified(snapshot, identifier)
    except InterruptedError:
        raise
    except ValueError as exc:
        return dict(blocked_reason=str(exc))
    except (OSError, KeyError, TypeError, StopIteration):
        return dict(blocked_reason="Cannot verify the saved fit. Reopen the pilot to check it.")
    return verified[0] if verified else None


def plan(snapshot, identifier, expected):
    """Revalidate the selected field and latest edit under the normal transition lock."""
    from diffeoforge.guided_feedback import verify_reference
    from diffeoforge.pilot_recovery import capture

    verified = _verified(snapshot, identifier)
    if not verified or verified[0] != expected:
        raise ValueError("The saved choice changed. Reopen the pilot before preparing another fit.")
    offer, original, ref, marks = verified
    source = Path(original["source_directory"])
    if sha256_file(source / study.STUDY_MANIFEST) != original["source_manifest_sha256"]:
        raise ValueError("The pilot source changed")
    guided.verify_approvals(original["approved"])
    info = guided.record(snapshot)
    previous = dict(directory=str(snapshot.study_directory),
                    manifest_sha256=sha256_file(snapshot.study_directory / study.STUDY_MANIFEST))
    strategy = deepcopy(original["strategy"])
    strategy.update(previous=previous, preference=None, baseline=ref, anchor=ref, control_basis=ref)
    feedback = deepcopy(original["feedback"])
    if marks != feedback["regions"] or ref != original["seed_reference"]:
        # Never pass measurements for the initial marks to an edited objective.
        # Joint-surface preparations recapture both directions in adaptive.prepare.
        recipe = strategy["regional_recipe"]
        recipe.pop("capture_evidence", None)
        if recipe.get("joint_surface"):
            feedback = dict(regions=marks, regions_cleared=False)
        else:
            feedback = capture(verify_reference(ref), ref["candidate_id"], ref["target"],
                               regions=deepcopy(marks))
            feedback["regions_cleared"] = False
    history = [*info["history"], dict(previous, outcome="adaptive_restart_interrupted",
                                     interrupted_correction=offer)]
    return dict(source=study.load_reference_calibration_study(source), previous=snapshot,
                phase="refine", target=ref["target"], methods=(ref["method"],),
                values=deepcopy(ref["values"]), approved=deepcopy(original["approved"]),
                history=history, spent=info["screen_trials_spent"], goal=original["goal"],
                feedback=feedback, strategy=strategy)
