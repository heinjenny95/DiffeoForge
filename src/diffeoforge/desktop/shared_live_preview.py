"""Resolve the reviewed anatomy beside a running shared-model fit."""

from dataclasses import dataclass
from pathlib import Path

from diffeoforge.desktop.pilot_preview import load_pilot_preview


@dataclass(frozen=True)
class SharedApproval:
    reference: dict
    origin: str | None = None
    directory: Path | None = None
    choice: dict | None = None
    transfer: bool = False
    approved_test: int | None = None
    start_test: int | None = None


def test_number(guidance, reference):
    """Only use a number bound to the exact fit in this pilot's prepared view."""
    if reference:
        for ref, number in (guidance or {}).get("shared_test_numbers", ()):
            if ref == reference:
                return number
    return None


def prepare_shared_tests(snapshot, info, guidance):
    """Resolve labels on the view worker, within its existing verification scope."""
    from diffeoforge.pilot_common_review import common_seed_source, starting_reference
    from diffeoforge.reference_guided_pilot import record

    def remember(ref, *, approved=False):
        if not ref or not info.get("origin"):
            return None
        try:
            parent = common_seed_source(ref)
            source = record(parent) or {}
            number = source.get("screen_trials_spent")
            if (source.get("origin") == info["origin"] and source.get("target") == ref["target"]
                    and type(number) is int and number > 0
                    and (not approved or parent.visual_reviews.get(ref["candidate_id"]) is True)):
                guidance.setdefault("shared_test_numbers", []).append((ref, number))
                return number
        except (OSError, KeyError, ValueError, RuntimeError, StopIteration):
            # A missing optional caption must not block a fit or substitute a different test.
            return None
        return None

    choices = [guidance.get("common_recovery")]
    choices.extend((row or {}).get("common_reuse")
                   for row in (guidance.get("next_forms") or {}).values())
    for choice in choices:
        if choice and choice.get("mode") == "project_approved":
            remember(choice.get("approved_reference"), approved=True)
    if len(snapshot.candidates) != 1:
        return
    identifier = snapshot.candidates[0].candidate_id
    approval = common_approval(snapshot, snapshot.study_directory, identifier)
    if not approval or not remember(approval.reference, approved=True):
        return
    try:
        seed = starting_reference(snapshot, identifier)
    except (OSError, KeyError, ValueError, RuntimeError, StopIteration):
        return
    if seed and seed.get("target") == info["target"]:
        number = test_number(guidance, seed) or remember(seed)
        if number:
            guidance["shared_start_test"] = number


def common_approval(snapshot, directory, candidate_id, guidance=None):
    """Read only the active study's individual ledger on the GUI thread."""
    from diffeoforge.pilot_common_diagnosis import accepted_reference
    from diffeoforge.pilot_form_progress import is_common_check

    info = (getattr(snapshot, "attachment_comparison", None) or {}).get("guided")
    if (not info or info.get("phase") == "joint" or not is_common_check(info)
            or snapshot.study_directory != directory
            or not any(c.candidate_id == candidate_id for c in snapshot.candidates)):
        return None
    ledger = (info.get("strategy") or {}).get("form_progress")
    target = info.get("target")
    if not ledger or not info.get("origin") or not target:
        return None
    names = [row.get("filename") for row in ledger.get("reviews", ())]
    if names.count(target) != 1 or None in names:
        return None
    ref = accepted_reference(ledger, target)
    if ref:
        return SharedApproval(ref, origin=info["origin"], approved_test=test_number(guidance, ref),
                              start_test=(guidance or {}).get("shared_start_test"))
    return None


def _individual_pair(approval):
    """Use the same endpoint and binding as the individual review, including residuals."""
    from diffeoforge.desktop.reference_calibration_dialog import collect_calibration_qc_pairs
    from diffeoforge.guided_feedback import verify_reference
    from diffeoforge.reference_guided_pilot import record

    ref = approval.reference
    parent = verify_reference(ref)
    cid = ref["candidate_id"]
    if (not approval.origin or (record(parent) or {}).get("origin") != approval.origin
            or parent.plan.pilot_subject_count != 1 or parent.visual_reviews.get(cid) is not True):
        raise ValueError("The individual approval no longer matches this pilot.")
    candidate, = (c for c in parent.candidates if c.candidate_id == cid and c.status == "completed")
    pairs = collect_calibration_qc_pairs(parent.study_directory, candidate)
    pair, = (p for p in pairs if p.pair_id == "subject:" + ref["target"])
    return (pair.original_path, pair.original_sha256), (
        pair.reconstruction_path, pair.reconstruction_sha256
    )


def load_approved(approval, target, *, face_budget=6000):
    """Build the left overlay off-thread, reusing the matching live target layer."""
    from diffeoforge.pilot_common_projection import preview_surfaces
    from diffeoforge.reference_calibration_study import calibration_verification_scope

    name = approval.reference["target"]
    if target.path.name != name:
        raise ValueError("The live specimen differs from the individual approval.")
    with calibration_verification_scope():
        if approval.directory is not None:
            choice = approval.choice
            if (not choice or choice["target"] != name
                    or choice["approved_reference"] != approval.reference):
                raise ValueError("The approved fit belongs to another shared check.")
            original, fit = preview_surfaces(approval.directory, choice, "approved")
            original, fit = (original.path, original.sha256), (fit.path, fit.sha256)
        else:
            original, fit = _individual_pair(approval)

        # The transfer targets the approved reconstruction. All subsequent
        # shared fits target the original specimen. Both identities must match.
        expected, other = (fit, original) if approval.transfer else (original, fit)
        if target.sha256 != expected[1]:
            raise ValueError("The live target no longer matches this approval.")
        model = load_pilot_preview(other[0], triangle_budget=face_budget)
        if model.sha256 != other[1]:
            raise ValueError("The approved comparison surface changed.")
        return (model, target) if approval.transfer else (target, model)
