"""Source-bound visual review gate; never filters specimens or modifies an atlas."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime

from diffeoforge.atlas_crossings import VERSION as CROSSINGS
from diffeoforge.atlas_crossings import check_cancelled
from diffeoforge.atomic_io import write_text_safely
from diffeoforge.desktop.reference_result_review import (
    finalize_registration_qc_review,
    load_finalized_registration_qc_review,
    load_registration_qc_draft,
    registration_qc_directory,
)
from diffeoforge.desktop.result_review import (
    ModernResultReview,
    ModernResultReviewError,
    verify_result_artifact,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.registration_screening import inspection_threshold

RELEASE_NAME = "registration-results-release.json"
LEGACY_POLICY = "flagged-registration-visual-approval-v1"
POLICY = "flagged-registration-visual-review-v2"


def _crossing_reasons(review, reasons):
    """Keep the geometry gate independent of the distance rank and full-cohort fence."""
    if review.registration_geometry is None:
        if any((row.surface_qc or {}).get("crossings") for row in review.registration_qc):
            raise ModernResultReviewError("Unexpected crossing evidence under a historical rule")
        return {}
    if review.registration_geometry != CROSSINGS or not review.registration_qc_definition:
        raise ModernResultReviewError("Unsupported atlas crossing rule")
    templates = set()
    try:
        for item in review.registration_qc:
            row = item.surface_qc["crossings"]
            template = row["template_pairs"]
            total = row["reconstruction_pairs"]
            added = row["additional_pairs"]
            lost = row["resolved_pairs"]
            count = row["additional_faces"]
            examples = row["additional_pair_examples_zero_based"]
            templates.add((template, row["template_pairs_sha256"]))
            if (
                row["version"] != CROSSINGS
                or row["estimated_template_sha256"] != review.artifact("estimated-template").sha256
                or row["reconstruction_sha256"]
                != review.artifact(item.reconstruction_artifact_key).sha256
                or any(type(n) is not int or n < 0 for n in (template, total, added, lost, count))
                or added > total or lost > template or template + added - lost != total
                or count > 2 * added or (added > 0 and count < 2)
                or len(examples) != min(added, 8)
                or any(len(bytes.fromhex(row[k])) != 32 for k in (
                    "template_pairs_sha256", "reconstruction_pairs_sha256"
                ))
                or len(templates) != 1
            ):
                raise ValueError("Inconsistent crossing counts or source")
            if total:
                reason = (
                    f"{total:,} crossing triangle pairs. {added:,} new relative to the "
                    f"estimated template, involving {count:,} faces."
                )
                previous = reasons.get(item.subject_name, "")
                reasons[item.subject_name] = (previous + " " + reason).strip()
    except (KeyError, TypeError, ValueError) as error:
        raise ModernResultReviewError("Missing or invalid atlas crossing evidence") from error
    return {
        "geometry_rule": CROSSINGS,
        "geometry_boundary": (
            "Inspect each reconstruction with transverse triangle crossings. Count material "
            "face pairs against the estimated template. Coplanar contacts and touches are "
            "excluded. Multiple pairs can describe one region. No automatic exclusion."
        ),
    }


def registration_inspection_plan(review: ModernResultReview) -> dict:
    """Freeze a relative residual screen across the entire verified cohort."""
    items = review.registration_qc
    names = {item.subject_name for item in items}
    if not names or len(names) != len(items):
        raise ModernResultReviewError("A complete, unique registration review cohort is required")
    try:
        threshold = inspection_threshold(tuple(item.residual_p95 for item in items))
    except ValueError as error:
        raise ModernResultReviewError(str(error)) from error
    reasons = {}
    for item in items:
        if threshold is None:
            reasons[item.subject_name] = (
                "Fewer than 4 specimens: residual screening is unavailable; visual review required."
            )
        elif item.residual_p95 > threshold:
            reasons[item.subject_name] = (
                f"{review.registration_qc_metric_label} {item.residual_p95:.6g} exceeds "
                f"the cohort upper fence {threshold:.6g} (Q3 + 1.5 x IQR)."
            )
    return {
        **_crossing_reasons(review, reasons),
        "rule": "upper-tukey-fence-linear-quartiles-v1",
        "metric": review.registration_qc_metric_label,
        **({
            "distance_definition": review.registration_qc_definition,
            "screened_quantity": "absolute symmetric P95 in coordinate units",
            "surface_qc": {item.subject_name: item.surface_qc for item in items},
        } if review.registration_qc_definition is not None else {}),
        "subject_count": len(items),
        "threshold": threshold,
        "flagged_subjects": dict(sorted(reasons.items())),
        "residuals": dict(sorted((item.subject_name, item.residual_p95) for item in items)),
        "boundary": (
            "Relative residual screening can miss uniformly poor fits. Not flagged does not "
            "mean visually reviewed, anatomically correct or biologically validated."
        ),
    }


def verify_registration_surfaces(review: ModernResultReview) -> None:
    """Recheck the exact QC inputs in the worker just before publishing derived files."""
    if review.registration_geometry is None:
        return
    registration_inspection_plan(review)
    keys = ["estimated-template"]
    for row in review.registration_qc:
        keys.extend([row.original_artifact_key, row.reconstruction_artifact_key])
    for key in keys:
        check_cancelled()
        verify_result_artifact(review, key)


def required_registration_inspections(
    review: ModernResultReview, decisions: Mapping[str, str]
) -> dict[str, str]:
    """Also keep any researcher-recorded concern in the mandatory queue."""
    reasons = dict(registration_inspection_plan(review)["flagged_subjects"])
    for name, decision in decisions.items():
        if decision in {"uncertain", "fail"}:
            reasons.setdefault(name, f"Researcher decision is {decision}; retain this QC concern.")
    return reasons


def registration_concerns(decisions: Mapping[str, str]) -> dict[str, str]:
    """Recorded concerns remain visible; review completion never converts them to passes."""
    return dict(sorted(
        (name, value) for name, value in decisions.items() if value in {"uncertain", "fail"}
    ))


def _visual_review_scope(review, decisions, inspections, *, policy=POLICY) -> dict:
    scope = {
        "policy": policy,
        "screening": registration_inspection_plan(review),
        "required_subjects": sorted(required_registration_inspections(review, decisions)),
        "required_review_complete": True,
        "visually_inspected_subjects": sorted(inspections),
        "unreviewed_subjects": sorted(
            item.subject_name for item in review.registration_qc
            if item.subject_name not in inspections
        ),
    }
    if policy == POLICY:
        concerns = registration_concerns(decisions)
        scope.update(
            review_outcome="reviewed_with_concerns" if concerns else "no_reported_concerns",
            concern_subjects=concerns,
            all_required_plausible=all(
                decisions.get(name) == "pass" for name in scope["required_subjects"]
            ),
        )
    return scope


def inspection_binding(review: ModernResultReview, subject: str) -> dict[str, str]:
    """Identify both mesh bytes shown to the researcher, in atlas coordinates."""
    item = review.registration_qc_item(subject)
    return {
        "original_sha256": review.artifact(item.original_artifact_key).sha256,
        "reconstruction_sha256": review.artifact(item.reconstruction_artifact_key).sha256,
    }


def _source(review: ModernResultReview) -> dict[str, str]:
    return review.registration_source


def _manifest_bindings(review: ModernResultReview):
    yield review.workflow_manifest_path, review.workflow_manifest_sha256
    yield review.bundle_manifest_path, review.bundle_manifest_sha256
    if review.registration_manifest_path is not None:
        yield review.registration_manifest_path, review.registration_manifest_sha256
    yield from review.additional_manifest_bindings


def load_visual_inspections(review: ModernResultReview) -> dict[str, dict[str, str]]:
    """Resume acknowledged overlays; legacy decisions alone are not visual approval."""
    decisions = load_registration_qc_draft(review)
    path = registration_qc_directory(review) / "registration-qc-draft.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        inspections = payload.get("visual_inspections", {})
        if not isinstance(inspections, dict) or set(inspections) - set(decisions):
            raise ValueError("Visual inspections do not match the saved decisions")
        for subject, binding in inspections.items():
            if binding != inspection_binding(review, subject):
                raise ValueError(f"Visual inspection mesh binding changed: {subject}")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ModernResultReviewError(f"Visual review draft did not verify: {error}") from error
    return inspections


def load_visual_review_draft(review: ModernResultReview):
    """Older optional passes without mesh binding do not stand for inspection."""
    decisions = load_registration_qc_draft(review)
    inspections = load_visual_inspections(review)
    return {
        name: value for name, value in decisions.items()
        if value != "pass" or name in inspections
    }, inspections


def require_visual_review(
    review: ModernResultReview,
    decisions: Mapping[str, str],
    inspections: Mapping[str, Mapping[str, str]],
) -> None:
    """Require acknowledged decisions, not favorable decisions, for required cases."""
    names = {item.subject_name for item in review.registration_qc}
    required = required_registration_inspections(review, decisions)
    if set(decisions) - names or any(
        value not in {"pass", "uncertain", "fail"} for value in decisions.values()
    ):
        raise ModernResultReviewError("Visual review decisions contain unknown subjects or values")
    if any(name not in decisions for name in required):
        raise ModernResultReviewError(
            "Results remain locked: inspect each required registration and record a decision. "
            "Uncertain and implausible decisions are allowed and remain visible as warnings."
        )
    if set(inspections) != set(decisions) or any(
        binding != inspection_binding(review, name) for name, binding in inspections.items()
    ) or any(name not in inspections for name in required):
        raise ModernResultReviewError(
            "Results remain locked: each recorded decision needs an explicit visual-inspection "
            "acknowledgement. Unflagged cases can remain unreviewed; do not mark them as passed "
            "without inspection. Older QC decisions alone do not release results."
        )


def require_visual_approvals(review, decisions, inspections) -> None:
    """Preserve the strict meaning of legacy approval records and callers."""
    require_visual_review(review, decisions, inspections)
    if registration_concerns(decisions):
        raise ModernResultReviewError("Legacy visual approval cannot contain QC concerns")


def release_registration_results(
    review: ModernResultReview,
    decisions: Mapping[str, str],
    inspections: Mapping[str, Mapping[str, str]],
) -> None:
    """Record explicit access to results, retaining negative QC and the entire cohort."""
    require_visual_review(review, decisions, inspections)
    for path, expected in _manifest_bindings(review):
        if sha256_file(path) != expected:
            raise ModernResultReviewError("Atlas evidence changed; reload before finishing review")
    scope = _visual_review_scope(review, decisions, inspections)
    finalized = finalize_registration_qc_review(
        review, decisions, allow_incomplete=True, visual_review_scope=scope
    )
    payload = {
        "schema_version": "0.3",
        "policy": POLICY,
        "released_at": datetime.now(UTC).isoformat(),
        "source": _source(review),
        "finalized_review_sha256": finalized.sha256,
        "visual_inspections": dict(inspections),
        "visual_review_scope": scope,
        "scientific_boundary": (
            "Required cases have recorded visual decisions, not necessarily plausibility "
            "approval. Uncertain or implausible cases remain QC concerns; results with "
            "concerns are exploratory, not scientifically approved. "
            "Unflagged, uninspected cases remain explicitly unreviewed. "
            "The full atlas and source reconstructions remain intact. "
            "The QC-selected PCA records exclusions separately."
            if review.registration_manifest_path is not None else
            "Required cases have recorded visual decisions. "
            "Unflagged, uninspected cases remain explicitly unreviewed. "
            "All atlas/PCA specimens and source evidence remain unchanged."
        ),
    }
    write_text_safely(
        registration_qc_directory(review) / RELEASE_NAME,
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        overwrite=True,
    )


def require_registration_release(
    review: ModernResultReview,
    decisions: Mapping[str, str],
    inspections: Mapping[str, Mapping[str, str]],
) -> None:
    """Verify explicit review completion; retain valid historical all-plausible releases."""
    require_visual_review(review, decisions, inspections)
    path = registration_qc_directory(review) / RELEASE_NAME
    try:
        if review.pca_review_sha256 is not None:
            if load_visual_review_draft(review) != (dict(decisions), dict(inspections)):
                raise ValueError("The saved visual decisions changed. Reload the review.")
        if path.is_symlink() or not path.is_file():
            raise ValueError("Use Finish review & view results in Step 5 first")
        payload = json.loads(path.read_text(encoding="utf-8"))
        finalized = load_finalized_registration_qc_review(review)
        legacy = isinstance(payload, dict) and (
            payload.get("schema_version"), payload.get("policy")
        ) == ("0.2", LEGACY_POLICY)
        if legacy:
            require_visual_approvals(review, decisions, inspections)
        expected_policy = LEGACY_POLICY if legacy else POLICY
        if (
            not isinstance(payload, dict)
            or payload.get("schema_version") != ("0.2" if legacy else "0.3")
            or payload.get("policy") != expected_policy
            or payload.get("source") != _source(review)
            or payload.get("visual_inspections") != dict(inspections)
            or finalized is None
            or (review.pca_review_sha256 is not None
                and finalized.sha256 != review.pca_review_sha256)
            or payload.get("visual_review_scope")
            != _visual_review_scope(review, decisions, inspections, policy=expected_policy)
            or dict(finalized.decisions) != {
                item.subject_name: decisions.get(item.subject_name, "unreviewed")
                for item in review.registration_qc
            }
            or payload.get("finalized_review_sha256") != finalized.sha256
        ):
            raise ValueError("The saved release no longer matches the current visual review")
        # Also catch manifest edits after the result snapshot was loaded.
        for manifest, expected in _manifest_bindings(review):
            if sha256_file(manifest) != expected:
                raise ValueError("The reviewed atlas evidence changed; reload the run")
    except (OSError, ValueError, TypeError) as error:
        raise ModernResultReviewError(f"Results remain locked: {error}") from error
