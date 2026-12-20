"""Choose one next step from verified, already permitted pilot actions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    role: str
    reason: str = ""


def repeated_selection(events, identifier, reference):
    """Only consecutive explicit saves of the same field AND areas count."""
    if len(events) < 2 or not identifier or not reference:
        return False
    last = events[-1]
    for event in events[-2:]:
        if (event.get("event") != "guided_starting_fit_selected"
                or event.get("editing_candidate_id") != identifier
                or event.get("reference") != reference
                or "problem_regions" not in event
                or event["problem_regions"] != last.get("problem_regions")
                or (event.get("region_edit") or {}).get("cleared")
                != (last.get("region_edit") or {}).get("cleared")):
            return False
    return True


def prepare(snapshot, guidance):
    """Read evidence on the preparation worker, never on a paint or chat event."""
    from diffeoforge import pilot_correction_history, pilot_input_review
    from diffeoforge import reference_calibration_study as study

    if guidance.get("bounded_adaptive"):
        guidance["correction_history"] = pilot_correction_history.summary(snapshot)
    direction = guidance.get("fit_direction") or {}
    common = guidance.get("common_recovery") or {}
    if common.get("mode") == "inspect_alignment" and len(snapshot.candidates) == 1:
        identifier = snapshot.candidates[0].candidate_id
        reference = common.get("reference")
    elif direction.get("mode") in {"inputs", "compare", "return", "blocked"}:
        identifier, reference = direction.get("identifier"), direction.get("current")
    else:
        return
    if not identifier or not reference:
        return
    if direction.get("mode") == "inputs" or common.get("mode") == "inspect_alignment":
        decision = pilot_input_review.status(snapshot, identifier, reference)
        if decision:
            guidance["input_review"] = dict(identifier=identifier, reference=reference,
                                            decision=decision)
    if repeated_selection(study._load_events(snapshot.study_directory), identifier, reference):
        guidance["repeated_selection"] = identifier


def decide(*, available, action, running=False, pending=False, preferred_retry=False,
           input_decision=None, repeated=False, duplicate=False, blocked="", common_reason=""):
    """Never infer permission to advance, rate, or run from an inspection or metric."""
    if running:
        return Decision("waiting")
    if "method" in available:
        return Decision("method")
    if "next" in available and (preferred_retry or action in {
            "fit_direction_choose_start", "adaptive_replace_failed_comparison"}):
        return Decision("next")
    if "review" in available and (pending or blocked):
        return Decision("review", blocked)
    if "next" in available:
        if action == "fit_direction_inputs" and input_decision == "needs_correction":
            return Decision("pause", "You flagged an input problem. Close the pilot and check "
                            "Data & engine before preparing a new pilot. This fit stays saved.")
        if action == "fit_direction_inputs" and input_decision == "aligned":
            if "adjust" in available:
                return Decision("adjust", "Alignment checked. Choose another adjustment or "
                                "revise the saved areas. No change was made to the fit.")
            return Decision("pause", "Alignment checked. No other adjustment is available "
                            "for this selection. Review the saved results before continuing.")
        if action == "common_retained" and "adjust" in available:
            # Keep the exact test number and the evidence against another common trial.
            return Decision("adjust", common_reason)
        if repeated and action in {"fit_direction_compare", "fit_direction_working",
                                   "fit_direction_inputs"}:
            if "adjust" not in available:
                return Decision("pause", "The same fit and areas were saved twice. No other "
                                "adjustment is available for this selection. You can still "
                                "review the saved fit or edit the areas.")
            return Decision("adjust", "The same fit and areas were saved twice. "
                            "Try a different adjustment.")
        return Decision("next")
    if "start" in available:
        if duplicate:
            return Decision("repeat", "The same starting fit, areas and settings previously "
                            "gave no retained improvement. Repeat only if intentional.")
        return Decision("start")
    if "work" in available:
        return Decision("work", "Review the saved starting fit and mark what still needs work.")
    if "review" in available:
        return Decision("review")
    return Decision("none")
