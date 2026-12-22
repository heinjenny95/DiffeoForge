"""An explicit Better review may select that same fit for the next protected test."""

from diffeoforge import guided_feedback as feedback
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.pilot_form_progress import is_common_check


def reviewed_reference(snapshot, identifier):
    """Call on the inspection worker. Never offer this for a common or accepted result."""
    from diffeoforge.desktop.pilot_adaptive_display import local_scope

    info = guided.record(snapshot)
    # This shortcut prepares a *standard* correction. A local comparison keeps
    # its existing search and budget until a different test is explicitly chosen.
    if (not info or not info.get("target") or info["phase"] == "joint"
            or local_scope(info)
            or is_common_check(info) or not snapshot.attachment_comparison.get("regional_objective")
            or len(snapshot.candidates) != 1 or snapshot.plan.pilot_subject_count != 1
            or any(snapshot.visual_reviews.values())
            or (snapshot.study_directory / "fit-search-latest.json").exists()):
        return None
    try:
        return feedback.reference(snapshot, identifier)
    except ValueError:
        # Keep the ordinary review available if this field cannot be reused.
        return None


def select_reviewed_fit(root, identifier, inspected_reference, review):
    """Use the ordinary serialized selection and its conflict checks after explicit consent."""
    with study.calibration_verification_scope():
        snapshot = study.load_reference_calibration_study(root)
        ref = reviewed_reference(snapshot, identifier)
        if (not ref or inspected_reference != ref
                or snapshot.visual_reviews.get(identifier) is not False
                or review.get("approved") or review.get("cleared_region_subjects")):
            raise ValueError("The reviewed fit changed. Reopen the current review.")
        target = ref["target"]
        marks = review["problem_regions"]
        scopes = review["display_scopes"]
        events = study._load_events(snapshot.study_directory)
        latest = events[-1]
        blocked = {"alignment", "topology", "view", "gap", "position"}
        if (latest["event"] != "guided_fit_feedback" or latest["outcome"] != "better"
                or latest["current"] != ref or latest.get("common_review")
                or latest.get("symptom") in blocked
                or latest.get("problem_regions") != marks or latest["display_scopes"] != scopes
                or list(review["reviewed_subjects"]) != [target] or not scopes.get(target)
                or set(marks) != {target} or not marks[target]
                or any(row.get("purpose", "problem") != "problem" or row.get("symptom") in blocked
                       for row in marks[target])
                or feedback.region_state(snapshot, identifier, target) != (marks[target], False)):
            raise ValueError("The saved review or areas changed. Review the current fit.")
        pending = feedback.starting_fit_choice(snapshot, identifier)
        if pending and pending["latest"] != ref:
            raise ValueError("The fit awaiting a decision changed. Reopen the current review.")
        decision = dict(reference=ref, inspected_subjects=[target], display_scopes=scopes,
                        problem_regions=marks, expected_starting_choice=pending)
    # A new verification scope is required after writing to the journal.
    guided.next_action(root, "adaptive_working_start", identifier, goal=decision)
    return True


def prepare_selected_correction(window, view, request):
    """Consume only an exact, freshly available protected preparation. Never click Run."""
    ref, regions = request
    identifier = ref["candidate_id"]
    snapshot, guidance = view.snapshot, view.guidance or {}
    goal = window._guided_footer_goal or {}
    proposal = goal.get("goal") if isinstance(goal, dict) else None
    row = (guidance.get("feedback") or {}).get(identifier) or {}
    if (guidance.get("matched_manual_correction")
            or window._prepared_view is not view or window._snapshot is not snapshot
            or window._worker is not None or window._view_closed or window._view_loading
            or window._restoring_search or window._review_saving
            or window.study_directory != snapshot.study_directory
            or window._guided_footer_action != (
                snapshot.study_directory, "adaptive_bounded_fit", identifier)
            or not isinstance(proposal, dict) or proposal.get("reference") != ref
            or proposal.get("regions") != regions or not proposal.get("bounded_fit_available")
            or row.get("selected") != ref or row.get("starting_fit_choice")
            or row.get("problem_regions", {}).get(ref["target"]) != regions
            or guidance.get("qualification_pending") or guidance.get("guard_failures")
            or snapshot.visual_reviews.get(identifier) is not False
            or window.next_step_button.isHidden() or not window.next_step_button.isEnabled()):
        return False
    window._perform_final_next_step()
    return True
