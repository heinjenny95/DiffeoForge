"""Visual review before an unstarted correction or after a stopped adaptive probe.

The numerical recommendation, reserved effort and latest search pointer stay
unchanged. A researcher may inspect a warning-bearing result without making
it a trusted numerical seed or writing to its frozen event stream.
"""

from pathlib import Path

from diffeoforge import guided_feedback
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.mesh import sha256_file
from diffeoforge.pilot_execution_recovery import LOCK, writer
from diffeoforge.reference_qualification_resume import pending


def _unstarted_lineage(snapshot, ref):
    """Follow only superseded, untouched preparations back to the same seed."""
    current = snapshot
    expected = guided.record(snapshot)["history"]
    while expected and expected[-1].get("outcome") == "adaptive_edit_prepared":
        link = expected[-1]
        root = Path(link["directory"])
        if (root.resolve() != root or root.is_symlink() or (root / LOCK).exists()
                or (root / "guided-transition-active.lock").exists()
                or (root / "fit-search-latest.json").is_symlink()
                or sha256_file(root / study.STUDY_MANIFEST) != link["manifest_sha256"]
                or study._read_json(root / "fit-search-latest.json", "replacement") != dict(
                    directory=str(current.study_directory),
                    manifest_sha256=sha256_file(current.study_directory / study.STUDY_MANIFEST))):
            raise ValueError("The previous correction changed. Reopen this pilot.")
        prior = study.load_reference_calibration_study(root)
        mark = adaptive.marker(prior.attachment_comparison)
        _, state, context = adaptive._context(mark)
        expected = expected[:-1]
        if (len(prior.candidates) != 1 or prior.candidates[0].status != "pending"
                or prior.candidates[0].attempts or state.stages or state.active or state.held
                or state.spent or context["seed_reference"] != ref
                or guided.record(prior)["history"] != expected
                or guided.record(prior)["screen_trials_spent"] + 1
                != guided.record(current)["screen_trials_spent"]):
            raise ValueError("Only an unused preparation of the same fit can be replaced.")
        current = prior
    return current


def _initial_source(snapshot, mark, ledger, state, context, *, preview):
    """Verify the immediate seed before launch or after a confirmed first cancellation."""
    root = snapshot.study_directory
    current = snapshot.candidates[0]
    ref = context["seed_reference"]
    info = guided.record(snapshot)
    if (snapshot.plan.pilot_subject_count != 1 or state.spent
            or state.contract.get("extension_of") or root.parent != ledger.parent
            or info["phase"] != "refine" or not info["history"]):
        return None
    original = _unstarted_lineage(snapshot, ref)
    original_info = guided.record(original)
    parent_root = Path(ref["directory"])
    previous = dict(directory=ref["directory"], manifest_sha256=ref["manifest_sha256"])
    pointer = parent_root / "fit-search-latest.json"
    if (parent_root == root or parent_root.is_symlink() or parent_root.resolve() != parent_root
            or (parent_root / LOCK).exists() or (parent_root / LOCK).is_symlink()
            or (parent_root / "guided-transition-active.lock").exists()
            or pointer.is_symlink() or original_info["strategy"].get("previous") != previous
            or context["initial_previous_directory"] != info["history"][-1]["directory"]
            or info["strategy"].get("previous") != {
                k: info["history"][-1].get(k) for k in previous}
            or info["history"] != context["history"]
            or not original_info["history"]
            or any(original_info["history"][-1].get(k) != v for k, v in previous.items())
            or mark["seed_reference"] != ref or mark["plan"]["seed"] != state.baseline
            or state.baseline["reference"] != ref
            or study._read_json(pointer, "prepared successor") != dict(
                directory=str(original.study_directory),
                manifest_sha256=sha256_file(original.study_directory / study.STUDY_MANIFEST))):
        return None
    parent = adaptive._snapshot(ref)
    earlier = guided.record(parent)
    candidate = next(c for c in parent.candidates if c.candidate_id == ref["candidate_id"])
    if (not earlier or parent.plan.pilot_subject_count != 1 or candidate.status != "completed"
            or not (earlier["origin"] == info["origin"] == context["source_directory"])
            or not (earlier["target"] == info["target"] == ref["target"] == context["target"])
            or earlier["screen_trials_spent"] + 1 != original_info["screen_trials_spent"]
            or context["spent"] + 1 != info["screen_trials_spent"]
            or current.candidate_id != ref["candidate_id"]):
        return None
    if not preview:
        field = native.inspect_start(parent, candidate.candidate_id,
                                     context["strategy"]["regional_recipe"])
        if (field["reference"] != ref or field["field_sha256"] != state.contract["seed_sha256"]
                or field["native_receipt_sha256"] != state.baseline["native_receipt_sha256"]):
            raise ValueError("The saved starting field or its native checks changed.")
    # The baseline receipt measures a starting point, not the parent's quality.
    return parent, candidate, ref, None


def _verified(snapshot, *, writing=False, preview=False):
    root = snapshot.study_directory
    mark = adaptive.marker(snapshot.attachment_comparison)
    if (not mark or len(snapshot.candidates) != 1
            or snapshot.candidates[0].status not in {"interrupted", "failed", "pending"}
            or adaptive._has_successor(root)
            or (not writing and ((root / LOCK).exists() or (root / LOCK).is_symlink()))):
        return None
    current = snapshot.candidates[0]
    events = study._load_events(root)
    if current.status == "pending":
        if (current.attempts or pending(snapshot)
                or [e["event"] for e in events] != ["study_created", "stage_prepared"]):
            return None
        ledger, state, context = adaptive._context(mark)
        if state.stages or state.active or state.held:
            return None
        return _initial_source(snapshot, mark, ledger, state, context, preview=preview)
    finish = adaptive._current_finish(events)
    if not finish or pending(snapshot):
        return None
    terminal = next((e for e in reversed(events) if e.get("candidate_id") == current.candidate_id
                     and e["event"] in {"candidate_started", "candidate_interrupted",
                                        "candidate_failed", "candidate_completed"}), None)
    if (not terminal or terminal["event"] != "candidate_" + current.status
            or terminal["sequence"] >= finish["sequence"]
            or terminal.get("stage_id") != snapshot.current_stage.stage_id
            or terminal.get("attempt") != current.attempts
            or terminal.get("phase") == "qualification" or terminal.get("completed_native_fit")):
        return None
    ledger, state, context = adaptive._context(mark)
    if not state.active or adaptive._can_resume_checks(snapshot, mark, state, finish):
        return None
    if (state.active["plan"] != mark["plan"] or state.held != mark["plan"]["iterations"]
            or state.active["binding"] != adaptive._child_binding(snapshot, mark)
            or finish.get("ledger") != str(ledger)
            or finish.get("contract_sha256") != policy.digest(state.contract)
            or finish.get("best_reference") != state.best_feasible.get("reference")
            or finish.get("held_iterations") != state.held or finish.get("spent") != state.spent):
        raise ValueError("The stopped adaptive stage no longer matches the saved action.")

    if len(state.stages) == 1:
        from diffeoforge.pilot_interrupted_correction import cancelled_attempt

        # There is no completed child yet. Keep the reservation intact and
        # review only the saved input of this exact, closed first attempt.
        if current.status != "interrupted" or current.attempts != 1 or len(events) < 5:
            return None
        created, prepared, start, stop, end, *choices = events
        if (created["event"] != "study_created" or prepared["event"] != "stage_prepared"
                or stop != terminal or end != finish
                or not cancelled_attempt(snapshot, current.candidate_id, start, stop)
                or end["best_reference"] != context["seed_reference"]
                or any(row["event"] != "guided_starting_fit_selected"
                       or row.get("reference") != context["seed_reference"]
                       or row.get("editing_candidate_id") != current.candidate_id
                       for row in choices)):
            return None
        return _initial_source(snapshot, mark, ledger, state, context, preview=preview)

    previous = state.stages[-2]
    if previous["status"] != "completed":
        return None
    receipt = previous["receipt"]
    ref = receipt.get("reference")
    if (not ref or not receipt["finite"] or not receipt["normal_terminal"]
            or receipt.get("native_accepted") is not True):
        return None
    info = guided.record(snapshot)
    parent_root = Path(ref["directory"])
    previous_link = dict(directory=ref["directory"], manifest_sha256=ref["manifest_sha256"])
    history_link = dict(previous_link, outcome="bounded_" + mark["plan"]["purpose"])
    successor = dict(directory=str(root),
                     manifest_sha256=state.active["binding"]["child_manifest_sha256"])
    pointer = parent_root / "fit-search-latest.json"
    if (parent_root.parent != ledger.parent or parent_root.resolve() != parent_root
            or parent_root == root or parent_root.is_symlink()
            or (parent_root / LOCK).exists() or (parent_root / LOCK).is_symlink()
            or info["strategy"].get("previous") != previous_link or not info["history"]
            or info["history"][-1] != history_link or pointer.is_symlink()
            or study._read_json(pointer, "adaptive successor") != successor):
        raise ValueError("The saved fit is no longer the preceding adaptive stage.")
    parent = adaptive._snapshot(ref)
    earlier = guided.record(parent)
    declaration = adaptive.marker(parent.attachment_comparison)
    if (not declaration or declaration["ledger"] != str(ledger)
            or declaration["contract"] != state.contract or declaration["plan"] != previous["plan"]
            or len(parent.candidates) != 1 or parent.candidates[0].status != "completed"
            or parent.candidates[0].candidate_id != ref["candidate_id"]
            or parent.plan.pilot_subject_count != 1 or snapshot.plan.pilot_subject_count != 1
            or earlier["origin"] != info["origin"]
            or earlier["origin"] != context["source_directory"]
            or earlier["target"] != info["target"] or earlier["target"] != ref["target"]
            or earlier["target"] != context["target"]
            or earlier["screen_trials_spent"] + 1 != info["screen_trials_spent"]
            or previous["binding"] != adaptive._child_binding(parent, declaration)):
        raise ValueError("The previous fit no longer matches this specimen and correction.")
    # The offer alone confers no permission. Opening, saving and advancing each
    # re-read the full field inventory and every QC result before using it.
    if not preview:
        actual = native.stage_receipt(parent, ref["candidate_id"], state.contract)
        if policy._receipt(actual, state.contract, stage=previous) != receipt:
            raise ValueError("The previous native fit or its numerical checks changed.")
        if not adaptive.finished_reference(snapshot):
            raise ValueError("The stopped correction no longer has a retained fit.")
    return parent, parent.candidates[0], ref, receipt


def target(snapshot):
    """Derive a review offer in the background without selecting a field."""
    with study.calibration_verification_scope():
        result = _verified(snapshot, preview=True)
    if result is None:
        return None
    parent, candidate, ref, receipt = result
    warnings = list(guided_feedback.correction_warning_reasons(candidate))
    if receipt and receipt.get("global_regression"):
        warnings.append("Whole-surface P95 or P99 increased.")
    if receipt and not warnings and not receipt["accepted"]:
        warnings.append("The saved fit did not pass its numerical selection checks.")
    return dict(reference=ref, identifier=snapshot.candidates[0].candidate_id,
                trial_index=guided.record(parent)["screen_trials_spent"],
                approved=parent.visual_reviews.get(candidate.candidate_id),
                warnings=warnings, initial_source=receipt is None)


def load(directory, expected_reference, *, _writing=False):
    """Revalidate the latest action and the exact field to display."""
    with study.calibration_verification_scope():
        current = study.load_reference_calibration_study(directory)
        result = _verified(current, writing=_writing)
        if not result or result[2] != expected_reference:
            raise ValueError("Reopen the latest test and inspect its saved fit.")
        return result[:2]


def edit_context(directory, reference, *, writing=False):
    """Reopen only a first local preparation without allocating or reserving work."""
    from copy import deepcopy

    from diffeoforge import guided_strategy, pilot_auto_correction

    current = study.load_reference_calibration_study(directory)
    result = _verified(current, writing=writing)
    if (not result or result[2] != reference or current.candidates[0].status != "pending"):
        raise ValueError("Reopen the latest unstarted correction.")
    parent, candidate, ref, _ = result
    info = guided.record(current)
    strategy = info["strategy"]
    selection = adaptive._region_selection(strategy)
    if not selection or not selection.get("local_residual"):
        raise ValueError("Only a local correction can be prepared again from here.")
    context = guided_strategy.state(parent)
    target = ref["target"]
    reviewed = (context["feedback"].get(candidate.candidate_id) or {}).get("problem_regions")
    offer = pilot_auto_correction.offer(
        parent, context, guided_strategy._explicit_start(parent, context),
        manual=bool((reviewed or {}).get(target)))
    if not offer or offer["reference"] != ref or not offer["local_residual"]:
        raise ValueError("The reviewed fit changed. Reopen this pilot.")
    marks = deepcopy(info["feedback"]["regions"]) if strategy.get("matched_manual_regions") else []
    for row in marks:
        # A moved brush needs a new binding on the verified reconstruction.
        row.pop("reconstruction", None)
    manifest = sha256_file(current.study_directory / study.STUDY_MANIFEST)
    number = guided.record(parent)["screen_trials_spent"]
    return parent, candidate, dict(
        reference=ref, label=f"Test {number} · {candidate.label}",
        target=target, problem_regions={target: marks} if marks else {},
        cleared_region_subjects=[], open_editor=True,
        replace_prepared=dict(offer=offer, manifest=manifest))


def replace_unstarted(snapshot, identifier, goal):
    """Prepare a separate correction from an explicit edit. Never start the solver."""
    from diffeoforge import guided_strategy

    root = snapshot.study_directory
    with writer(root), study.calibration_verification_scope():
        parent, candidate, context = edit_context(root, goal["reference"], writing=True)
        target = context["target"]
        binding = context["replace_prepared"]
        if (identifier != candidate.candidate_id or goal.get("replace_prepared") != binding
                or goal.get("inspected_subjects") != [target]
                or goal.get("display_scopes", {}).get(target) not in {"original", "preview"}
                or set(goal.get("problem_regions", {})) != {target}):
            raise ValueError("Review the starting fit and its new areas before preparing.")
        plan = guided_strategy._plan_transition(
            parent, "auto_correction", identifier, goal=binding["offer"],
            edited_areas=goal["problem_regions"][target])
        info = guided.record(snapshot)
        if (plan["strategy"]["baseline"] != context["reference"]
                or plan["approved"] != info["approved"]
                or plan["feedback"]["regions"] == info["feedback"]["regions"]):
            raise ValueError("Edit the areas on this starting fit or keep the prepared correction.")
        previous = dict(directory=str(root), manifest_sha256=binding["manifest"])
        plan["strategy"]["previous"] = previous
        plan.update(previous=snapshot, spent=info["screen_trials_spent"],
                    history=[*info["history"], dict(previous, outcome="adaptive_edit_prepared")])
        seconds = info["strategy"]["adaptive_fit"]["contract"]["wall_seconds"]
        adaptive._require_latest(root)
        result = adaptive.prepare(plan, wall_seconds=int(seconds) if seconds else None)
        study._append_event(root, "guided_pilot_decision", dict(
            action="adaptive_edit_prepared", candidate_id=identifier, goal=plan["goal"],
            next_directory=str(result.study_directory),
            next_manifest_sha256=sha256_file(result.study_directory / study.STUDY_MANIFEST),
            anatomical_approval_created=False, optimizer_started=False))
        return result


def save(directory, expected_reference, review):
    """Append only a scope-bound human decision. No selection, launch or pointer change."""
    root = Path(directory).resolve()
    lock = root / "guided-transition-active.lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError("A guided transition is active or needs explicit recovery.") from error
    try:
        with writer(root):
            parent, candidate = load(root, expected_reference, _writing=True)
            if (review.get("candidate_id") != candidate.candidate_id
                    or not review.get("display_scopes")):
                raise ValueError("Inspect the completed fit before saving its review.")
            adaptive._require_latest(root)
            study.record_reference_calibration_candidate_review(parent.study_directory, **review)
    finally:
        lock.rmdir()
    return study.load_reference_calibration_study(root)
