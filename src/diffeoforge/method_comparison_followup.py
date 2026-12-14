"""An inspected, unresolved method pair may inform another form without approval."""

from diffeoforge import reference_guided_pilot as guided


def _matching_screen(snapshot):
    """Only a same-specimen, same-settings screen can be inspected as one pair."""
    from diffeoforge.guided_strategy import _candidate

    info = guided.record(snapshot)
    record = snapshot.attachment_comparison or {}
    methods = record.get("methods", {})
    candidates = snapshot.candidates
    if (
        not info
        or info.get("version") != guided.ADAPTIVE_VERSION
        or info.get("phase") != "screen"
        or info.get("goal")
        or record.get("regional_objective")
        or record.get("refinement")
        or record.get("early_density_comparison")
        or len(candidates) != 2
        or snapshot.plan.pilot_subject_count != 1
        or {c.candidate_id for c in candidates} != set(methods)
        or set(methods.values()) != {"current", "varifold"}
    ):
        return False
    values = [c.values for c in snapshot.current_stage.candidates]
    if len(values) != 2 or any(v != snapshot.plan.effective_values for v in values):
        return False
    try:
        for candidate in candidates:
            _candidate(snapshot, candidate.candidate_id, allow_unreviewed=True)
    except ValueError:
        return False
    return True


def screen_references(snapshot):
    """Bind the two displayed methods to their own recorded runs, without rating them."""
    from diffeoforge.guided_feedback import reference

    if not _matching_screen(snapshot):
        return None
    return {c.candidate_id: reference(snapshot, c.candidate_id) for c in snapshot.candidates}


def verify_paired_preview(snapshot, evidence):
    """Check both display scopes and the exact pair again under the transition lock."""
    refs = screen_references(snapshot)
    scopes = evidence.get("display_scopes") if isinstance(evidence, dict) else None
    if (not refs or not isinstance(scopes, dict) or set(scopes) != set(refs)
            or any(scope not in ("preview", "original") for scope in scopes.values())
            or evidence != dict(references=refs, display_scopes=scopes)):
        raise ValueError("Reopen the method comparison and wait for both matching previews.")
    return refs


def provisional_comparison(snapshot, *, context=None):
    """Read scalar/history metadata only; this preview never prepares or runs a fit."""
    from diffeoforge.guided_feedback import inspected
    from diffeoforge.guided_strategy import _context

    info = guided.record(snapshot)
    unavailable = dict(
        eligible=False,
        available=False,
        target=None,
        tested=[],
        explanation="Inspect both complete, technically valid method fits first.",
    )
    if not _matching_screen(snapshot) or not all(
        inspected(snapshot, c.candidate_id) for c in snapshot.candidates
    ):
        return unavailable
    cases = context["cases"] if context is not None else _context(snapshot)[0]
    tested = {c["target"] for c in cases} | {info["target"]}
    order = info["pilot_order"]
    target = next((name for name in order if name not in tested), None)
    return dict(
        eligible=True,
        available=target is not None,
        target=target,
        tested=[name for name in order if name in tested],
        explanation=(
            "Compare coarse method behaviour on another selected diverse form. "
            "This does not approve either fit or add suitable coverage; the current "
            "fits and marks stay saved. Preparing starts no fit."
            if target
            else "All selected forms have already been screened. Choose an inspected "
            "starting method and refine the marked problems on this form, or inspect "
            "the saved alternatives. No additional comparison was prepared."
        ),
    )
