"""Evidence-bound scientific completion reports for verified atlas results.

The report composes existing DiffeoForge evidence.  It never turns a completed
optimizer, a low residual, or a stable PCA into an automatic biological claim.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import html
import json
import math
import shutil
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any, Literal

from diffeoforge.atlas_crossings import check_cancelled
from diffeoforge.atomic_io import write_text_safely
from diffeoforge.desktop.atlas_qc import CROSSING_COLUMNS, SURFACE_COLUMNS, metric_definition
from diffeoforge.desktop.atlas_stop_text import incomplete_atlas_warning
from diffeoforge.desktop.reference_result_review import (
    _bind_reference_qc,
    load_finalized_registration_qc_review,
    review_reference_result,
)
from diffeoforge.desktop.result_review import (
    ModernResultReview,
    ModernResultReviewError,
    review_modern_result,
    verify_result_artifact,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_holdout_study import load_reference_holdout_study
from diffeoforge.reference_pca_stability import (
    REFERENCE_PCA_STABILITY_MANIFEST,
    verify_reference_pca_stability,
)
from diffeoforge.reference_sensitivity_assessment import (
    SENSITIVITY_ASSESSMENT_JSON,
    verify_reference_sensitivity_assessment,
)
from diffeoforge.reference_template_robustness import (
    load_reference_template_robustness_study,
)
from diffeoforge.reference_validation_study import load_reference_validation_study
from diffeoforge.registration_screening import inspection_threshold as _inspection_threshold
from diffeoforge.runs import publish_directory_exclusive
from diffeoforge.scientific_provenance import (
    ScientificReportError,
    bind_holdout_study,
    bind_template_study,
    bind_validation_study,
)

SCIENTIFIC_REPORT_VERSION = "0.3"
SCIENTIFIC_REPORT_MANIFEST = "scientific-report-manifest.json"
SCIENTIFIC_REPORT_SIDECAR = "scientific-report-manifest.sha256"
SCIENTIFIC_REPORT_JSON = "scientific-report.json"
SCIENTIFIC_REPORT_HTML = "scientific-report.html"
SCIENTIFIC_METHODS_TEXT = "methods.txt"
SCIENTIFIC_SUBJECTS_CSV = "subject-qc.csv"
SCIENTIFIC_CLAIMS_CSV = "claim-matrix.csv"
SCIENTIFIC_DECISIONS_CSV = "user-decisions.csv"

ClaimStatus = Literal["supported", "partial", "not_assessed", "not_supported"]


@dataclass(frozen=True)
class SubjectQC:
    """Descriptive registration evidence for one subject."""

    rank: int
    subject: str
    residual: float
    inspection_priority: bool
    threshold: float | None
    researcher_decision: str
    surface_qc: dict[str, Any] | None = None

    @property
    def review_required(self) -> bool:
        """A missing fence or researcher concern can also require review."""
        return (
            self.threshold is None
            or self.inspection_priority
            or (self.surface_qc or {}).get("crossings", {}).get("reconstruction_pairs", 0) > 0
            or self.researcher_decision in {"uncertain", "fail"}
        )

    def as_manifest(self) -> dict[str, object]:
        return {
            "rank": self.rank,
            "subject": self.subject,
            "residual": self.residual,
            "inspection_priority": self.inspection_priority,
            "review_required": self.review_required,
            "threshold": self.threshold,
            "researcher_decision": self.researcher_decision,
            **({"surface_qc": self.surface_qc} if self.surface_qc is not None else {}),
        }


@dataclass(frozen=True)
class ScientificClaim:
    """One bounded statement and the evidence that does or does not support it."""

    claim_id: str
    label: str
    status: ClaimStatus
    evidence: str
    boundary: str

    def as_manifest(self) -> dict[str, str]:
        return {
            "claim_id": self.claim_id,
            "label": self.label,
            "status": self.status,
            "evidence": self.evidence,
            "boundary": self.boundary,
        }


@dataclass(frozen=True)
class ScientificAtlasReport:
    """Complete in-memory report derived from already verified evidence."""

    created_at: str
    review: ModernResultReview
    effective_config: Mapping[str, Any]
    subjects: tuple[SubjectQC, ...]
    decisions: tuple[tuple[str, str], ...]
    claims: tuple[ScientificClaim, ...]
    sensitivity: Mapping[str, Any] | None
    template_robustness: Mapping[str, Any] | None
    holdout: Mapping[str, Any] | None
    pca_stability: Mapping[str, Any] | None
    evidence_sources: tuple[tuple[str, Path, str], ...]
    methods_text: str
    pca_cohort: Mapping[str, Any] | None = None

    @property
    def engine_label(self) -> str:
        return (
            "Deformetrica reference"
            if self.review.engine_route == "deformetrica_reference"
            else "DiffeoForge Modern Engine"
        )

    @property
    def residual_metric(self) -> str:
        return self.review.registration_qc_metric_label

    @property
    def diagnostic_warning(self) -> str:
        return _diagnostic_warning(self.review)

    def as_manifest(self) -> dict[str, object]:
        return {
            "report_version": SCIENTIFIC_REPORT_VERSION,
            "created_at": self.created_at,
            "project": self.review.project_name,
            "engine": {
                "route": self.review.engine_route,
                "label": self.engine_label,
            },
            "source_run": {
                "directory": str(self.review.run_directory),
                "workflow_manifest": str(self.review.workflow_manifest_path),
                "workflow_manifest_sha256": self.review.workflow_manifest_sha256,
                "analysis_manifest": str(self.review.bundle_manifest_path),
                "analysis_manifest_sha256": self.review.bundle_manifest_sha256,
            },
            "technical_summary": {
                "diagnostic_warning": self.diagnostic_warning,
                "optimizer_converged": self.review.optimizer_converged,
                "termination_reason": self.review.optimizer_termination_reason,
                "completed_cycles_or_iterations": self.review.optimizer_cycles_completed,
                "configured_maximum": self.review.optimizer_max_cycles,
                "execution_duration_seconds": self.review.execution_duration_seconds,
                "stop_interpretation": self.review.optimizer_stop_interpretation,
            },
            "shape_space_method": {
                "method_id": self.review.pca_method_id,
                "label": self.review.pca_method_label,
                "generic_rbf_kernel_pca": False,
                **(
                    {
                        "atlas_subject_count": len(self.subjects),
                        "pca_subject_count": len(self.pca_cohort["included_subjects"]),
                        "qc_cohort": dict(self.pca_cohort),
                    }
                    if self.pca_cohort is not None
                    else {}
                ),
            },
            "registration_qc": {
                "metric": self.residual_metric,
                **({"registration_geometry": self.review.registration_geometry}
                   if self.review.registration_geometry else {}),
                "distance_definition": metric_definition(self.review),
                "subject_count": len(self.subjects),
                "review_required_count": sum(item.review_required for item in self.subjects),
                "inspection_priority_count": sum(
                    item.inspection_priority for item in self.subjects
                ),
                "researcher_reviewed_count": sum(
                    item.researcher_decision != "unreviewed" for item in self.subjects
                ),
                "unreviewed_count": sum(
                    item.researcher_decision == "unreviewed" for item in self.subjects
                ),
                "scientific_boundary": (
                    "The robust upper-tail rule prioritizes visual inspection. It is not an "
                    "automatic biological outlier or exclusion rule. Residual values from "
                    "different engine objectives are not assumed to share a scale. Unflagged, "
                    "unreviewed specimens are not counted as visually approved. A relative "
                    "screen can miss uniformly poor fits."
                ),
                "subjects": [item.as_manifest() for item in self.subjects],
            },
            "user_decisions": dict(self.decisions),
            "sensitivity": self.sensitivity,
            "template_robustness": self.template_robustness,
            "fixed_template_holdout": self.holdout,
            "pca_stability": self.pca_stability,
            "claim_matrix": [claim.as_manifest() for claim in self.claims],
            "methods_text": self.methods_text,
            "scientific_boundaries": list(self.review.scientific_boundaries),
            "evidence_sources": [
                {"role": role, "path": str(path), "sha256": digest}
                for role, path, digest in self.evidence_sources
            ],
        }


@dataclass(frozen=True)
class ScientificReportArtifact:
    """One written report directory and its verified manifest."""

    directory: Path
    manifest: Mapping[str, Any]


def default_scientific_report_directory(run_directory: Path | str) -> Path:
    """Return a sibling destination so immutable Modern runs remain untouched."""

    run = Path(run_directory).expanduser().resolve()
    return run.parent / f"{run.name}-scientific-report"


def _canonical_json(value: object) -> str:
    return (
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )


def _review_atlas(
    run_directory: Path | str, *, bundle_directory: Path | None = None,
    legacy_qc: bool = False, legacy_surface: bool = False, distance_only: bool = False,
) -> ModernResultReview:
    run = Path(run_directory).expanduser().resolve()
    try:
        from diffeoforge.legacy_results.workflow import MANIFEST_NAME as modern_manifest

        if (run / modern_manifest).is_file():
            return review_modern_result(run)
        if bundle_directory is not None:
            return review_reference_result(
                run, create_pca_if_missing=False, bundle_directory=bundle_directory,
                legacy_qc=legacy_qc, legacy_surface=legacy_surface, _distance_only=distance_only,
            )
        from diffeoforge.desktop.reference_result_review import review_current_reference_result

        return review_current_reference_result(run, create_pca_if_missing=False)
    except (OSError, RuntimeError, TypeError, ValueError, ModernResultReviewError) as error:
        raise ScientificReportError(f"Atlas result did not verify: {error}") from error


def _safe_run_file(review: ModernResultReview, value: object, *, label: str) -> Path:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ScientificReportError(f"{label} path is not a safe POSIX-style path")
    relative = Path(value)
    if relative.is_absolute() or any(part in {".", ".."} for part in relative.parts):
        raise ScientificReportError(f"{label} path is unsafe")
    path = review.run_directory.joinpath(*relative.parts)
    try:
        path.resolve().relative_to(review.run_directory)
    except ValueError as error:
        raise ScientificReportError(f"{label} escapes the verified run") from error
    if path.is_symlink() or not path.is_file():
        raise ScientificReportError(f"{label} is absent or symbolic")
    return path


def _verified_workflow(review: ModernResultReview) -> dict[str, Any]:
    try:
        raw = review.workflow_manifest_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != review.workflow_manifest_sha256:
            raise ScientificReportError("The workflow manifest changed after verification")
        return json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ScientificReportError("Could not reread the verified workflow manifest") from error


def _effective_config(review: ModernResultReview, workflow: Mapping[str, Any]) -> dict[str, Any]:
    if review.engine_route == "deformetrica_reference":
        config = workflow.get("effective_config")
    else:
        config_record = workflow.get("config")
        if not isinstance(config_record, Mapping):
            raise ScientificReportError("Modern workflow has no configuration record")
        config_path = _safe_run_file(
            review,
            config_record.get("effective_path"),
            label="Effective configuration",
        )
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ScientificReportError("Effective Modern configuration is unreadable") from error
    if not isinstance(config, dict):
        raise ScientificReportError("Verified run does not expose an effective configuration")
    return config


def _residuals(review: ModernResultReview) -> tuple[tuple[str, float], ...]:
    if review.registration_qc:
        return tuple((item.subject_name, item.residual_p95) for item in review.registration_qc)
    if review.engine_route == "deformetrica_reference":
        raise ScientificReportError("Verified full-cohort registration distances are unavailable")
    try:
        bundle = json.loads(review.bundle_manifest_path.read_text(encoding="utf-8"))
        values = tuple((str(item["label"]), float(item["residual"])) for item in bundle["subjects"])
    except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise ScientificReportError("Subject residual evidence is unreadable") from error
    if not values or any(not math.isfinite(value) or value < 0 for _, value in values):
        raise ScientificReportError("Subject residual evidence is empty or non-finite")
    return values


def _load_decisions(
    review: ModernResultReview,
    decision_review: Path | str | None,
    *,
    expected_subjects: set[str],
    pca_cohort: Mapping[str, Any] | None = None,
    load_current: bool = True,
) -> tuple[dict[str, str], tuple[str, Path, str] | None]:
    if decision_review is None:
        if not load_current and pca_cohort is None:
            return {}, None
        try:
            finalized = load_finalized_registration_qc_review(review)
        except ModernResultReviewError as error:
            raise ScientificReportError(str(error)) from error
        if finalized is None:
            if pca_cohort is not None:
                raise ScientificReportError("The selected PCA needs its finalized visual review")
            return {}, None
        source = finalized.path
    else:
        source = Path(decision_review).expanduser().absolute()
    if source.is_symlink() or not source.is_file():
        raise ScientificReportError(f"Decision review is missing or symbolic: {source}")
    try:
        data = source.read_bytes()
        payload = json.loads(data.decode("utf-8"))
        bound = payload["source"]
        subjects = payload["subjects"]
    except (KeyError, OSError, TypeError, ValueError) as error:
        raise ScientificReportError("Decision review is unreadable or incomplete") from error
    if not isinstance(bound, Mapping) or (
        any(bound.get(key) != value for key, value in review.registration_source.items())
        or bound.get("registration_metric") != review.registration_source.get("registration_metric")
        or bound.get("registration_geometry") != review.registration_geometry
        or (
            (review.registration_qc_definition is not None or "distance_definition" in payload)
            and payload.get("distance_definition") != metric_definition(review)
        )
    ):
        raise ScientificReportError("Decision review belongs to different atlas evidence")
    digest = hashlib.sha256(data).hexdigest()
    if pca_cohort is not None and digest != pca_cohort["review_sha256"]:
        raise ScientificReportError("Decision review differs from the review used for the PCA")
    if not isinstance(subjects, list):
        raise ScientificReportError("Decision review subject records are invalid")
    decisions: dict[str, str] = {}
    for item in subjects:
        if not isinstance(item, Mapping):
            raise ScientificReportError("Decision review subject record is invalid")
        name = item.get("subject_name")
        decision = item.get("decision")
        if not isinstance(name, str) or decision not in ("pass", "uncertain", "fail", "unreviewed"):
            raise ScientificReportError("Decision review contains an invalid decision")
        if name not in expected_subjects:
            raise ScientificReportError(f"Decision review contains an unknown subject: {name}")
        if name in decisions:
            raise ScientificReportError("Decision review contains a duplicate subject")
        decisions[name] = str(decision)
    if pca_cohort is not None:
        # A finalized review lists every atlas subject. The PCA stores only
        # explicit decisions, so inclusion alone never implies visual approval.
        expected = dict.fromkeys(expected_subjects, "unreviewed")
        expected.update(pca_cohort["decisions"])
        if decisions != expected:
            raise ScientificReportError("Decision review does not match the verified PCA cohort")
    return decisions, ("registration_qc_review", source, digest)


def _parameter_values(config: Mapping[str, Any]) -> dict[str, float]:
    try:
        model = config["model"]
        attachment = model["attachment"]
        deformation = model["deformation"]
        values = {
            "attachment_kernel_width": float(attachment["kernel_width"]),
            "deformation_kernel_width": float(deformation["kernel_width"]),
            "timepoints": float(deformation["timepoints"]),
        }
        if "initial_control_point_spacing" in deformation:
            values["initial_control_point_spacing"] = float(
                deformation["initial_control_point_spacing"]
            )
        if "noise_std" in model:
            values["noise_std"] = float(model["noise_std"])
        elif "noise_variance" in model:
            values["noise_variance"] = float(model["noise_variance"])
    except (KeyError, TypeError, ValueError) as error:
        raise ScientificReportError("Effective model parameters are incomplete") from error
    return values


def _matches_finalist(config: Mapping[str, Any], expected: Mapping[str, float]) -> bool:
    actual = _parameter_values(config)
    return all(
        key in actual and math.isclose(actual[key], float(value), rel_tol=1e-12, abs_tol=1e-15)
        for key, value in expected.items()
    )


def _validation_evidence(
    directory: Path | str | None,
    atlas: Mapping[str, Any],
    sensitivity_assessment: Path | str | None = None,
) -> tuple[dict[str, Any] | None, tuple[tuple[str, Path, str], ...]]:
    detailed = None
    detailed_source = None
    if sensitivity_assessment is not None:
        artifact = verify_reference_sensitivity_assessment(sensitivity_assessment)
        detailed = artifact.manifest
        detailed_source = artifact.artifact_directory / SENSITIVITY_ASSESSMENT_JSON
        detailed_study = Path(str(detailed["source"]["validation_study_directory"])).resolve()
        if directory is None:
            directory = detailed_study
        elif Path(directory).expanduser().resolve() != detailed_study:
            raise ScientificReportError(
                "Sensitivity assessment is not bound to the supplied Validation Lab study"
            )
    if directory is None:
        return None, ()
    snapshot = load_reference_validation_study(directory)
    assessment = snapshot.assessment
    if snapshot.status != "completed" or assessment is None or snapshot.report_json_path is None:
        raise ScientificReportError("Sensitivity study is not complete")
    selected = next(
        (
            item
            for item in snapshot.plan.finalists
            if item.finalist_id == assessment.recommended_finalist_id
        ),
        None,
    )
    digest = bind_validation_study(atlas, snapshot)
    matches = selected is not None and _matches_finalist(atlas["effective_config"], selected.values)
    if detailed is not None and (
        detailed["source"]["study_id"] != snapshot.study_id
        or detailed["source"]["validation_manifest_sha256"] != digest
        or detailed["source"]["parent_assessment_status"] != assessment.status
        or detailed["source"]["parent_recommended_finalist_id"]
        != assessment.recommended_finalist_id
    ):
        raise ScientificReportError(
            "Sensitivity assessment study identity or preference differs from the Validation Lab"
        )
    value = {
        "study_id": snapshot.study_id,
        "study_manifest_sha256": digest,
        "status": assessment.status,
        "recommended_finalist_id": assessment.recommended_finalist_id,
        "winner_support": assessment.winner_support,
        "confidence": assessment.confidence,
        "final_atlas_matches_recommendation": matches,
        "warnings": list(assessment.warnings),
        "remaining_gates": list(assessment.next_gates),
        "automatic_assessment": (
            None
            if detailed is None
            else {
                "status": detailed["status"],
                "gates": detailed["gates"],
                "search_boundary": detailed["search_boundary"],
                "pairwise_comparison_count": len(detailed["pairwise_comparisons"]),
                "warnings": detailed["warnings"],
                "next_step": detailed["next_step"],
            }
        ),
        "claim_boundary": (
            "Stability is limited to the frozen finalist search space and cohorts. "
            "It is not a universal parameter optimum."
        ),
    }
    source = snapshot.report_json_path
    sources = [("sensitivity_study", source, sha256_file(source))]
    if detailed_source is not None:
        sources.append(
            (
                "automatic_sensitivity_assessment",
                detailed_source,
                sha256_file(detailed_source),
            )
        )
    return value, tuple(sources)


def _holdout_evidence(
    directory: Path | str | None,
    sensitivity: Mapping[str, Any] | None,
    atlas: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, tuple[str, Path, str] | None]:
    if directory is None:
        return None, None
    snapshot = load_reference_holdout_study(directory)
    assessment = snapshot.assessment
    if snapshot.status != "completed" or assessment is None or snapshot.report_json_path is None:
        raise ScientificReportError("Fixed-template holdout study is not complete")
    parent = load_reference_validation_study(snapshot.parent_study_directory)
    if parent.status != "completed" or parent.assessment is None:
        raise ScientificReportError("Holdout parent training study is incomplete")
    digest = bind_validation_study(atlas, parent)
    if sensitivity is not None and (
        snapshot.parent_study_id != sensitivity["study_id"]
        or digest != sensitivity["study_manifest_sha256"]
    ):
        raise ScientificReportError("Holdout study is not bound to the supplied sensitivity study")
    selected = next(
        (f for f in parent.plan.finalists if f.finalist_id == assessment.preferred_finalist_id),
        None,
    )
    value = {
        "study_id": snapshot.study_id,
        "study_manifest_sha256": bind_holdout_study(snapshot, parent),
        "parent_manifest_sha256": digest,
        "final_atlas_matches_preference": selected is not None
        and _matches_finalist(atlas["effective_config"], selected.values),
        "parent_study_id": snapshot.parent_study_id,
        "status": assessment.status,
        "preferred_finalist_id": assessment.preferred_finalist_id,
        "subject_support": assessment.subject_support,
        "subject_count": assessment.subject_count,
        "agrees_with_training_preference": assessment.agrees_with_training_preference,
        "warnings": list(assessment.warnings),
        "remaining_gates": list(assessment.next_gates),
        "claim_boundary": (
            "Fixed-template heldout registration is out-of-sample geometric evidence. "
            "It is not proof of biological validity or a universal optimum."
        ),
    }
    source = snapshot.report_json_path
    return value, ("fixed_template_holdout", source, sha256_file(source))


def _template_robustness_evidence(
    directory: Path | str | None,
    atlas: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, tuple[str, Path, str] | None]:
    if directory is None:
        return None, None
    snapshot = load_reference_template_robustness_study(directory)
    if (
        snapshot.status != "completed"
        or snapshot.assessment is None
        or snapshot.report_json_path is None
    ):
        raise ScientificReportError("Multi-start template-robustness study is not complete")
    assessment = snapshot.assessment
    value = {
        "study_id": snapshot.study_id,
        "study_manifest_sha256": bind_template_study(atlas, snapshot),
        "status": assessment["status"],
        "arm_count": assessment["arm_count"],
        "subject_count": assessment["subject_count"],
        "gates": assessment["gates"],
        "warnings": assessment["warnings"],
        "next_step": assessment["next_step"],
        "claim_boundary": assessment["claim_scope"],
    }
    source = snapshot.report_json_path
    return value, ("template_robustness", source, sha256_file(source))


def _pca_stability_evidence(
    directory: Path | str | None,
    review: ModernResultReview,
) -> tuple[dict[str, Any] | None, tuple[str, Path, str] | None]:
    if directory is None:
        return None, None
    root = Path(directory).expanduser().resolve()
    if review.engine_route == "deformetrica_reference":
        manifest_path = root / REFERENCE_PCA_STABILITY_MANIFEST
        if not manifest_path.is_file():
            raise ScientificReportError("A reference atlas needs reference PCA stability evidence")
        artifact = verify_reference_pca_stability(root)
    else:
        from diffeoforge.legacy_results.pca import (  # local optional-heavy import
            MODERN_PCA_STABILITY_MANIFEST,
            verify_modern_pca_stability,
        )

        manifest_path = root / MODERN_PCA_STABILITY_MANIFEST
        if not manifest_path.is_file():
            raise ScientificReportError("PCA stability artifact type is not recognized")
        artifact = verify_modern_pca_stability(root)
    if not any(
        record["manifest_sha256"] == review.bundle_manifest_sha256
        and Path(record["bundle_directory"]).resolve() == review.bundle_directory.resolve()
        for record in (artifact.manifest["reference"], artifact.manifest["comparison"])
    ):
        raise ScientificReportError("Stability analysis does not include the selected PCA bundle")
    evidence = artifact.evidence
    value = {
        "score_linear_cka": evidence.score_linear_cka,
        "score_distance_rank_correlation": evidence.score_distance_rank_correlation,
        "reference_component_count": evidence.reference_component_count,
        "comparison_component_count": evidence.comparison_component_count,
        "variance_target": evidence.variance_target,
        "feature_subspace_available": evidence.feature_subspace_available,
        "minimum_principal_cosine": evidence.minimum_principal_cosine,
        "rms_principal_sine": evidence.rms_principal_sine,
        "limitations": list(evidence.limitations),
        "claim_boundary": (
            "PCA stability describes reproducibility of fitted numerical shape structure, "
            "not biological meaning or group separation."
        ),
    }
    return value, ("pca_stability", manifest_path, sha256_file(manifest_path))


def _registration_methods(review: ModernResultReview) -> str:
    definition = metric_definition(review)
    if definition is None:
        return "The recorded attachment residual was used to prioritize visual inspection."
    if definition["version"] in ("atlas-point-to-surface-v1", "atlas-point-to-surface-v2"):
        engine = ("MeshLab" if definition["version"] == "atlas-point-to-surface-v1"
                  else "A Float64 bounding volume hierarchy")
        seeds = ", ".join(str(seed) for seed in definition["seeds"])
        description = (
            f"Each of {definition['repeats']} repeats sampled {definition['samples_per_repeat']} "
            f"points per surface (seeds {seeds}). Triangles were selected at equal-area "
            "stratum midpoints in face order. Uniform barycentric sampling within triangles "
            f"used the same seed on both surfaces in each repeat. {engine} measured unsigned "
            "Euclidean distances to the closest point on the full opposite triangle mesh. "
            "The point-to-surface P95 was the maximum of the linearly interpolated 95th "
            "percentiles across both directions and both repeats. It was also expressed "
            "as a percentage of the target's axis-aligned bounding-box diagonal."
        )
    elif definition["version"] == "nearest-vertex-v1":
        description = (
            "Historical nearest-vertex P95 used up to 5,000 evenly indexed vertices per mesh. "
            "Euclidean distances to the nearest selected opposing vertex were pooled across "
            "both directions before taking the linearly interpolated 95th percentile."
        )
    else:
        raise ScientificReportError("Unrecognized registration distance definition")
    if review.registration_geometry:
        description += (
            " Full-resolution transverse self-crossings also required visual review. "
            "New crossing pairs were identified by triangle indices relative to the estimated "
            "template. Touches and coplanar contacts were excluded. Pair counts can reflect "
            "multiple triangles in one region."
        )
    return (
        f"{description} The visual review screen used the absolute P95 in mesh coordinates. "
        "Values strictly above Q3 + 1.5 × IQR (linearly interpolated quartiles) were flagged. "
        "Cohorts with fewer than four specimens required review of every specimen. "
        "Uncertain and implausible ratings also required review."
    )


def _numerical_methods(engine_route, config):
    """Report the recorded numerical contract independently of the observed stop."""
    if engine_route != "deformetrica_reference":
        return ""
    from diffeoforge.reference_production import PROFILE, active

    if not active(config):
        return "This atlas used the historical Deformetrica numerical workflow. "
    integration = (
        "explicit midpoint shooting and Heun transport with the stored endpoint field"
        if config["model"]["deformation"]["use_rk2"] else "explicit Euler shooting and transport"
    )
    text = (
        f"Numerical profile {PROFILE} used binary64 arithmetic throughout geometry, "
        "kernel evaluation, regularization, objective and gradient calculations. "
        f"Integration used {integration}. "
    )
    if config["optimization"]["method"] != "gradient_ascent":
        return text
    from diffeoforge.reference_joint_batch import PROFILE as ranges
    from diffeoforge.reference_joint_curvature import PROFILE as curvature

    profile = config["optimization"].get("line_search_profile")
    if profile == curvature:
        text += (
            "The joint atlas used preconditioned limited-memory BFGS ascent with up to "
            "ten accepted curvature pairs and adaptive block scaling. The 64 MiB history "
            "limit leaves only block scaling when one pair exceeds this limit. "
            "The solver used a safeguarded strong Wolfe line search (safeguarded-ascent-v1). "
        )
    else:
        text += (
            "Gradient ascent used a safeguarded strong Wolfe line search "
            "(safeguarded-ascent-v1). "
        )
    if profile:
        text += (
            "The joint search used objective-scaled proposals and safeguarded "
            f"quadratic interpolation for losing upper endpoints ({profile}). "
        )
        if profile in (ranges, curvature) and config["runtime"].get("device") == "cuda":
            text += (
                "Eligible CUDA evaluations grouped the RK2 trajectories in independent "
                "specimen ranges, retaining each specimen's full kernel sums. "
            )
        if profile in ("loss-screened-proposals-v1", ranges, curvature):
            text += (
                "The solver could omit the backward pass for clearly losing upper "
                "endpoints after evaluating the full objective. Every accepted step "
                "required the full gradient and the same strong Wolfe checks. "
            )
    mode = config.get("project", {}).get("atlas_stop", {}).get("mode", "optimizer_convergence")
    policy = config.get("project", {}).get("atlas_stop", {})
    if policy.get("version") == 3:
        if policy["monitor"]:
            text += (
                "Secondary stopping criteria were evaluated passively. First observed hits "
                "and their tracking intervals are recorded separately from the final atlas. "
            )
        if mode == "gradient_convergence":
            text += f"The scaled raw gradient tolerance was {policy['tolerance']!r}. "
        elif mode == "deformetrica_convergence":
            text += (
                f"The original Deformetrica 4.3 objective-change rule used a strict tolerance "
                f"of {policy['tolerance']!r} relative to the cumulative objective gain from "
                "the joint origin. The production solver retained its own search trajectory. "
            )
    if mode == "optimizer_convergence":
        tolerance = config["optimization"]["convergence_tolerance"]
        text += f"The scaled raw gradient tolerance was {float(tolerance):g}. "
    elif mode == "morphospace_stability":
        text += (
            "Every 25 accepted joint iterations, automatic stability required changes below "
            "1% in cohort distances and below 2% in every individual distance profile over "
            "both 200 and 400 accepted iterations. "
        )
    elif mode == "iteration_target":
        text += "The stopping rule targeted a fixed number of accepted iterations. "
    return text


def _methods(
    review: ModernResultReview,
    config: Mapping[str, Any],
    pca_cohort: Mapping[str, Any] | None = None,
) -> str:
    model = config["model"]
    attachment = model["attachment"]
    deformation = model["deformation"]
    optimization = config["optimization"]
    preprocessing = config.get("preprocessing", {})
    procrustes = preprocessing.get("procrustes", {}) if isinstance(preprocessing, Mapping) else {}
    dataset = next((item.value for item in review.overview if item.label == "Dataset"), "unknown")
    engine = next(
        (item.value for item in review.overview if item.label == "Engine"),
        review.engine_route,
    )
    optimizer_method = optimization.get("method", "block-coordinate optimization")
    pca_method = review.pca_method_label
    noise = (
        f"noise standard deviation {float(model['noise_std']):g}"
        if "noise_std" in model
        else f"noise variance {float(model['noise_variance']):g}"
    )
    if "procrustes" not in preprocessing:
        gpa_text = (
            "Pre-alignment provenance was not represented in this atlas-run configuration; "
            "any landmarks used upstream were not used as an atlas attachment term."
        )
    elif bool(procrustes.get("enabled", False)):
        scaling_mode = procrustes.get("scaling_mode")
        if isinstance(scaling_mode, str):
            scaling_descriptions = {
                "pams_surface_area_weighted_rms": (
                    "specimen size was removed from each complete surface using its "
                    "area-weighted RMS radius"
                ),
                "pams_surface_vertex_centroid_size": (
                    "specimen size was removed using complete-surface vertex centroid "
                    "size, matching the published PAMS definition"
                ),
                "preserve_size": "complete-surface specimen size was preserved",
                "landmark_centroid_size_legacy": (
                    "specimen size was removed using landmark centroid size (legacy mode)"
                ),
                "landmark_rigid_gpa_legacy": (
                    "specimen size was preserved using the legacy rigid-GPA route"
                ),
            }
            scaling_text = scaling_descriptions.get(
                scaling_mode, f"the declared scaling mode was {scaling_mode}"
            )
            gpa_text = (
                "Homologous landmarks determined translation and orientation during "
                f"pre-alignment; {scaling_text}. Landmarks were not used as an atlas "
                "attachment term."
            )
        else:
            gpa_text = (
                "Generalized Procrustes pre-alignment was enabled; its landmarks were "
                "used only for pre-alignment and not as an atlas attachment term."
            )
    else:
        gpa_text = (
            "Generalized Procrustes pre-alignment was disabled, and no landmark atlas "
            "attachment term was used."
        )
    return (
        f"A deterministic surface atlas was fitted in DiffeoForge using {engine} to {dataset}. "
        f"The attachment was {attachment['type']} with kernel width "
        f"{float(attachment['kernel_width']):g}; deformation kernel width was "
        f"{float(deformation['kernel_width']):g} with {int(deformation['timepoints'])} "
        f"time points and {noise}. {gpa_text} Optimization used {optimizer_method}. "
        f"{_numerical_methods(review.engine_route, config)}"
        "Subject shape variation was summarized using "
        f"{pca_method} of subject-specific initial momenta. "
        + (
            "This is a tangent approximation to PGA (Vaillant et al., 2004, "
            "doi:10.1016/j.neuroimage.2004.07.023; Fletcher et al., 2004, "
            "doi:10.1109/TMI.2004.831793), not exact nonlinear PGA or an intrinsic mean. "
            if review.pca_method_id == "lddmm_deformation_kernel_pca"
            else ""
        )
        + _registration_methods(review)
        + (
            " PCA was fitted after the required visual review. "
            f"It included {len(pca_cohort['included_subjects'])} specimens and excluded "
            f"{len(pca_cohort['excluded_subjects'])} explicitly rated Implausible. "
            "The atlas and reconstruction QC retain the complete cohort."
            if pca_cohort is not None
            else ""
        )
    )


def _diagnostic_warning(review: ModernResultReview) -> str:
    """Keep the original stop visible independently of QC and PCA completion."""
    if not incomplete_atlas_warning(review):
        return ""
    detail = review.optimizer_stop_interpretation or review.atlas_stop_label
    return (
        f"Atlas incomplete. {detail or 'The stopping criterion could not be verified.'} "
        "Use these reconstructions and PCA results for diagnosis only."
    )


def _claim_matrix(
    review: ModernResultReview,
    subjects: tuple[SubjectQC, ...],
    sensitivity: Mapping[str, Any] | None,
    template_robustness: Mapping[str, Any] | None,
    holdout: Mapping[str, Any] | None,
    pca_stability: Mapping[str, Any] | None,
    *,
    historical_claims: bool = False,
) -> tuple[ScientificClaim, ...]:
    if review.optimizer_converged is True:
        optimizer_status: ClaimStatus = "supported"
        optimizer_evidence = "The Modern optimizer recorded its convergence criterion."
    elif review.optimizer_converged is False:
        optimizer_status = "not_supported"
        optimizer_evidence = "The atlas completed but the Modern convergence criterion was not met."
    else:
        optimizer_status = "partial"
        optimizer_evidence = (
            review.optimizer_stop_interpretation
            or "The external engine completed; exact optimizer convergence is not established."
        )
    if not historical_claims and (warning := _diagnostic_warning(review)):
        optimizer_status = "not_supported"
        optimizer_evidence = warning
    reviewed = sum(item.researcher_decision != "unreviewed" for item in subjects)
    implausible = sum(item.researcher_decision == "fail" for item in subjects)
    uncertain = sum(item.researcher_decision == "uncertain" for item in subjects)
    registration_status: ClaimStatus = (
        "not_supported"
        if implausible
        else "supported"
        if subjects and all(item.researcher_decision == "pass" for item in subjects)
        else "partial"
    )
    sensitivity_status: ClaimStatus = "not_assessed"
    sensitivity_evidence = "No verified neighboring-parameter study was supplied."
    if sensitivity is not None:
        automatic = sensitivity["automatic_assessment"]
        sensitivity_status = "partial"
        if (
            sensitivity["status"] == "robust_within_search_space"
            and sensitivity["final_atlas_matches_recommendation"]
            and automatic is not None
            and automatic["status"] == "stable_within_tested_neighborhood"
        ):
            sensitivity_status = "supported"
        sensitivity_evidence = (
            f"Validation Lab status {sensitivity['status']}; winner support "
            f"{sensitivity['winner_support']}; final-atlas parameter match="
            f"{sensitivity['final_atlas_matches_recommendation']}; automatic assessment="
            f"{None if automatic is None else automatic['status']}."
        )
    holdout_status: ClaimStatus = "not_assessed"
    holdout_evidence = "No verified fixed-template heldout study was supplied."
    if holdout is not None:
        holdout_status = (
            "supported"
            if holdout["status"] == "confirmed_on_holdout"
            and holdout["final_atlas_matches_preference"]
            else "partial"
        )
        holdout_evidence = (
            f"Holdout status {holdout['status']} on {holdout['subject_count']} subjects; "
            f"paired support {holdout['subject_support']}. "
            f"Final atlas matches preferred settings: {holdout['final_atlas_matches_preference']}."
        )
    pca_status: ClaimStatus = "not_assessed" if pca_stability is None else "partial"
    pca_evidence = (
        "No verified paired PCA stability artifact was supplied."
        if pca_stability is None
        else (
            f"Score linear CKA {pca_stability['score_linear_cka']:.6g}; score-distance "
            f"rank correlation {pca_stability['score_distance_rank_correlation']:.6g}. "
            "No universal pass threshold was imposed."
        )
    )
    return (
        ScientificClaim(
            "execution_integrity",
            "Run execution and artifact integrity",
            "supported",
            "The atlas and analysis manifests were independently reverified.",
            "Integrity does not establish scientific validity.",
        ),
        ScientificClaim(
            "optimizer_convergence",
            "Optimizer convergence",
            optimizer_status,
            optimizer_evidence,
            "Convergence of the numerical objective is not biological validation.",
        ),
        ScientificClaim(
            "registration_quality",
            "Full-cohort registration plausibility",
            registration_status,
            f"{len(subjects)} subject residuals; {reviewed} explicit researcher decisions; "
            f"{implausible} implausible, {uncertain} uncertain.",
            "Review completion is not plausibility approval. Residual rank is an inspection "
            "aid, not an exclusion rule.",
        ),
        ScientificClaim(
            "parameter_sensitivity",
            "Robustness to neighboring parameters",
            sensitivity_status,
            sensitivity_evidence,
            "Any support is limited to the predeclared tested search space.",
        ),
        ScientificClaim(
            "heldout_generalization",
            "Fixed-template heldout generalization",
            holdout_status,
            holdout_evidence,
            "Heldout geometric fit is not anatomy-specific biological validation.",
        ),
        ScientificClaim(
            "pca_stability",
            "PCA structure stability",
            pca_status,
            pca_evidence,
            "Stable numerical axes do not acquire biological meaning automatically.",
        ),
        ScientificClaim(
            "template_robustness",
            "Robustness to starting template or bootstrap atlas",
            (
                "not_assessed"
                if template_robustness is None
                else (
                    "supported"
                    if template_robustness["status"] == "stable_across_tested_start_templates"
                    else "partial"
                )
            ),
            (
                "No verified multi-start or bootstrap-template study was supplied."
                if template_robustness is None
                else (
                    f"Multi-start status {template_robustness['status']} across "
                    f"{template_robustness['arm_count']} initial templates."
                )
            ),
            "This report does not infer template independence from parameter sensitivity.",
        ),
        ScientificClaim(
            "biological_validity",
            "Independent study-specific validity",
            "not_assessed",
            "No independent study-specific evidence is part of this numerical atlas report.",
            "GPA landmarks and downstream measurements are not atlas validation data unless "
            "a separate validation design establishes that role.",
        ),
    )


def collect_scientific_atlas_report(
    run_directory: Path | str,
    *,
    validation_study: Path | str | None = None,
    sensitivity_assessment: Path | str | None = None,
    template_robustness: Path | str | None = None,
    holdout_study: Path | str | None = None,
    pca_stability: Path | str | None = None,
    decision_review: Path | str | None = None,
    created_at: str | None = None,
) -> ScientificAtlasReport:
    """Reverify and compose all supplied evidence without changing any source."""

    return _compose_report(
        _review_atlas(run_directory),
        validation_study=validation_study,
        sensitivity_assessment=sensitivity_assessment,
        template_robustness=template_robustness,
        holdout_study=holdout_study,
        pca_stability=pca_stability,
        decision_review=decision_review,
        created_at=created_at,
    )


def _compose_report(
    review: ModernResultReview,
    *,
    validation_study: Path | str | None,
    sensitivity_assessment: Path | str | None,
    template_robustness: Path | str | None,
    holdout_study: Path | str | None,
    pca_stability: Path | str | None,
    decision_review: Path | str | None,
    created_at: str | None,
    load_current: bool = True,
    historical_claims: bool = False,
) -> ScientificAtlasReport:
    workflow = _verified_workflow(review)
    config = _effective_config(review, workflow)
    pca_cohort = None
    if review.engine_route == "deformetrica_reference":
        try:
            manifest_bytes = review.bundle_manifest_path.read_bytes()
            if hashlib.sha256(manifest_bytes).hexdigest() != review.bundle_manifest_sha256:
                raise ScientificReportError("The PCA manifest changed after verification")
            pca_cohort = json.loads(manifest_bytes).get("qc_cohort")
            if pca_cohort is not None and not load_current:
                # The review predates the selected PCA and binds to the original
                # registration manifest, which can be a legacy full-cohort PCA.
                review = _bind_reference_qc(review, initialize=False)
        except ModernResultReviewError as error:
            raise ScientificReportError(str(error)) from error
        except (OSError, ValueError) as error:
            raise ScientificReportError("The verified PCA manifest is unreadable") from error
    residuals = _residuals(review)
    surface_by_name = {item.subject_name: item.surface_qc for item in review.registration_qc}
    expected_subjects = {name for name, _ in residuals}
    if len(expected_subjects) != len(residuals):
        raise ScientificReportError("The verified atlas contains duplicate subject identifiers")
    decisions, decision_source = _load_decisions(
        review, decision_review, expected_subjects=expected_subjects, pca_cohort=pca_cohort,
        load_current=load_current,
    )
    threshold = _inspection_threshold(tuple(value for _, value in residuals))
    ranked = sorted(residuals, key=lambda item: (-item[1], item[0].casefold()))
    subjects = tuple(
        SubjectQC(
            rank=index,
            subject=name,
            residual=float(value),
            inspection_priority=threshold is not None and value > threshold,
            threshold=threshold,
            researcher_decision=decisions.get(name, "unreviewed"),
            surface_qc=surface_by_name.get(name),
        )
        for index, (name, value) in enumerate(ranked, start=1)
    )
    if review.engine_route != "deformetrica_reference" and any(
        path is not None
        for path in (validation_study, sensitivity_assessment, template_robustness, holdout_study)
    ):
        raise ScientificReportError("Reference studies cannot support an archived Modern atlas")
    try:
        sensitivity, sensitivity_sources = _validation_evidence(
            validation_study, workflow, sensitivity_assessment
        )
        holdout, holdout_source = _holdout_evidence(holdout_study, sensitivity, workflow)
        template_evidence, template_source = _template_robustness_evidence(
            template_robustness, workflow
        )
        stability, stability_source = _pca_stability_evidence(pca_stability, review)
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise ScientificReportError(f"Missing or invalid study provenance: {error}") from error
    sources = [
        ("workflow_manifest", review.workflow_manifest_path, review.workflow_manifest_sha256),
        ("analysis_manifest", review.bundle_manifest_path, review.bundle_manifest_sha256),
    ]
    sources.extend(sensitivity_sources)
    sources.extend(
        source
        for source in (
            decision_source,
            holdout_source,
            template_source,
            stability_source,
        )
        if source is not None
    )
    claims = _claim_matrix(
        review,
        subjects,
        sensitivity,
        template_evidence,
        holdout,
        stability,
        historical_claims=historical_claims,
    )
    timestamp = created_at or datetime.now(UTC).isoformat(timespec="seconds")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as error:
        raise ScientificReportError("created_at must be ISO-8601") from error
    if parsed.tzinfo is None:
        raise ScientificReportError("created_at must include a timezone offset")
    return ScientificAtlasReport(
        created_at=timestamp,
        review=review,
        effective_config=config,
        subjects=subjects,
        decisions=tuple(sorted(decisions.items())),
        claims=claims,
        sensitivity=sensitivity,
        template_robustness=template_evidence,
        holdout=holdout,
        pca_stability=stability,
        evidence_sources=tuple(sources),
        methods_text=" ".join(filter(None, (
            _diagnostic_warning(review), _methods(review, config, pca_cohort),
        ))),
        pca_cohort=pca_cohort,
    )


def _csv_text(headers: tuple[str, ...], rows: list[tuple[object, ...]]) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return output.getvalue()


def _residual_svg(report: ScientificAtlasReport) -> str:
    shown = report.subjects[: min(25, len(report.subjects))]
    width = 980
    row_height = 27
    height = 90 + row_height * len(shown)
    maximum = max((item.residual for item in shown), default=1.0) or 1.0
    bars = []
    for index, item in enumerate(shown):
        y = 56 + index * row_height
        bar_width = 590 * item.residual / maximum
        colour = "#b64a45" if item.inspection_priority else "#167d72"
        bars.append(
            f'<text x="8" y="{y + 15}" font-size="12">{html.escape(item.subject)}</text>'
            f'<rect x="300" y="{y}" width="{bar_width:.3f}" height="18" fill="{colour}"/>'
            f'<text x="{310 + bar_width:.3f}" y="{y + 14}" font-size="12">'
            f"{item.residual:.6g}</text>"
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Ranked subject residuals">'
        '<rect width="100%" height="100%" fill="white"/>'
        '<text x="8" y="24" font-size="17" font-weight="600" fill="#083d3a">'
        "Highest subject residuals — inspection priority only</text>" + "".join(bars) + "</svg>"
    )


def _data_uri_svg(value: str) -> str:
    encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _embedded_artifact_svg(report: ScientificAtlasReport, key: str) -> str | None:
    try:
        path = verify_result_artifact(report.review, key)
    except (KeyError, OSError, RuntimeError, ValueError, ModernResultReviewError):
        return None
    if path.suffix.casefold() != ".svg":
        return None
    try:
        value = path.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeError):
        return None
    if "<script" in value.casefold() or "http:" in value.casefold() or "https:" in value.casefold():
        return None
    return _data_uri_svg(value)


def render_scientific_report_html(report: ScientificAtlasReport) -> str:
    """Render a self-contained, script-free scientific review report."""

    payload = report.as_manifest()
    status_labels = {
        "supported": "Supported",
        "partial": "Partial evidence",
        "not_assessed": "Not assessed",
        "not_supported": "Not supported",
    }
    claim_rows = "".join(
        "<tr>"
        f"<td><strong>{html.escape(claim.label)}</strong></td>"
        f'<td><span class="status {claim.status}">{status_labels[claim.status]}</span></td>'
        f"<td>{html.escape(claim.evidence)}</td>"
        f"<td>{html.escape(claim.boundary)}</td>"
        "</tr>"
        for claim in report.claims
    )
    surface_header = (
        "<th>Target → reconstruction P95</th><th>Reconstruction → target P95</th>"
        "<th>Target diagonal</th><th>P95 (% of diagonal)</th>"
        if any(item.surface_qc is not None for item in report.subjects) else ""
    )
    if report.review.registration_geometry:
        surface_header += (
            "<th>Template crossing pairs</th><th>Fit crossing pairs</th>"
            "<th>New pairs</th><th>Faces in new pairs</th>"
        )

    def surface_cells(item: SubjectQC) -> str:
        if item.surface_qc is None:
            return ""
        cells = "".join(f"<td>{item.surface_qc[key]:.8g}</td>" for key in SURFACE_COLUMNS)
        if report.review.registration_geometry:
            cells += "".join(
                f"<td>{item.surface_qc['crossings'][k]}</td>" for k in CROSSING_COLUMNS
            )
        return cells

    subject_rows = "".join(
        "<tr>"
        f"<td>{item.rank}</td><td>{html.escape(item.subject)}</td>"
        f"<td>{item.residual:.8g}</td>"
        f"{surface_cells(item)}"
        f"<td>{'n/a' if item.threshold is None else 'yes' if item.inspection_priority else 'no'}"
        "</td>"
        f"<td>{'required' if item.review_required else 'optional'}</td>"
        f"<td>{html.escape(item.researcher_decision)}</td>"
        "</tr>"
        for item in report.subjects
    )
    decisions = dict(report.decisions)
    decision_summary = (
        ", ".join(
            f"{value}: {sum(item == value for item in decisions.values())}"
            for value in ("pass", "uncertain", "fail", "unreviewed")
        )
        or "No explicit researcher registration-QC decisions were supplied."
    )
    optimizer_plot = _embedded_artifact_svg(report, "optimizer-convergence-plot")
    cohort_text = ""
    scope_text = "All specimens remain included."
    if report.pca_cohort is not None:
        excluded = tuple(report.pca_cohort["excluded_subjects"])
        exclusion_text = (
            " Excluded from PCA after an Implausible rating: "
            + ", ".join(html.escape(name) for name in excluded)
            + "."
            if excluded
            else ""
        )
        cohort_text = (
            f"<p>Atlas cohort: {len(report.subjects)} specimens. "
            f"Reviewed PCA cohort: {len(report.pca_cohort['included_subjects'])} specimens."
            f"{exclusion_text}</p>"
        )
        scope_text = "The atlas retains all specimens."
    stop_warning = (
        '<div class="summary not_supported"><strong>'
        f'{html.escape(report.diagnostic_warning)}</strong></div>'
        if report.diagnostic_warning else ""
    )
    methods_title = "Diagnostic methods" if stop_warning else "Paper-ready methods draft"
    qc_warning = (
        '<div class="summary not_supported"><strong>Exploratory results — QC concerns:</strong> '
        f"{html.escape(decision_summary)}. {scope_text} Review completion "
        "is not scientific approval; interpret and share plots with this QC status.</div>"
        if any(value in {"uncertain", "fail"} for value in decisions.values())
        else ""
    )
    pca_plot = _embedded_artifact_svg(report, "pca-scree")
    figures = [
        f'<figure><img src="{_data_uri_svg(_residual_svg(report))}" alt="Ranked subject residuals">'
        "<figcaption>Descriptive ranking only; highlighted cases require visual "
        "review.</figcaption>"
        "</figure>"
    ]
    if optimizer_plot is not None:
        figures.append(
            f'<figure><img src="{optimizer_plot}" alt="Verified optimizer history">'
            "<figcaption>Verified optimizer history from the source result.</figcaption></figure>"
        )
    if pca_plot is not None:
        method = html.escape(report.review.pca_method_label)
        figures.append(
            f'<figure><img src="{pca_plot}" alt="Verified {method} scree plot">'
            f"<figcaption>Verified explained-variance plot for {method}; component axes "
            "are descriptive.</figcaption>"
            "</figure>"
        )
    evidence_cards = []
    if report.sensitivity is not None:
        automatic = report.sensitivity["automatic_assessment"]
        automatic_text = "not supplied" if automatic is None else str(automatic["status"])
        evidence_cards.append(
            "<div class='card'><h3>Neighboring-parameter sensitivity</h3>"
            f"<p>Status: <strong>{html.escape(str(report.sensitivity['status']))}</strong>; "
            f"winner support: {html.escape(str(report.sensitivity['winner_support']))}; "
            "final atlas matches recommendation: "
            f"{html.escape(str(report.sensitivity['final_atlas_matches_recommendation']))}; "
            f"automatic template/outlier/PCA assessment: "
            f"<strong>{html.escape(automatic_text)}</strong>.</p></div>"
        )
    if report.holdout is not None:
        evidence_cards.append(
            "<div class='card'><h3>Fixed-template holdout</h3>"
            f"<p>Status: <strong>{html.escape(str(report.holdout['status']))}</strong>; "
            f"{report.holdout['subject_count']} subjects; paired support "
            f"{html.escape(str(report.holdout['subject_support']))}.</p></div>"
        )
    if report.template_robustness is not None:
        evidence_cards.append(
            "<div class='card'><h3>Initial-template robustness</h3>"
            f"<p>Status: <strong>"
            f"{html.escape(str(report.template_robustness['status']))}</strong>; "
            f"{report.template_robustness['arm_count']} tested starts; "
            f"{report.template_robustness['subject_count']} subjects per arm.</p></div>"
        )
    if report.pca_stability is not None:
        evidence_cards.append(
            "<div class='card'><h3>PCA stability</h3>"
            f"<p>Linear CKA: {report.pca_stability['score_linear_cka']:.6g}; "
            "score-distance rank correlation: "
            f"{report.pca_stability['score_distance_rank_correlation']:.6g}.</p></div>"
        )
    if not evidence_cards:
        evidence_cards.append(
            "<div class='card'><h3>Additional robustness evidence</h3>"
            "<p>No sensitivity, fixed-template holdout, or paired PCA-stability artifact "
            "was supplied. The report marks these claims as not assessed.</p></div>"
        )
    boundaries = "".join(
        f"<li>{html.escape(value)}</li>" for value in report.review.scientific_boundaries
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="generator" content="DiffeoForge scientific atlas report {SCIENTIFIC_REPORT_VERSION}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>DiffeoForge scientific atlas report — {html.escape(report.review.project_name)}</title>
<style>
:root{{--ink:#123b39;--muted:#5d7472;--line:#cadbd8;--paper:#fff;--wash:#eef7f5;
--ok:#167d72;--partial:#9b6a16;--no:#a1443f}}*{{box-sizing:border-box}}
body{{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#f5f8f7;
color:var(--ink);line-height:1.5}}
main{{max-width:1180px;margin:32px auto;background:var(--paper);padding:38px 44px;
box-shadow:0 8px 30px #173b3920}}
h1,h2,h3{{line-height:1.2}}h1{{margin-bottom:4px}}.subtitle{{color:var(--muted);margin-top:0}}
.summary,.card{{border:1px solid var(--line);border-radius:10px;padding:16px 18px;
background:var(--wash)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px}}
table{{border-collapse:collapse;width:100%;font-size:14px}}
th,td{{border:1px solid var(--line);padding:9px;text-align:left;vertical-align:top}}
th{{background:var(--wash)}}
.status{{font-weight:650}}.supported{{color:var(--ok)}}.partial{{color:var(--partial)}}
.not_assessed,.not_supported{{color:var(--no)}}
figure{{margin:20px 0;border:1px solid var(--line);padding:12px}}
img{{max-width:100%;height:auto}}figcaption{{color:var(--muted);font-size:13px}}
code{{word-break:break-all}}
@media print{{body{{background:white}}main{{box-shadow:none;margin:0;max-width:none}}}}
</style></head><body><main>
<h1>Scientific atlas report</h1>
<p class="subtitle">{html.escape(report.review.project_name)} ·
{html.escape(report.engine_label)} · generated {html.escape(report.created_at)}</p>
{stop_warning}
<div class="summary"><strong>Interpretation:</strong> This report separates verified technical
evidence from scientific claims. A completed run, low residual, or stable PCA is never treated
as automatic biological validation.</div>
{qc_warning}
<h2>Claim matrix</h2><table><thead><tr><th>Question</th><th>Status</th>
<th>Evidence</th><th>Boundary</th></tr></thead><tbody>{claim_rows}</tbody></table>
<h2>Robustness evidence</h2><div class="grid">{"".join(evidence_cards)}</div>
<h2>Subject registration review</h2><p>Metric: {html.escape(report.residual_metric)}.
Researcher decisions: {html.escape(decision_summary)}</p>
{cohort_text}
<table><thead><tr><th>Rank</th><th>Subject</th><th>Residual</th>{surface_header}
<th>Above fence</th><th>Inspection</th><th>Decision</th></tr></thead>
<tbody>{subject_rows}</tbody></table>
<h2>Figures</h2>{"".join(figures)}
<h2>{methods_title}</h2><p>{html.escape(report.methods_text)}</p>
<h2>Scientific boundaries</h2><ul>{boundaries}</ul>
<h2>Reproducibility</h2><p>The adjacent JSON, CSV, methods text, and report manifest bind this
view to the exact source manifests and supplied evidence hashes. Project payload version:
<code>{html.escape(str(payload["report_version"]))}</code>.</p>
</main></body></html>"""


def _artifact_record(root: Path, path: Path) -> dict[str, object]:
    return {
        "path": path.relative_to(root).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _subject_csv(report: ScientificAtlasReport) -> str:
    definition = metric_definition(report.review) or {}
    return _csv_text(
        (
            "rank",
            "subject",
            "residual",
            "inspection_priority",
            "threshold",
            "researcher_decision",
            "review_required",
            "metric",
            "metric_version",
            *SURFACE_COLUMNS,
            *(CROSSING_COLUMNS if report.review.registration_geometry else ()),
        ),
        [
            (
                item.rank,
                item.subject,
                format(item.residual, ".17g"),
                str(item.inspection_priority).lower(),
                "" if item.threshold is None else format(item.threshold, ".17g"),
                item.researcher_decision,
                str(item.review_required).lower(),
                report.residual_metric,
                definition.get("version", ""),
                *(
                    "" if item.surface_qc is None else format(item.surface_qc[key], ".17g")
                    for key in SURFACE_COLUMNS
                ),
                *(tuple(item.surface_qc["crossings"][k] for k in CROSSING_COLUMNS)
                  if report.review.registration_geometry else ()),
            )
            for item in report.subjects
        ],
    )


def write_scientific_atlas_report(
    report: ScientificAtlasReport,
    destination: Path | str | None = None,
) -> ScientificReportArtifact:
    """Atomically publish an immutable report directory and verify it."""

    target = (
        default_scientific_report_directory(report.review.run_directory)
        if destination is None
        else Path(destination).expanduser().resolve()
    )
    if target.exists() or target.is_symlink():
        raise ScientificReportError(f"Scientific report destination already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{target.name}.tmp-{uuid.uuid4().hex}"
    temporary.mkdir()
    try:
        payload = report.as_manifest()
        write_text_safely(
            temporary / SCIENTIFIC_REPORT_JSON,
            _canonical_json(payload),
            overwrite=False,
        )
        write_text_safely(
            temporary / SCIENTIFIC_REPORT_HTML,
            render_scientific_report_html(report),
            overwrite=False,
        )
        write_text_safely(
            temporary / SCIENTIFIC_METHODS_TEXT,
            report.methods_text + "\n",
            overwrite=False,
        )
        write_text_safely(
            temporary / SCIENTIFIC_SUBJECTS_CSV,
            _subject_csv(report),
            overwrite=False,
        )
        write_text_safely(
            temporary / SCIENTIFIC_CLAIMS_CSV,
            _csv_text(
                ("claim_id", "label", "status", "evidence", "boundary"),
                [
                    (claim.claim_id, claim.label, claim.status, claim.evidence, claim.boundary)
                    for claim in report.claims
                ],
            ),
            overwrite=False,
        )
        write_text_safely(
            temporary / SCIENTIFIC_DECISIONS_CSV,
            _csv_text(
                ("subject", "decision"),
                [(subject, decision) for subject, decision in report.decisions],
            ),
            overwrite=False,
        )
        artifacts = [
            _artifact_record(temporary, path)
            for path in sorted(temporary.iterdir(), key=lambda item: item.name)
            if path.is_file()
        ]
        manifest = {
            "artifact_version": SCIENTIFIC_REPORT_VERSION,
            "created_at": report.created_at,
            "source": {
                "run_directory": str(report.review.run_directory),
                "distance_definition": metric_definition(report.review),
                **({"registration_geometry": report.review.registration_geometry}
                   if report.review.registration_geometry else {}),
                "validation_study": (
                    None
                    if report.sensitivity is None
                    else str(
                        next(
                            path.parent.parent
                            for role, path, _ in report.evidence_sources
                            if role == "sensitivity_study"
                        )
                    )
                ),
                "sensitivity_assessment": (
                    None
                    if report.sensitivity is None
                    or report.sensitivity["automatic_assessment"] is None
                    else str(
                        next(
                            path.parent
                            for role, path, _ in report.evidence_sources
                            if role == "automatic_sensitivity_assessment"
                        )
                    )
                ),
                "template_robustness": (
                    None
                    if report.template_robustness is None
                    else str(
                        next(
                            path.parent.parent
                            for role, path, _ in report.evidence_sources
                            if role == "template_robustness"
                        )
                    )
                ),
                "holdout_study": (
                    None
                    if report.holdout is None
                    else str(
                        next(
                            path.parent.parent
                            for role, path, _ in report.evidence_sources
                            if role == "fixed_template_holdout"
                        )
                    )
                ),
                "pca_stability": (
                    None
                    if report.pca_stability is None
                    else str(
                        next(
                            path.parent
                            for role, path, _ in report.evidence_sources
                            if role == "pca_stability"
                        )
                    )
                ),
                "decision_review": next(
                    (str(path) for role, path, _ in report.evidence_sources
                     if role == "registration_qc_review"),
                    None,
                ),
                "evidence": [
                    {"role": role, "path": str(path), "sha256": digest}
                    for role, path, digest in report.evidence_sources
                ],
            },
            "artifacts": artifacts,
            "verification_contract": (
                "Every output byte and every supplied source artifact is SHA-256 bound; "
                "the source atlas is independently reverified."
            ),
        }
        manifest_path = temporary / SCIENTIFIC_REPORT_MANIFEST
        write_text_safely(manifest_path, _canonical_json(manifest), overwrite=False)
        write_text_safely(
            temporary / SCIENTIFIC_REPORT_SIDECAR,
            sha256_file(manifest_path) + "\n",
            overwrite=False,
            encoding="ascii",
        )
        # A long export can outlive changes to the meshes or PCA files.
        # An unchanged manifest alone does not establish that the files remain.
        from diffeoforge.desktop.registration_release import verify_registration_surfaces

        try:
            for artifact in report.review.artifacts:
                if artifact.key.startswith("pca-"):
                    check_cancelled()
                    verify_result_artifact(report.review, artifact.key)
            verify_registration_surfaces(report.review)
        except ModernResultReviewError as error:
            raise ScientificReportError(str(error)) from error
        verified = _verify_scientific_atlas_report(temporary, reverify_source=False)
        result = ScientificReportArtifact(target, verified.manifest)
        check_cancelled()
        publish_directory_exclusive(temporary, target)
        return result
    except BaseException:
        if temporary.exists():
            shutil.rmtree(temporary)
        raise


def _verify_scientific_atlas_report(
    directory: Path | str,
    *,
    reverify_source: bool,
) -> ScientificReportArtifact:

    root = Path(directory).expanduser().resolve()
    if not root.is_dir() or root.is_symlink():
        raise ScientificReportError(f"Scientific report directory is missing or symbolic: {root}")
    if any(path.is_symlink() or path.is_dir() for path in root.iterdir()):
        raise ScientificReportError("Scientific report contains a symbolic path or subdirectory")
    manifest_path = root / SCIENTIFIC_REPORT_MANIFEST
    sidecar_path = root / SCIENTIFIC_REPORT_SIDECAR
    try:
        expected = sidecar_path.read_text(encoding="ascii").strip()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ScientificReportError("Scientific report manifest is unreadable") from error
    if expected != sha256_file(manifest_path):
        raise ScientificReportError("Scientific report manifest SHA-256 differs")
    if (
        not isinstance(manifest, dict)
        or manifest.get("artifact_version") not in ("0.1", "0.2", SCIENTIFIC_REPORT_VERSION)
    ):
        raise ScientificReportError("Scientific report manifest version is unsupported")
    source = manifest.get("source")
    if not isinstance(source, Mapping):
        raise ScientificReportError("Scientific report source binding is invalid")
    evidence = source.get("evidence")
    if not isinstance(evidence, list):
        raise ScientificReportError("Scientific report evidence inventory is invalid")
    atlas_evidence = {}
    for record in evidence:
        if not isinstance(record, Mapping):
            raise ScientificReportError("Scientific report evidence record is invalid")
        path = Path(str(record["path"]))
        if path.is_symlink() or not path.is_file() or sha256_file(path) != record["sha256"]:
            raise ScientificReportError(f"Scientific report source evidence changed: {path}")
        if record["role"] in {"workflow_manifest", "analysis_manifest"}:
            if record["role"] in atlas_evidence:
                raise ScientificReportError("Scientific report has duplicate atlas bindings")
            atlas_evidence[record["role"]] = (path, record["sha256"])
    if reverify_source:
        if set(atlas_evidence) != {"workflow_manifest", "analysis_manifest"}:
            raise ScientificReportError("Scientific report source atlas bindings are incomplete")
        analysis_path, _ = atlas_evidence["analysis_manifest"]
        legacy = manifest["artifact_version"] == "0.1"
        definition = source.get("distance_definition")
        review = _review_atlas(
            str(source["run_directory"]),
            bundle_directory=analysis_path.parent,
            legacy_qc=legacy or (
                isinstance(definition, dict) and definition.get("version") == "nearest-vertex-v1"
            ),
            legacy_surface=(
                isinstance(definition, dict)
                and definition.get("version") == "atlas-point-to-surface-v1"
            ),
            distance_only=(
                isinstance(definition, dict)
                and definition.get("version") == "atlas-point-to-surface-v2"
                and "registration_geometry" not in source
            ),
        )
        if source.get("registration_geometry") != review.registration_geometry:
            raise ScientificReportError("Scientific report crossing screen differs")
        if not legacy and definition != metric_definition(review):
            raise ScientificReportError("Scientific report registration metric differs")
        if atlas_evidence != {
            "workflow_manifest": (review.workflow_manifest_path, review.workflow_manifest_sha256),
            "analysis_manifest": (review.bundle_manifest_path, review.bundle_manifest_sha256),
        }:
            raise ScientificReportError("Scientific report source atlas no longer matches")
    records = manifest.get("artifacts")
    if not isinstance(records, list):
        raise ScientificReportError("Scientific report artifact inventory is invalid")
    expected_files = {
        SCIENTIFIC_REPORT_MANIFEST,
        SCIENTIFIC_REPORT_SIDECAR,
        *(str(record["path"]) for record in records if isinstance(record, Mapping)),
    }
    actual_files = {path.name for path in root.iterdir() if path.is_file()}
    if expected_files != actual_files:
        raise ScientificReportError("Scientific report exact file inventory differs")
    for record in records:
        if not isinstance(record, Mapping):
            raise ScientificReportError("Scientific report artifact record is invalid")
        path = root / str(record["path"])
        if (
            not path.is_file()
            or path.stat().st_size != record["bytes"]
            or sha256_file(path) != record["sha256"]
        ):
            raise ScientificReportError(f"Scientific report artifact changed: {path.name}")
    if reverify_source:
        # Reopen the recorded bundle and review, never a later desktop selection.
        rebuilt = _compose_report(
            review,
            validation_study=source.get("validation_study"),
            sensitivity_assessment=source.get("sensitivity_assessment"),
            template_robustness=source.get("template_robustness"),
            holdout_study=source.get("holdout_study"),
            pca_stability=source.get("pca_stability"),
            decision_review=source.get("decision_review"),
            created_at=manifest["created_at"],
            load_current=False,
            historical_claims=manifest["artifact_version"] in ("0.1", "0.2"),
        )
        recomputed = rebuilt.as_manifest()
        if legacy:
            # Compare the recomputed evidence in the recorded v0.1 schema.
            # Keep every original distance, decision and priority in the comparison.
            qc = recomputed["registration_qc"]
            qc["metric"] = (
                "symmetric nearest-vertex residual p95"
                if review.engine_route == "deformetrica_reference"
                else "final manifested subject residual"
            )
            del qc["distance_definition"], qc["review_required_count"]
            for row in qc["subjects"]:
                del row["review_required"]
        stored = json.loads((root / SCIENTIFIC_REPORT_JSON).read_text(encoding="utf-8"))
        if (
            not isinstance(stored, dict)
            or stored.get("report_version") != manifest["artifact_version"]
            or not isinstance(stored.get("claim_matrix"), list)
        ):
            raise ScientificReportError("Scientific report version or claims differ from manifest")
        if manifest["artifact_version"] == SCIENTIFIC_REPORT_VERSION:
            if stored.get("technical_summary") != recomputed["technical_summary"]:
                raise ScientificReportError("Scientific report stop evidence differs from source")
        elif review.optimizer_termination_reason == "line_search_exhausted":
            # v302 and v303 used two labels for the same verified stop. Match
            # only that exact historical wording, preserving every other claim.
            for claim in recomputed["claim_matrix"]:
                if claim["claim_id"] == "optimizer_convergence":
                    previous = dict(claim, evidence=claim["evidence"].replace(
                        "Line search exhausted · morphospace stability unconfirmed at accepted",
                        "Line search exhausted at accepted", 1,
                    ))
                    if previous in stored["claim_matrix"]:
                        claim.update(previous)
        keys = (
            "source_run", "evidence_sources", "registration_qc", "user_decisions",
            "sensitivity", "template_robustness", "fixed_template_holdout", "pca_stability",
            "claim_matrix",
        )
        if evidence != recomputed["evidence_sources"] or any(
            stored.get(key) != recomputed[key] for key in keys
        ):
            raise ScientificReportError("Scientific report claims or evidence differ from sources")
        if review.registration_geometry:
            # A matching file inventory alone cannot establish that the exported
            # subject rows represent the measurements in the bound JSON.
            table = root / SCIENTIFIC_SUBJECTS_CSV
            if not table.is_file() or table.read_bytes() != _subject_csv(rebuilt).encode("utf-8"):
                raise ScientificReportError("Registration QC table differs from source review")
    return ScientificReportArtifact(root, manifest)


def verify_scientific_atlas_report(directory: Path | str) -> ScientificReportArtifact:
    """Reverify source manifests, evidence hashes, and the exact report inventory."""

    return _verify_scientific_atlas_report(directory, reverify_source=True)
