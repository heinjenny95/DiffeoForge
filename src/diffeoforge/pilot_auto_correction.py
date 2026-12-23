"""Prepare the same protected search from detected or explicitly matched regions."""

from diffeoforge import pilot_adaptive_native as native
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.guided_feedback import verify_reference
from diffeoforge.pilot_adaptive_fit import digest
from diffeoforge.pilot_form_progress import is_common_check
from diffeoforge.pilot_input_review import status as input_status
from diffeoforge.pilot_regions import is_local_brush

VERSION = "automatic-surface-discrepancies-v1"
MANUAL_VERSION = "matched-manual-surface-regions-v1"
_INPUT_CONCERNS = {"alignment", "topology", "view", "gap", "position"}


class NoAutomaticRegions(ValueError):
    """Detection cannot establish a testable, protected comparison for this review."""


def offer(snapshot, context, chosen, *, manual=False):
    """Only offer detection. No geometry work or implicit anatomical review."""
    info = guided.record(snapshot)
    strategy = info.get("strategy") or {}
    if (context.get("starting_fit_choice") or not info.get("target")
            or info["phase"] == "joint" or is_common_check(info)
            or snapshot.plan.pilot_subject_count != 1
            or snapshot.attachment_comparison.get("regional_objective")
            or strategy.get("adaptive_fit")
            or context.get("optional_starting_fit_choice") or context.get("method_choice_pending")
            or any(snapshot.visual_reviews.values())
            or any(c.status != "completed" for c in snapshot.candidates)):
        return None
    methods = snapshot.attachment_comparison["methods"]
    identifiers = ([chosen["editing_candidate_id"]] if chosen else
                   [k for k, method in methods.items() if method == context["preferred"]
                    or len(methods) == 1])
    if len(identifiers) != 1:
        return None
    key = identifiers[0]
    row = context["feedback"].get(key) or {}
    marked = row.get("problem_regions") or {}
    brushes = marked.get(info["target"]) or []
    if manual:
        # Never discard a retention instruction, positional constraint or box.
        # The ordinary protected correction remains available for these edits.
        if not brushes or not all(map(is_local_brush, brushes)):
            return None
    elif any(marked.values()):
        return None
    preference = bool(chosen and chosen["event"] == "guided_method_preference"
                      and info["phase"] == "screen" and len(methods) == 2
                      and key not in snapshot.visual_reviews and row.get("current_inspected")
                      and context["provisional_comparison"]["eligible"])
    if not preference and snapshot.visual_reviews.get(key) is not False:
        return None
    if (not context["allowed"].get(key) or row.get("starting_fit_choice")
            or row.get("needs_direction")
            or snapshot.attachment_comparison.get("early_density_comparison")
            or info["target"] in row.get("cleared_region_subjects", ())
            or (row.get("feedback") or {}).get("symptom") in _INPUT_CONCERNS
            or (chosen and chosen.get("confirm_retention"))):
        return None
    ref = row.get("selected")
    if not ref:
        from diffeoforge.guided_strategy import _reference

        ref = _reference(snapshot, key)
    if (ref["method"] != methods[key] or ref["target"] != info["target"]
            or (chosen and chosen["reference"] != ref)
            or input_status(snapshot, key, ref) == "needs_correction"):
        return None
    seed = verify_reference(ref)
    if (seed.attachment_comparison.get("regional_objective")
            or not (native.ordinary_start(seed, ref["candidate_id"], require_export=True)
                    or native.eligible_seed(seed, ref["candidate_id"]))):
        return None
    root, _ = study._search_extension_series(snapshot.study_directory)
    reviews = study._read_review_journal(root)
    local = _local_runtime(seed, ref)
    if manual:
        if not local:
            return None
        return dict(
            identifier=key, title="Prepare interactive correction",
            reason="Use your red areas with the same local fit and whole-surface checks "
                   "as automatic correction.",
            local_residual=True, reference=ref, version=MANUAL_VERSION,
            manual_marks_sha256=digest(brushes), trigger="manual_areas",
            visual_head=reviews[-1]["event_hash"] if reviews else None,
            review_head=study._load_events(snapshot.study_directory)[-1]["event_hash"])
    return dict(identifier=key, title="Automatic",
                reason=("Find areas automatically or mark them with Interactive. "
                        "The local search fixes the starting fit and checks the whole "
                        "surface after fitting." if local else
                        "Find and test areas with persistent surface error. "
                        "Dense surfaces can take a long time. A time limit is optional."),
                local_residual=local,
                reference=ref, version=VERSION,
                trigger="method_preference" if preference else "needs_improvement",
                visual_head=reviews[-1]["event_hash"] if reviews else None,
                review_head=study._load_events(snapshot.study_directory)[-1]["event_hash"])


def _local_runtime(seed, ref):
    from diffeoforge.config import load_config

    if ref["method"] != "varifold":
        return False
    c = next(c for c in seed.candidates if c.candidate_id == ref["candidate_id"])
    runtime = load_config(c.config_path)["runtime"]
    return runtime.get("device") == "cuda" and runtime.get("kernel_backend") == "keops"


def propose(snapshot, identifier, goal, *, edited_areas=None):
    """Revalidate the review, detect on the retained field, and seal the resulting regions."""
    from diffeoforge import guided_search, guided_strategy, pilot_auto_regions
    from diffeoforge.guided_feedback import region_state
    from diffeoforge.pilot_recovery import feedback_surfaces

    context = guided_strategy.state(snapshot)
    manual = isinstance(goal, dict) and "manual_marks_sha256" in goal
    current = offer(snapshot, context, guided_strategy._explicit_start(snapshot, context),
                    manual=manual)
    if not current or current != goal or current["identifier"] != identifier:
        raise ValueError("The review or starting fit changed. Reopen this fit before preparing.")
    ref = current["reference"]
    saved, cleared = region_state(snapshot, identifier, ref["target"])
    if manual and (cleared or not saved or digest(saved) != current["manual_marks_sha256"]):
        raise ValueError("The reviewed areas changed. Reopen this fit before preparing.")
    if not manual and saved:
        raise ValueError("Use the existing marked areas for this correction.")
    if edited_areas is not None:
        # A separate, explicitly requested replacement of an unstarted local
        # action. Keep the visual journal intact and bind the new areas below.
        if not current["local_residual"] or not edited_areas or not all(
                map(is_local_brush, edited_areas)):
            raise ValueError("Use red surface brushes for a local correction.")
        saved = edited_areas
        manual = True
        current = dict(current, version=MANUAL_VERSION, trigger="manual_areas",
                       manual_marks_sha256=digest(saved))
    seed = verify_reference(ref)
    key = ref["candidate_id"]
    candidate = next(c for c in seed.candidates if c.candidate_id == key)
    original, fitted, source_hash, fitted_hash, _ = feedback_surfaces(
        seed, candidate, ref["target"], [])
    if manual:
        regions = pilot_auto_regions.bind_manual(
            original, fitted, saved, source_sha256=source_hash, reconstruction_sha256=fitted_hash)
    else:
        regions = pilot_auto_regions.detect(
            original, fitted, source_sha256=source_hash, reconstruction_sha256=fitted_hash,
            tolerance=ref["values"]["noise_std"] / 4)
    if not regions:
        raise NoAutomaticRegions("No consistent local discrepancy found. Inspect the fit or "
                                 "mark an area to guide a correction. No fit was started.")
    data = guided_search.inputs(snapshot, identifier, context, regions_override=regions,
                                allow_continuation=False)
    if ref["directory"] != str(snapshot.study_directory) or ref["candidate_id"] != identifier:
        from diffeoforge import guided_working_fit

        parent, data = guided_working_fit.inputs(snapshot, identifier, context, verified=data)
        proposed = guided_working_fit.propose(parent, "regional:detail", data)
    else:
        proposed = guided_search.propose(snapshot, identifier, "regional:detail", data)
    if (not proposed.get("bounded_fit_available")
            or proposed.get("anchor") != ref or proposed.get("initialization_reference") != ref
            or proposed.get("regions") != regions or not proposed.get("regional_recipe")):
        if manual:
            raise ValueError("Matched correction cannot use this field safely. "
                             "Inspect the starting fit and the selected areas.")
        raise NoAutomaticRegions("Automatic correction cannot use this field safely. Review "
                                 "the starting fit or mark areas manually.")
    declaration = dict(version=current["version"], review_head=current["review_head"],
                       visual_head=current["visual_head"],
                       local_residual=current["local_residual"],
                       trigger=current["trigger"], source_sha256=source_hash,
                       reconstruction_sha256=fitted_hash, marks_sha256=digest(regions))
    if manual:
        declaration["manual_marks_sha256"] = current["manual_marks_sha256"]
    return proposed, declaration
