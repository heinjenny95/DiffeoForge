"""Explicit new adaptive plan after a verified nonfinite legacy comparison.

The original action and its reservation stay closed. Only the inspected
starting field, original objective and unchanged marks can be copied forward.
"""

from copy import deepcopy
from pathlib import Path

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.guided_failed_parent import resolve
from diffeoforge.mesh import sha256_file

ACTION = "replace_failed_comparison"


def _verified(snapshot, identifier):
    mark = adaptive.marker(snapshot.attachment_comparison)
    if (not mark or mark["contract"].get("probe_profile") != policy.WIDE_PROBES
            or mark["plan"]["purpose"] not in {"baseline_probe", "cp_probe", "motion_probe"}
            or len(snapshot.candidates) != 1 or snapshot.candidates[0].candidate_id != identifier
            or snapshot.candidates[0].status != "failed"
            or (snapshot.study_directory / "fit-search-latest.json").exists()
            or (snapshot.study_directory / "fit-search-latest.json").is_symlink()):
        return None
    _, state, context = adaptive._context(mark)
    if (not state.active or state.active["plan"] != mark["plan"]
            or state.held != mark["plan"]["iterations"]
            or state.active["binding"] != adaptive._child_binding(snapshot, mark)):
        return None
    retained = adaptive.finished_reference(snapshot)
    if not retained or retained != context["seed_reference"]:
        return None
    _, evidence = resolve(snapshot, identifier)
    if (evidence["failure"]["reason"] not in {
            "nonfinite_or_invalid_objective", "nonfinite_or_invalid_gradient"}
            or retained != evidence["reference"] or evidence["regions_cleared"]
            or evidence["marks"] != context["feedback"]["regions"]
            or policy.digest(evidence["marks"]) != state.contract["marks_sha256"]):
        return None
    # Bind the user-visible offer to the old terminal evidence, not to the
    # failed coefficients. A second failure under the new protocol is ineligible.
    offer = dict(profile=policy.ITERATIVE_PROBES, previous_head=state.head,
                 evidence_sha256=policy.digest(evidence),
                 preparation_sha256=state.baseline["preparation_sha256"])
    return offer, context


def preview(snapshot, identifier):
    """Unverified evidence must never hide the usual parent inspection."""
    try:
        verified = _verified(snapshot, identifier)
    except InterruptedError:
        raise
    except (ValueError, KeyError, OSError, RuntimeError, StopIteration, TypeError):
        return None
    return verified[0] if verified else None


def plan(snapshot, identifier, expected):
    """Recheck the displayed choice under the transition lock before preparation."""
    verified = _verified(snapshot, identifier)
    if not verified or verified[0] != expected:
        raise ValueError("The failed comparison or its retained fit changed. Reopen the pilot.")
    offer, original = verified
    info = guided.record(snapshot)
    source = Path(original["source_directory"])
    if sha256_file(source / study.STUDY_MANIFEST) != original["source_manifest_sha256"]:
        raise ValueError("The pilot source changed")
    guided.verify_approvals(original["approved"])
    previous = dict(directory=str(snapshot.study_directory),
                    manifest_sha256=sha256_file(snapshot.study_directory / study.STUDY_MANIFEST))
    strategy = deepcopy(original["strategy"])
    strategy.update(previous=previous, preference=None)
    history = [*info["history"], dict(previous, outcome="adaptive_" + ACTION,
                                      comparison_replacement=offer)]
    return dict(source=study.load_reference_calibration_study(source), previous=snapshot,
                phase="refine", target=original["target"], methods=tuple(original["methods"]),
                values=deepcopy(original["values"]), approved=deepcopy(original["approved"]),
                history=history, spent=info["screen_trials_spent"], goal=original["goal"],
                feedback=deepcopy(original["feedback"]), strategy=strategy)
