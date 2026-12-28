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


def common_approval(snapshot, directory, candidate_id):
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
    return SharedApproval(ref, origin=info["origin"]) if ref else None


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
