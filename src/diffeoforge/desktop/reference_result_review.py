"""Qt-independent review of verified Deformetrica momenta PCA results."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from diffeoforge.analysis.method_labels import shape_method_label
from diffeoforge.anatomy_retention import atlas_retention_targets
from diffeoforge.atlas_crossings import check_cancelled
from diffeoforge.atlas_surface_qc import LEGACY_VERSION, definition
from diffeoforge.atomic_io import write_text_safely
from diffeoforge.desktop.atlas_qc import (
    SURFACE_LABEL,
    VERTEX_LABEL,
    WORKFLOW,
    metric_definition,
    surface_protocol,
)
from diffeoforge.desktop.atlas_stop_text import (
    RULE_DETAILS,
    change_percent,
    criteria_summary,
    joint_progress,
    reason_label,
    rule_text,
    stability_note,
)
from diffeoforge.desktop.result_review import (
    ModernResultArtifact,
    ModernResultReview,
    ModernResultReviewError,
    RegistrationQCItem,
    ResultArtifactKind,
    ResultReviewItem,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_stop import (
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    OPTIMIZER_CONVERGENCE,
    independent,
)
from diffeoforge.reference_calibration_metrics import (
    AtlasSurfaceMetrics,
    ReferenceCalibrationRunMetrics,
    _collect_reference_calibration_metrics_from_report,
)
from diffeoforge.reference_morphospace_stopping import read_morphospace_stability
from diffeoforge.reference_pca import (
    DEFAULT_REFERENCE_PCA_DIRECTORY,
    REFERENCE_PCA_MANIFEST,
    ReferencePCAError,
    ReferencePCAUnavailableError,
    _reference_optimization_input,
    _verify_reference_pca_bundle,
    _write_reference_pca_bundle_from_inputs,
    load_reference_momenta,
)
from diffeoforge.reference_pca_deformations import (
    DEFAULT_RESULT_DIRECTORY as DEFAULT_PCA_DEFORMATION_RESULT_DIRECTORY,
)
from diffeoforge.reference_pca_deformations import (
    RESULT_NAME as PCA_DEFORMATION_RESULT_NAME,
)
from diffeoforge.reference_pca_deformations import (
    ReferencePCADeformationError,
    verify_reference_pca_deformation_result,
)
from diffeoforge.reference_production import active
from diffeoforge.reference_stopping import SUMMARY, read_stopping_report
from diffeoforge.result_report import RunReport

_PCA_DISPLAY_LIMIT = 10
_ESTIMATED_TEMPLATE_MARKER = "__EstimatedParameters__Template_"
_RECONSTRUCTION_MARKER = "__Reconstruction__"
_REGISTRATION_QC_DRAFT = "registration-qc-draft.json"
_REGISTRATION_QC_FINALIZED = "registration-qc-finalized.json"
_QC_PCA_WORKFLOW = WORKFLOW
_UNKNOWN_HITS = ResultReviewItem(
    "First hits", "Unknown",
    "No independent monitoring history is available. The saved stop evidence applies "
    "to the original run only.",
)


@dataclass(frozen=True)
class RegistrationQCReviewExport:
    """One non-overwriting researcher review record and its digest sidecar."""

    path: Path
    sha256_path: Path
    sha256: str
    binding_path: Path | None = None
    complete: bool = False


@dataclass(frozen=True)
class FinalizedRegistrationQCReview:
    """One verified final review selected for downstream scientific reports."""

    path: Path
    sha256: str
    complete: bool
    decisions: Mapping[str, str]


@dataclass(frozen=True)
class AtlasStopReview:
    reason: str
    iteration: int | None
    interpretation: str
    items: tuple[ResultReviewItem, ...]
    label: str | None = None
    criteria: str | None = None


def _atlas_stop_review(run: Path, report: RunReport) -> AtlasStopReview | None:
    """Present the accepted-state receipt alongside the original objective history."""
    config = report.manifest["effective_config"]
    policy = config["project"].get("atlas_stop")
    if policy is None:
        return None
    register = None
    try:
        evidence = read_morphospace_stability(run, verified_run_report=report)
        if independent(policy):
            register = read_stopping_report(run)
            if not register or not evidence or not register["terminal"] or any(
                register["terminal"][key] != evidence["terminal"][key]
                for key in ("reason", "iteration", "checkpoint_sha256")
            ):
                raise ValueError("The joint stopping records disagree.")
    except (OSError, RuntimeError, TypeError, ValueError, KeyError):
        if independent(policy):
            raise ModernResultReviewError(
                "The saved joint stopping measurements and terminal state could not be verified."
            ) from None
        evidence = None
    terminal = evidence["terminal"] if evidence is not None else None
    if terminal is None:
        detail = "The saved atlas stopping evidence could not be verified."
        return AtlasStopReview(
            "unverified_stop", None, detail,
            (ResultReviewItem("Atlas stop", "Unverified", detail),),
        )

    reason = terminal["reason"]
    iteration = terminal["iteration"]
    label = reason_label(reason, policy["mode"])
    interpretation = f"{label} at accepted joint-atlas iteration {iteration}."
    if policy["mode"] == ITERATION_TARGET:
        target = config["optimization"]["max_iterations"]
        interpretation += f" The requested iteration target was {target}."
    if policy.get("unlimited_iterations"):
        interpretation += " The joint atlas had no iteration limit."
    row = evidence["observations"][-1] if evidence["observations"] else None
    note = ""
    if row is not None and policy["mode"] == MORPHOSPACE_STABILITY:
        note = stability_note(row, historical=evidence["version"] == 1)
        if note:
            interpretation += " " + note
    items = [ResultReviewItem(
        "Verified atlas stop", f"{label} · accepted iteration {iteration}",
        "The retained native record identifies the final accepted atlas checkpoint. "
        + (note + " " if note else "") + "Assess the saved surface fits in Visual QC.",
    )]
    if register is not None:
        mode = policy["mode"]
        items.append(ResultReviewItem(
            "Primary stopping rule", rule_text(policy), RULE_DETAILS[mode],
        ))
        if mode != MORPHOSPACE_STABILITY:
            items.append(ResultReviewItem(
                "Final joint measurement",
                joint_progress(mode, policy.get("tolerance"), report.max_iterations,
                               register["latest"]),
                "Measured at the final accepted state. First hits are listed separately.",
            ))
        interpretation += " Primary rule · " + rule_text(policy) + "."
    else:
        items.append(_UNKNOWN_HITS)
    if policy["mode"] == OPTIMIZER_CONVERGENCE:
        items.append(ResultReviewItem(
            "Optimizer convergence tolerance",
            f"{config['optimization']['convergence_tolerance']:g}",
            ("Scaled gradient tolerance used by the joint atlas optimizer." if active(config)
             else "Relative objective-change tolerance used by the joint atlas optimizer."),
        ))
    if row is not None and policy["mode"] == MORPHOSPACE_STABILITY:
        windows = [(policy["window_iterations"], row)]
        if policy.get("long_window_iterations") is not None:
            windows.append((policy["long_window_iterations"], row["long_window"]))
        for target, window in windows:
            previous = window["previous_iteration"]
            span = window["window_iterations"]
            comparison = (
                f"Accepted iterations {previous} to {iteration} · {span}/{target} iterations."
                if previous is not None else f"0/{target} comparable accepted iterations."
            )
            if window["status"] == "measured":
                cohort = window["cohort_percent"]
                specimen = window["max_subject_percent"]
                highest = ", ".join(window["worst_subjects"])
                value = (f"Cohort {change_percent(cohort, 1)} · "
                         f"highest specimen {change_percent(specimen, 2)}")
                detail = f"{comparison} Highest change in {highest}."
            else:
                value = "Change unavailable"
                detail = comparison
            items.append(ResultReviewItem(f"Morphospace over {target} iterations", value, detail))
    if row is not None:
        items.append(ResultReviewItem(
            "Weighted fit error at the accepted checkpoint",
            f"{row['weighted_fit_error']:.6g}",
            "The native log and its plot retain the recorded fit-error history.",
        ))
    summary = criteria_summary(register, completed=True) if register is not None else None
    return AtlasStopReview(reason, iteration, interpretation, tuple(items), label, summary)


def registration_qc_directory(review: ModernResultReview) -> Path:
    """Keep Modern's exact-inventory workflow tree immutable as well."""
    if review.engine_route == "modern":
        return review.run_directory.with_name(review.run_directory.name + "-reviews")
    return review.run_directory / "reviews"


def _validated_registration_qc_decisions(
    review: ModernResultReview,
    decisions: Mapping[str, str],
) -> dict[str, str]:
    if not review.registration_qc:
        raise ModernResultReviewError("A full-cohort registration-QC ranking is required")
    allowed_subjects = {item.subject_name for item in review.registration_qc}
    normalized = dict(decisions)
    unexpected = set(normalized) - allowed_subjects
    if unexpected:
        raise ModernResultReviewError(
            "Registration-QC decisions contain unknown subjects: " + ", ".join(sorted(unexpected))
        )
    allowed_decisions = {"pass", "uncertain", "fail"}
    if any(decision not in allowed_decisions for decision in normalized.values()):
        raise ModernResultReviewError("Registration-QC decisions must be pass, uncertain, or fail")
    return normalized


def _qc_metadata(review: ModernResultReview) -> dict:
    """Keep the original review method even if an old window is still open."""
    metric = metric_definition(review)
    if metric is None:
        return {}
    version = metric["version"] if review.registration_qc_definition is not None else None
    if surface_protocol(
        review.run_directory, default=version, new_screen=review.registration_geometry is not None
    ) != (version, review.registration_geometry):
        raise ModernResultReviewError("Atlas QC method changed. Reopen the verified result.")
    return {"distance_definition": metric}


def _check_qc_metadata(review, payload):
    if review.registration_qc_definition is None and "distance_definition" not in payload:
        return
    if payload.get("distance_definition") != metric_definition(review):
        raise ModernResultReviewError("The saved registration-QC distance definition changed.")


def _surface_screening(review):
    if review.registration_qc_definition is None:
        return {}
    from diffeoforge.desktop.registration_release import registration_inspection_plan

    return {"screening": registration_inspection_plan(review)}


def save_registration_qc_draft(
    review: ModernResultReview,
    decisions: Mapping[str, str],
    *,
    visual_inspections: Mapping[str, Mapping[str, str]] | None = None,
) -> Path:
    """Atomically persist the current QC session outside immutable run evidence."""

    normalized = _validated_registration_qc_decisions(review, decisions)
    payload = {
        **_qc_metadata(review),
        **_surface_screening(review),
        "schema_version": "0.1",
        "updated_at": datetime.now(UTC).isoformat(),
        "source": review.registration_source,
        "decisions": dict(sorted(normalized.items())),
        "visual_inspections": dict(visual_inspections or {}),
    }
    path = registration_qc_directory(review) / _REGISTRATION_QC_DRAFT
    write_text_safely(
        path,
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        overwrite=True,
    )
    return path


def load_registration_qc_draft(review: ModernResultReview) -> dict[str, str]:
    """Load a source-bound autosave draft, returning an empty mapping when absent."""

    path = registration_qc_directory(review) / _REGISTRATION_QC_DRAFT
    if not path.exists():
        return {}
    if not path.is_file() or path.is_symlink():
        raise ModernResultReviewError("Registration-QC draft is not a regular file")
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="strict"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ModernResultReviewError(f"Registration-QC draft is unreadable: {error}") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise ModernResultReviewError("Registration-QC draft has an unsupported schema")
    source = payload.get("source")
    if source != review.registration_source:
        raise ModernResultReviewError(
            "Registration-QC draft belongs to different verified run evidence"
        )
    _check_qc_metadata(review, payload)
    if any(payload.get(k) != v for k, v in _surface_screening(review).items()):
        raise ModernResultReviewError("Registration-QC draft measurements changed.")
    decisions = payload.get("decisions")
    if not isinstance(decisions, dict) or not all(
        isinstance(subject, str) and isinstance(decision, str)
        for subject, decision in decisions.items()
    ):
        raise ModernResultReviewError("Registration-QC draft decisions are invalid")
    return _validated_registration_qc_decisions(review, decisions)


def _reconstruction_subject_name(value: str) -> str:
    name = PurePosixPath(value).name
    marker = "__subject_"
    if marker not in name:
        raise ModernResultReviewError(
            f"Could not identify the subject in reconstruction output: {name}"
        )
    subject = name.split(marker, 1)[1]
    if not subject.casefold().endswith(".vtk"):
        raise ModernResultReviewError(f"Unexpected reconstruction filename: {name}")
    return subject[:-4]


def _format_bytes(value: int) -> str:
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    amount = float(value)
    unit = units[0]
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            break
        amount /= 1024
    return f"{amount:.3g} {unit}"


def _format_duration(value: float) -> str:
    minutes, seconds = divmod(float(value), 60.0)
    hours, minutes = divmod(int(minutes), 60)
    if hours:
        return f"{hours} h {minutes} min {seconds:.1f} s"
    if minutes:
        return f"{minutes} min {seconds:.1f} s"
    return f"{seconds:.1f} s"


def export_registration_qc_review(
    review: ModernResultReview,
    decisions: Mapping[str, str],
) -> RegistrationQCReviewExport:
    """Export explicit full-cohort QC decisions without mutating run evidence."""

    decisions = _validated_registration_qc_decisions(review, decisions)
    created_at = datetime.now(UTC)
    payload = {
        **_qc_metadata(review),
        **_surface_screening(review),
        "schema_version": "0.1",
        "created_at": created_at.isoformat(),
        "scientific_boundary": (
            "Residual rank prioritizes inspection and is not an automatic biological "
            "exclusion rule. Decisions are researcher-recorded plausibility evidence."
        ),
        "source": {
            "run_directory": str(review.run_directory),
            **review.registration_source,
        },
        "summary": {
            "subject_count": len(review.registration_qc),
            "reviewed_count": len(decisions),
            "unreviewed_count": len(review.registration_qc) - len(decisions),
        },
        "subjects": [
            {
                "rank": item.rank,
                "subject_name": item.subject_name,
                "residual_p95": item.residual_p95,
                **({"surface_qc": item.surface_qc} if item.surface_qc is not None else {}),
                "decision": decisions.get(item.subject_name, "unreviewed"),
            }
            for item in review.registration_qc
        ],
    }
    directory = registration_qc_directory(review)
    directory.mkdir(parents=True, exist_ok=True)
    stem = (
        "registration-qc-review-"
        + created_at.strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    path = directory / f"{stem}.json"
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True, ensure_ascii=False)
        handle.write("\n")
    digest = sha256_file(path)
    sidecar = directory / f"{stem}.sha256"
    with sidecar.open("x", encoding="ascii", newline="\n") as handle:
        handle.write(f"{digest}  {path.name}\n")
    return RegistrationQCReviewExport(path, sidecar, digest)


def _registration_qc_counts(
    review: ModernResultReview,
    decisions: Mapping[str, str],
) -> dict[str, int]:
    counts = {"pass": 0, "uncertain": 0, "fail": 0, "unreviewed": 0}
    for item in review.registration_qc:
        counts[decisions.get(item.subject_name, "unreviewed")] += 1
    return counts


def finalize_registration_qc_review(
    review: ModernResultReview,
    decisions: Mapping[str, str],
    *,
    allow_incomplete: bool = False,
    visual_review_scope: Mapping[str, Any] | None = None,
) -> RegistrationQCReviewExport:
    """Finalize one explicit QC review and atomically bind downstream reports to it.

    The immutable review is never overwritten.  A small source-bound pointer records
    which finalized review scientific reports should use by default.  Incomplete
    finalization requires an explicit caller declaration.
    """

    normalized = _validated_registration_qc_decisions(review, decisions)
    counts = _registration_qc_counts(review, normalized)
    complete = counts["unreviewed"] == 0
    if not complete and not allow_incomplete:
        raise ModernResultReviewError(
            "Registration QC is incomplete: "
            f"{counts['unreviewed']} of {len(review.registration_qc)} subjects remain "
            "unreviewed. Review every subject or explicitly finalize an incomplete review."
        )

    created_at = datetime.now(UTC)
    metadata = _qc_metadata(review)
    payload = {
        **metadata,
        "schema_version": "0.2",
        "review_status": "finalized",
        "visual_review_scope": (
            dict(visual_review_scope) if visual_review_scope is not None else None
        ),
        "created_at": created_at.isoformat(),
        "scientific_boundary": (
            "Residual rank prioritizes inspection and is not an automatic biological "
            "exclusion rule. Finalized decisions are researcher-recorded plausibility "
            "evidence and do not mutate the atlas or PCA."
        ),
        "source": {
            "run_directory": str(review.run_directory),
            **review.registration_source,
        },
        "summary": {
            "subject_count": len(review.registration_qc),
            "reviewed_count": len(normalized),
            "unreviewed_count": counts["unreviewed"],
            "decision_counts": counts,
            "complete": complete,
            "incomplete_finalization_explicitly_confirmed": bool(not complete and allow_incomplete),
        },
        "subjects": [
            {
                "rank": item.rank,
                "subject_name": item.subject_name,
                "residual_p95": item.residual_p95,
                **({"surface_qc": item.surface_qc} if item.surface_qc is not None else {}),
                "decision": normalized.get(item.subject_name, "unreviewed"),
            }
            for item in review.registration_qc
        ],
    }
    directory = registration_qc_directory(review)
    directory.mkdir(parents=True, exist_ok=True)
    stem = (
        "registration-qc-review-"
        + created_at.strftime("%Y%m%dT%H%M%SZ")
        + "-finalized-"
        + uuid.uuid4().hex[:8]
    )
    path = directory / f"{stem}.json"
    write_text_safely(
        path,
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        overwrite=False,
    )
    digest = sha256_file(path)
    sidecar = directory / f"{stem}.sha256"
    write_text_safely(
        sidecar,
        f"{digest}  {path.name}\n",
        overwrite=False,
        encoding="ascii",
    )
    binding_path = directory / _REGISTRATION_QC_FINALIZED
    binding = {
        **metadata,
        "schema_version": "0.1",
        "updated_at": created_at.isoformat(),
        "source": review.registration_source,
        "review": {
            "filename": path.name,
            "sha256": digest,
            "complete": complete,
            "reviewed_count": len(normalized),
            "unreviewed_count": counts["unreviewed"],
        },
    }
    write_text_safely(
        binding_path,
        json.dumps(binding, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        overwrite=True,
    )
    return RegistrationQCReviewExport(
        path,
        sidecar,
        digest,
        binding_path=binding_path,
        complete=complete,
    )


def load_finalized_registration_qc_review(
    review: ModernResultReview,
) -> FinalizedRegistrationQCReview | None:
    """Verify and load the review explicitly bound for downstream reporting."""

    directory = registration_qc_directory(review)
    binding_path = directory / _REGISTRATION_QC_FINALIZED
    if not binding_path.exists():
        return None
    if not binding_path.is_file() or binding_path.is_symlink():
        raise ModernResultReviewError("Finalized registration-QC binding is not a regular file")
    try:
        binding = json.loads(binding_path.read_text(encoding="utf-8", errors="strict"))
        source = binding["source"]
        record = binding["review"]
    except (KeyError, OSError, UnicodeError, TypeError, json.JSONDecodeError) as error:
        raise ModernResultReviewError(
            "Finalized registration-QC binding is unreadable or incomplete"
        ) from error
    if binding.get("schema_version") != "0.1" or source != review.registration_source:
        raise ModernResultReviewError(
            "Finalized registration-QC binding belongs to different verified run evidence"
        )
    _check_qc_metadata(review, binding)
    filename = record.get("filename") if isinstance(record, dict) else None
    expected_hash = record.get("sha256") if isinstance(record, dict) else None
    if (
        not isinstance(filename, str)
        or Path(filename).name != filename
        or not filename.startswith("registration-qc-review-")
        or not filename.endswith(".json")
        or not isinstance(expected_hash, str)
        or len(expected_hash) != 64
    ):
        raise ModernResultReviewError("Finalized registration-QC review identity is invalid")
    path = directory / filename
    if not path.is_file() or path.is_symlink() or sha256_file(path) != expected_hash:
        raise ModernResultReviewError(
            "Finalized registration-QC review is missing, symbolic, or changed"
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="strict"))
        payload_source = payload["source"]
        subjects = payload["subjects"]
        summary = payload["summary"]
    except (KeyError, OSError, UnicodeError, TypeError, json.JSONDecodeError) as error:
        raise ModernResultReviewError(
            "Finalized registration-QC review is unreadable or incomplete"
        ) from error
    if payload.get("schema_version") != "0.2" or payload.get("review_status") != "finalized":
        raise ModernResultReviewError("Bound registration-QC review is not finalized")
    if not isinstance(payload_source, dict) or (
        any(payload_source.get(key) != value for key, value in review.registration_source.items())
        or payload_source.get("registration_metric")
        != review.registration_source.get("registration_metric")
        or payload_source.get("registration_geometry") != review.registration_geometry
    ):
        raise ModernResultReviewError(
            "Finalized registration-QC review belongs to different atlas evidence"
        )
    if not isinstance(subjects, list) or not isinstance(summary, dict):
        raise ModernResultReviewError("Finalized registration-QC subject records are invalid")
    _check_qc_metadata(review, payload)
    expected = {row.subject_name: row for row in review.registration_qc}
    decisions: dict[str, str] = {}
    for item in subjects:
        if not isinstance(item, dict):
            raise ModernResultReviewError("Finalized registration-QC subject record is invalid")
        name = item.get("subject_name")
        decision = item.get("decision")
        if not isinstance(name, str) or decision not in {
            "pass",
            "uncertain",
            "fail",
            "unreviewed",
        }:
            raise ModernResultReviewError(
                "Finalized registration-QC review contains an invalid decision"
            )
        if review.registration_qc_definition is not None:
            row = expected.get(name)
            if (row is None or item.get("surface_qc") != row.surface_qc
                    or item.get("residual_p95") != row.residual_p95
                    or item.get("rank") != row.rank):
                raise ModernResultReviewError("Finalized registration-QC measurements changed.")
        if name in decisions:
            raise ModernResultReviewError(
                "Finalized registration-QC review contains a duplicate subject"
            )
        decisions[name] = decision
    if set(decisions) != set(expected):
        raise ModernResultReviewError(
            "Finalized registration-QC review does not cover the verified cohort"
        )
    complete = all(value != "unreviewed" for value in decisions.values())
    if summary.get("complete") is not complete or record.get("complete") is not complete:
        raise ModernResultReviewError(
            "Finalized registration-QC completeness metadata differs from decisions"
        )
    return FinalizedRegistrationQCReview(
        path=path,
        sha256=expected_hash,
        complete=complete,
        decisions=dict(sorted(decisions.items())),
    )


def _pca_items(bundle_manifest: dict, ratios: tuple[float, ...]) -> tuple[ResultReviewItem, ...]:
    pca = bundle_manifest["pca"]
    method_label = shape_method_label(str(pca["method_id"]), str(pca["method"]))
    if str(pca["method_id"]) == "lddmm_deformation_kernel_pca":
        method_label += " — default"
    items = [
        ResultReviewItem(
            method_label,
            f"{pca['components']} components · rank {pca['numerical_rank']}",
            f"{pca['method']} of Deformetrica subject initial momenta.",
        ),
        ResultReviewItem(
            "Total variance",
            f"{float(pca['total_variance']):.6g}",
            (
                "Variance measured with the fitted deformation-kernel tangent metric."
                if str(pca["method_id"]) == "lddmm_deformation_kernel_pca"
                else "Variance in the documented Cartesian momenta feature space."
            ),
        ),
    ]
    cohort = bundle_manifest.get("qc_cohort")
    if cohort is not None:
        included = cohort["included_subjects"]
        excluded = cohort["excluded_subjects"]
        items.insert(0, ResultReviewItem(
            "PCA cohort",
            f"{len(included)} / {len(included) + len(excluded)} atlas specimens included",
            ("Implausible and excluded from PCA: " + ", ".join(excluded)
             if excluded else "No specimens were rated Implausible."),
        ))
    cumulative = 0.0
    for index, ratio in enumerate(ratios[:_PCA_DISPLAY_LIMIT], start=1):
        cumulative += ratio
        items.append(
            ResultReviewItem(
                f"PC{index}",
                f"{ratio * 100:.3f}% · cumulative {cumulative * 100:.3f}%",
                "Explained-variance ratio; the component sign is conventional.",
            )
        )
    if len(ratios) > _PCA_DISPLAY_LIMIT:
        items.append(
            ResultReviewItem(
                "Additional components",
                str(len(ratios) - _PCA_DISPLAY_LIMIT),
                "Complete values remain available in the verified JSON and CSV files.",
            )
        )
    plots = pca["plots"]
    if plots["scores_pc2_pc3_path"] is None:
        items.append(
            ResultReviewItem(
                "PC2 vs PC3 plot",
                "unavailable",
                str(plots["scores_pc2_pc3_unavailable_reason"]),
            )
        )
    else:
        items.append(
            ResultReviewItem(
                "Standard score plots",
                "PC1 vs PC2 and PC2 vs PC3",
                "Both plots use the same verified score matrix and subject ordering.",
            )
        )
    return tuple(items)


def review_reference_result(
    run_directory: Path | str,
    *,
    create_pca_if_missing: bool = True,
    progress_callback: Callable[[int, int, str], None] | None = None,
    bundle_directory: Path | str | None = None,
    qc_only: bool = False,
    legacy_qc: bool = False,
    legacy_surface: bool = False,
    _distance_only: bool = False,
    _qc_cache: dict | None = None,
) -> ModernResultReview:
    """Verify one Deformetrica run and its deterministic, source-bound PCA snapshot."""

    run = Path(run_directory).expanduser().resolve()
    check_cancelled()
    if _distance_only:
        # Replay an existing v2 report without adding a review it never received.
        from diffeoforge.atlas_surface_qc import VERSION

        version, geometry = VERSION, None
    elif legacy_qc or legacy_surface:
        version, geometry = (None if legacy_qc else LEGACY_VERSION), None
    else:
        version, geometry = surface_protocol(run)
    surface = version is not None
    if legacy_qc or legacy_surface or _distance_only:
        # Reproduce historical comparison bundles without writing a PCA.
        create_pca_if_missing = False
    bundle_directory = (
        run / DEFAULT_REFERENCE_PCA_DIRECTORY if bundle_directory is None
        else Path(bundle_directory).expanduser().resolve()
    )
    if progress_callback is not None:
        progress_callback(0, 0, "Verifying run files" if qc_only else
                          "Verifying run files and PCA provenance")
    try:
        source_inputs = load_reference_momenta(run)
        if not qc_only and create_pca_if_missing and not bundle_directory.exists():
            _write_reference_pca_bundle_from_inputs(source_inputs, bundle_directory)
        verified = None if qc_only else _verify_reference_pca_bundle(
            bundle_directory, source_inputs=source_inputs
        )
        report = source_inputs.run_report
    except (OSError, RuntimeError, TypeError, ValueError, ReferencePCAError) as error:
        raise ModernResultReviewError(
            f"Deformetrica result and momenta PCA did not verify: {error}"
        ) from error

    atlas_stop = _atlas_stop_review(run, report)
    stop_mode = (
        report.manifest["effective_config"]["project"]["atlas_stop"]["mode"]
        if atlas_stop is not None else None
    )
    accepted_iteration = atlas_stop.iteration if atlas_stop is not None else None
    manifest = {} if verified is None else dict(verified.manifest)
    cohort = manifest.get("qc_cohort")
    deformation_result_directory = (
        bundle_directory.with_name(bundle_directory.name + "-deformations-result")
        if cohort is not None else run / DEFAULT_PCA_DEFORMATION_RESULT_DIRECTORY
    )
    legacy_deformations = run / "analysis/reference-pca-deformations-v0.1-result"
    if (cohort is None and not deformation_result_directory.exists()
            and legacy_deformations.exists()):
        deformation_result_directory = legacy_deformations
    deformation_result: Mapping[str, object] | None = None
    if verified is not None and deformation_result_directory.exists():
        if progress_callback is not None:
            progress_callback(0, 0, "Verifying PC deformation files")
        try:
            deformation_result = verify_reference_pca_deformation_result(
                deformation_result_directory,
                source_run=run,
                # The shared non-QC destination can also hold another PCA method's endpoints.
                source_pca_bundle=bundle_directory,
            )
        except (
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
            ReferencePCADeformationError,
        ) as error:
            raise ModernResultReviewError(
                f"Reference PCA deformation result did not verify: {error}"
            ) from error

    qc_metrics: ReferenceCalibrationRunMetrics | AtlasSurfaceMetrics | None = None
    qc_unavailable_reason: str | None = None
    try:
        # The pre- and post-PCA views in a single open share only identical,
        # freshly verified atlas evidence. Never cache across open operations.
        if (_qc_cache and _qc_cache["report"] == report
                and _qc_cache["surface"] == (version, geometry)):
            qc_metrics = _qc_cache["metrics"]
        else:
            qc_metrics = _collect_reference_calibration_metrics_from_report(
                report, progress_callback=progress_callback, atlas_surface=surface,
                legacy_surface=version == LEGACY_VERSION,
                screen_crossings=geometry is not None,
            )
            if _qc_cache is not None:
                _qc_cache.update(report=report, metrics=qc_metrics, surface=(version, geometry))
    except InterruptedError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        qc_unavailable_reason = str(error)

    check_cancelled()
    if progress_callback is not None:
        progress_callback(0, 0, "Assembling verified result review")
    inventory = manifest.get("artifacts", ())
    records = {str(record["path"]): record for record in inventory}
    if len(records) != len(inventory):
        raise ModernResultReviewError("Reference PCA contains duplicate artifact records")
    artifacts: list[ModernResultArtifact] = []

    def add_artifact(
        key: str,
        label: str,
        relative: object,
        kind: ResultArtifactKind,
        description: str,
    ) -> None:
        value = str(relative)
        record = records.get(value)
        if record is None:
            raise ModernResultReviewError(f"Displayed artifact is not inventoried: {value}")
        path = bundle_directory.joinpath(*Path(value).parts).resolve()
        try:
            path.relative_to(bundle_directory.resolve())
        except ValueError as error:
            raise ModernResultReviewError(
                f"Displayed artifact escapes the bundle: {value}"
            ) from error
        if path.is_symlink() or not path.is_file():
            raise ModernResultReviewError(f"Displayed artifact is missing or symbolic: {value}")
        size = int(record["bytes"])
        digest = str(record["sha256"])
        if path.stat().st_size != size or sha256_file(path) != digest:
            raise ModernResultReviewError(f"Displayed artifact changed: {value}")
        artifacts.append(ModernResultArtifact(key, label, path, kind, size, digest, description))

    output_directory = run / "output"
    staged_input_directory = run / "input"

    def add_output_artifact(
        key: str,
        label: str,
        record: Mapping[str, Any],
        description: str,
        kind: ResultArtifactKind = "vtk",
    ) -> None:
        value = str(record["path"])
        relative = PurePosixPath(value)
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or "." in relative.parts
            or not relative.parts
        ):
            raise ModernResultReviewError(
                f"Displayed Deformetrica output has an unsafe inventory path: {value!r}"
            )
        path = output_directory.joinpath(*relative.parts)
        cursor = output_directory
        symbolic = cursor.is_symlink()
        for part in relative.parts:
            cursor = cursor / part
            symbolic = symbolic or cursor.is_symlink()
        if symbolic or not path.is_file():
            raise ModernResultReviewError(
                f"Displayed Deformetrica output is missing or symbolic: {value}"
            )
        size = int(record["bytes"])
        digest = str(record["sha256"])
        if path.stat().st_size != size or sha256_file(path) != digest:
            raise ModernResultReviewError(f"Displayed Deformetrica output changed: {value}")
        artifacts.append(
            ModernResultArtifact(key, label, path.resolve(), kind, size, digest, description)
        )

    def add_staged_input_artifact(
        key: str,
        label: str,
        record: Mapping[str, Any],
    ) -> None:
        relative = PurePosixPath(str(record.get("staged_path", "")))
        if (
            relative.is_absolute()
            or not relative.parts
            or "." in relative.parts
            or ".." in relative.parts
        ):
            raise ModernResultReviewError(f"Displayed staged input has an unsafe path: {relative}")
        path = run.joinpath(*relative.parts).resolve()
        geometry = record.get("geometry")
        if not isinstance(geometry, Mapping):
            raise ModernResultReviewError(
                f"Displayed staged input lacks geometry evidence: {relative}"
            )
        size = int(geometry["bytes"])
        digest = str(geometry["sha256"])
        if (
            not path.is_relative_to(staged_input_directory.resolve())
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_size != size
            or sha256_file(path) != digest
        ):
            raise ModernResultReviewError(
                f"Displayed staged input changed or is unavailable: {relative}"
            )
        artifacts.append(
            ModernResultArtifact(
                key,
                label,
                path,
                "vtk",
                size,
                digest,
                "Immutable staged original used for original/reconstruction overlay QC.",
            )
        )

    def readable_output_name(value: str, marker: str) -> str:
        name = PurePosixPath(value).name.split(marker, 1)[-1]
        while name.lower().endswith(".vtk"):
            name = name[:-4]
        return name.replace("_", " ")

    if atlas_stop is not None and atlas_stop.criteria is not None:
        summary = [item for item in report.inventory if item["path"] == SUMMARY]
        if len(summary) != 1:
            raise ModernResultReviewError("Missing or repeated joint stopping summary.")
        add_output_artifact(
            "stopping-criteria-summary", "Stopping criteria summary (CSV)", summary[0],
            "First hits and saved states for this run. Snapshot paths refer to the original "
            "run output. Each snapshot requires its own anatomical review.", "csv",
        )

    estimated_templates = sorted(
        (
            record
            for record in report.inventory
            if str(record["path"]).lower().endswith(".vtk")
            and _ESTIMATED_TEMPLATE_MARKER in PurePosixPath(str(record["path"])).name
        ),
        key=lambda record: str(record["path"]),
    )
    for index, record in enumerate(estimated_templates):
        object_name = readable_output_name(
            str(record["path"]),
            _ESTIMATED_TEMPLATE_MARKER,
        )
        add_output_artifact(
            "estimated-template" if index == 0 else f"estimated-template-{index + 1}",
            f"Estimated atlas template: {object_name}",
            record,
            "Final Deformetrica atlas template from the immutable output inventory.",
        )

    reconstructions = sorted(
        (
            record
            for record in report.inventory
            if str(record["path"]).lower().endswith(".vtk")
            and _RECONSTRUCTION_MARKER in PurePosixPath(str(record["path"])).name
        ),
        key=lambda record: str(record["path"]),
    )
    reconstruction_keys: dict[str, str] = {}
    for index, record in enumerate(reconstructions, start=1):
        subject_filename = _reconstruction_subject_name(str(record["path"]))
        subject_name = subject_filename.removesuffix(".vtk").replace("_", " ")
        key = f"subject-reconstruction-{index}"
        add_output_artifact(
            key,
            f"Subject reconstruction: {subject_name}",
            record,
            "Final subject-specific reconstruction for visual registration quality control.",
        )
        reconstruction_keys[subject_filename] = key

    original_keys: dict[str, str] = {}
    subject_input_records = sorted(
        (
            record
            for record in report.manifest.get("inputs", [])
            if isinstance(record, Mapping) and record.get("role") == "subject"
        ),
        key=lambda record: str(record.get("staged_path", "")).casefold(),
    )
    for index, record in enumerate(subject_input_records, start=1):
        subject_filename = PurePosixPath(str(record["staged_path"])).name
        key = f"subject-original-{index}"
        add_staged_input_artifact(
            key,
            ("Subject original: " + subject_filename.removesuffix(".vtk").replace("_", " ")),
            record,
        )
        original_keys[subject_filename] = key

    registration_qc: tuple[RegistrationQCItem, ...] = ()
    if qc_metrics is not None:
        ranked = sorted(
            qc_metrics.subject_residual_p95,
            key=lambda item: (-item[1], item[0].casefold()),
        )
        missing = [
            subject
            for subject, _residual in ranked
            if subject not in original_keys or subject not in reconstruction_keys
        ]
        if missing:
            raise ModernResultReviewError(
                "Registration QC could not bind originals and reconstructions for: "
                + ", ".join(missing)
            )
        measurements = qc_metrics.surface_by_subject if surface else {}
        if surface and (
            set(measurements) != set(source_inputs.subject_labels)
            or any(measurements.get(name, {}).get("p95") != value for name, value in ranked)
        ):
            raise ModernResultReviewError("Incomplete or inconsistent atlas surface distances.")
        if geometry is not None:
            crossings = qc_metrics.crossings_by_subject
            if not isinstance(crossings, dict) or set(crossings) != set(measurements):
                raise ModernResultReviewError("Incomplete atlas crossing evidence.")
            measurements = {
                name: dict(row, crossings=crossings[name]) for name, row in measurements.items()
            }
        registration_qc = tuple(
            RegistrationQCItem(
                rank=index,
                subject_name=subject,
                residual_p95=float(residual),
                original_artifact_key=original_keys[subject],
                reconstruction_artifact_key=reconstruction_keys[subject],
                surface_qc=measurements.get(subject),
            )
            for index, (subject, residual) in enumerate(ranked, start=1)
        )

    if verified is None:
        if {item.subject_name for item in registration_qc} != set(source_inputs.subject_labels):
            qc_unavailable_reason = qc_unavailable_reason or (
                "Visual review does not cover the exact atlas cohort."
            )
            registration_qc = ()
        optimization = _reference_optimization_input(source_inputs)
        final_iteration = optimization.convergence[-1].iteration
        workflow_manifest = run / "manifest.json"
        run_hash = sha256_file(workflow_manifest)
        return ModernResultReview(
            run_directory=run,
            bundle_directory=run,
            project_name=str(report.manifest["project"]["name"]),
            created_at=str(report.manifest["created_at"]),
            workflow_manifest_path=workflow_manifest,
            workflow_manifest_sha256=run_hash,
            bundle_manifest_path=workflow_manifest,
            bundle_manifest_sha256=run_hash,
            optimizer_converged=None,
            optimizer_termination_reason=(
                atlas_stop.reason if atlas_stop is not None else optimization.stop_evidence.signal
            ),
            optimizer_cycles_completed=(
                accepted_iteration if accepted_iteration is not None else final_iteration
            ),
            optimizer_max_cycles=optimization.maximum_iterations,
            overview=(
                ResultReviewItem(
                    "Atlas cohort", str(source_inputs.subject_count), "All registered specimens."
                ),
            ),
            optimization=atlas_stop.items if atlas_stop is not None else (_UNKNOWN_HITS,),
            atlas_stop_label=atlas_stop.label if atlas_stop else None,
            atlas_stop_mode=stop_mode,
            stopping_criteria=atlas_stop.criteria if atlas_stop else None,
            pca=(),
            quality=(),
            artifacts=tuple(artifacts),
            scientific_boundaries=(
                *report.convergence_limitations,
                "Complete the required visual reviews before computing the morphospace.",
            ),
            engine_route="deformetrica_reference",
            anatomy_retention_targets=atlas_retention_targets(
                report.manifest.get("effective_config", {})
            ),
            pca_method_id="lddmm_deformation_kernel_pca",
            pca_method_label="LDDMM deformation-kernel PCA",
            execution_duration_seconds=optimization.duration_seconds,
            optimizer_stop_interpretation=(
                atlas_stop.interpretation if atlas_stop is not None
                else optimization.stop_evidence.summary
            ),
            optimizer_last_logged_iteration=(
                final_iteration if accepted_iteration is not None else None
            ),
            additional_artifact_roots=(
                output_directory.resolve(), staged_input_directory.resolve(),
            ),
            registration_qc=registration_qc,
            registration_qc_metric_label=SURFACE_LABEL if surface else VERTEX_LABEL,
            registration_qc_definition=definition(version) if surface else None,
            registration_geometry=geometry,
            pca_pending=True,
            pca_blocked_reason=qc_unavailable_reason,
        )

    inputs = manifest["inputs"]
    pca = manifest["pca"]
    optimization_evidence = manifest["optimization"]
    add_artifact(
        "reference-momenta",
        "Deformetrica momenta (raw TXT)",
        inputs["momenta"]["copied_path"],
        "txt",
        "Exact source parameter file, preserved byte-for-byte.",
    )
    add_artifact(
        "reference-control-points",
        "Deformetrica control points (raw TXT)",
        inputs["control_points"]["copied_path"],
        "txt",
        "Exact source control-point file, preserved byte-for-byte.",
    )
    for key, label, path, kind, description in (
        (
            "reference-momenta-table",
            "Momenta with subject identity (CSV)",
            "parameters/momenta.csv",
            "csv",
            "Open table preserving subject, control-point, and XYZ order.",
        ),
        (
            "reference-control-points-table",
            "Control points (CSV)",
            "parameters/control-points.csv",
            "csv",
            "Open indexed Cartesian control-point table.",
        ),
        (
            "reference-convergence",
            "Deformetrica objective history (CSV)",
            optimization_evidence["convergence"]["copied_path"],
            "csv",
            "Exact captured iteration, log-likelihood, attachment, and regularity table.",
        ),
        (
            "reference-terminal-log",
            "Deformetrica terminal log (TXT)",
            optimization_evidence["terminal_log"]["copied_path"],
            "txt",
            "Captured terminal log used to classify the reported optimizer stop signal.",
        ),
        (
            "optimizer-convergence-plot",
            "Deformetrica objective history (SVG)",
            optimization_evidence["plot_path"],
            "svg",
            "Deterministically regenerated view of the captured objective history.",
        ),
        (
            "pca-summary",
            f"{pca['method']} summary (JSON)",
            pca["summary_path"],
            "json",
            "Method, feature order, rank, variance, and sign convention.",
        ),
        (
            "pca-scores",
            f"{pca['method']} scores (CSV)",
            pca["scores_path"],
            "csv",
            "Scores of the included specimens in immutable atlas order.",
        ),
        (
            "pca-loadings",
            f"{pca['method']} loadings (CSV)",
            pca["loadings_path"],
            "csv",
            "Component loadings for every control-point/Cartesian feature.",
        ),
        (
            "pca-scree",
            f"{pca['method']} scree plot (SVG)",
            pca["plots"]["scree_path"],
            "svg",
            "Static explained-variance plot from the recomputed PCA.",
        ),
        (
            "pca-score-plot",
            f"{pca['method']}: PC1 vs PC2 (SVG)",
            pca["plots"]["scores_path"],
            "svg",
            "Static subject score plot with explained variance on both axes.",
        ),
    ):
        add_artifact(key, label, path, kind, description)
    secondary = pca["plots"]["scores_pc2_pc3_path"]
    if secondary is not None:
        add_artifact(
            "pca-score-plot-pc2-pc3",
            f"{pca['method']}: PC2 vs PC3 (SVG)",
            secondary,
            "svg",
            "Static secondary score plot from the same verified PCA matrix.",
        )
    if deformation_result is not None:
        deformation_inventory = {
            str(record["path"]): record
            for record in deformation_result["artifacts"]
            if isinstance(record, Mapping)
        }
        result_manifest_record = deformation_inventory.get(PCA_DEFORMATION_RESULT_NAME)
        if result_manifest_record is not None:
            raise ModernResultReviewError(
                "Reference PCA deformation result inventories its own manifest"
            )
        for endpoint in deformation_result["endpoints"]:
            if not isinstance(endpoint, Mapping):
                raise ModernResultReviewError(
                    "Reference PCA deformation endpoint record is invalid"
                )
            relative = str(endpoint["path"])
            record = deformation_inventory.get(relative)
            if record is None:
                raise ModernResultReviewError(
                    f"Reference PCA deformation endpoint is not inventoried: {relative}"
                )
            path = deformation_result_directory.joinpath(*PurePosixPath(relative).parts)
            if (
                path.is_symlink()
                or not path.is_file()
                or path.stat().st_size != int(endpoint["bytes"])
                or sha256_file(path) != str(endpoint["sha256"])
            ):
                raise ModernResultReviewError(
                    f"Reference PCA deformation endpoint changed: {relative}"
                )
            role = str(endpoint["role"])
            if role == "mean":
                key = "pca-mean-shape"
                label = "PCA mean-momenta shape (Deformetrica VTK)"
            else:
                component = int(endpoint["component"])
                direction = str(endpoint["direction"])
                key = f"pc{component}-{direction}"
                sign = "−" if direction == "minus" else "+"
                result_shooting = deformation_result["shooting"]
                if not isinstance(result_shooting, Mapping):
                    raise ModernResultReviewError(
                        "Reference PCA deformation Shooting summary is invalid"
                    )
                rendered_distance = f"{float(result_shooting['standard_deviations']):g}"
                label = f"PC{component} {sign}{rendered_distance} SD (Deformetrica VTK)"
            legacy_grid = deformation_result["result_version"] == "0.1"
            if legacy_grid:
                label += " · legacy, endpoint time unverified"
            artifacts.append(
                ModernResultArtifact(
                    key,
                    label,
                    path.resolve(),
                    "vtk",
                    int(endpoint["bytes"]),
                    str(endpoint["sha256"]),
                    ("Saved legacy surface; physical endpoint time is unverified. "
                     "Visualization prepares a separately verified corrected result."
                     if legacy_grid else
                     "Verified physical-t=1 surface from Deformetrica compute Shooting."),
                )
            )

    ratios = tuple(float(value) for value in verified.pca.explained_variance_ratio)
    backend = report.manifest["backend"]
    result = report.result
    configured_max = optimization_evidence["configured_maximum_iterations"]
    iteration_limit_text = (
        " · no joint iteration limit" if configured_max is None
        else f" of maximum {configured_max}"
    )
    final_iteration = int(optimization_evidence["last_observed_iteration"])
    observations = int(optimization_evidence["observations"])
    raw_duration = optimization_evidence["duration_seconds"]
    duration_seconds = None if raw_duration is None else float(raw_duration)
    total_output_bytes = sum(int(record["bytes"]) for record in report.inventory)
    passed_checks = sum(check.status == "pass" for check in report.checks)
    project_name = str(report.manifest["project"]["name"])
    units = str(report.manifest["effective_config"]["input"]["units"])
    overview = (
        ResultReviewItem("Project", project_name, "Name stored in the immutable run manifest."),
        ResultReviewItem(
            "Engine",
            f"Deformetrica reference · contract {backend['contract_version']}",
            "External reference engine route that generated the atlas parameters.",
        ),
        ResultReviewItem(
            "Dataset",
            f"{inputs['subjects']} subjects · {units}",
            "Subject count and declared coordinate unit bound before execution.",
        ),
        ResultReviewItem(
            "Parameter space",
            f"{inputs['control_point_count']} control points · {inputs['dimension']}D",
            "Dimensions declared by the Deformetrica momenta header and cross-checked.",
        ),
        ResultReviewItem(
            "PCA method",
            str(manifest["pca"]["method"])
            + (
                " — default"
                if str(manifest["pca"]["method_id"]) == "lddmm_deformation_kernel_pca"
                else ""
            ),
            (
                "The method and metric are stored in the verified PCA bundle; generic RBF "
                "KernelPCA is not substituted silently."
            ),
        ),
    )
    optimization = (
        ResultReviewItem(
            "Execution",
            f"completed · return code {result['return_code']}",
            "Terminal engine execution state independently verified by the parent.",
        ),
        ResultReviewItem(
            "Original fit history"
            if "recovery" in optimization_evidence
            else "Observed iterations",
            f"{observations} logged states · last iteration {final_iteration}"
            f"{iteration_limit_text}",
            "An iteration limit is a computational budget."
            if configured_max is not None else
            "Morphospace stability governs the joint atlas stop.",
        ),
        ResultReviewItem(
            "Original run duration" if "recovery" in optimization_evidence else "Duration",
            "not recorded" if duration_seconds is None else _format_duration(duration_seconds),
            "Measured wall-clock duration stored in terminal run evidence.",
        ),
        *(atlas_stop.items if atlas_stop is not None else (
            ResultReviewItem(
                "Reported stop signal",
                str(optimization_evidence["reported_stop_signal"]).replace("_", " "),
                str(optimization_evidence["stop_interpretation"]),
            ),
            _UNKNOWN_HITS,
        )),
        ResultReviewItem(
            "Final plotted state",
            f"last logged iteration {final_iteration}",
            str(optimization_evidence["final_state_visibility"]),
        ),
    )
    if "recovery" in optimization_evidence:
        recovery = optimization_evidence["recovery"]
        optimization += (
            ResultReviewItem(
                "Saved-state final export",
                f"iteration {recovery['checkpoint_iteration']} · 0 new optimizer iterations",
                "The protected unchanged-state receipt was checked; the curve is retained "
                "from the original optimizer run, not a new convergence test.",
            ),
            ResultReviewItem(
                "Final export duration",
                _format_duration(float(result["duration_seconds"])),
                "Time spent writing the recovered outputs, separate from the original run.",
            ),
        )
    quality_items = [
        ResultReviewItem(
            "Run evidence",
            f"{passed_checks} of {len(report.checks)} checks passed",
            "Manifest, event, inventory, result, and actual output-file integrity checks.",
        ),
        ResultReviewItem(
            "Deformetrica outputs",
            f"{len(report.inventory)} files · {_format_bytes(total_output_bytes)}",
            "Exact terminal output inventory; unlisted files cause verification failure.",
        ),
        ResultReviewItem(
            "PCA snapshot",
            f"{len(manifest['artifacts'])} files",
            "Copied raw parameters, open tables, static plots, hashes, and recomputation contract.",
        ),
    ]
    quality_items.append(
        ResultReviewItem(
            "Reference PCA deformation meshes",
            (
                f"{len(deformation_result['endpoints'])} verified Shooting endpoints"
                if deformation_result is not None
                else "not generated"
            ),
            (
                "Mean and ±PC surfaces were generated by the source Deformetrica runtime."
                if deformation_result is not None
                else "Create and execute a prospective reference PCA Shooting design to add them."
            ),
        )
    )
    if qc_metrics is not None:
        quality_items.extend(
            (
                ResultReviewItem(
                    "Full-cohort registration QC",
                    f"{len(registration_qc)} subjects ranked · {SURFACE_LABEL}",
                    "8,192 area-stratified points per surface and repeat. Maximum directed "
                    "P95 over both directions and two repeats. Screening uses absolute distances.",
                ) if surface else ResultReviewItem(
                    "Full-cohort registration QC",
                    (
                        f"{len(registration_qc)} subjects ranked · pooled p95 "
                        f"{qc_metrics.residual_p95:.6g} · median "
                        f"{qc_metrics.residual_median:.6g}"
                    ),
                    "Symmetric nearest-vertex distances are a geometric QC proxy, not "
                    "the configured Deformetrica attachment metric.",
                ),
                ResultReviewItem(
                    "Topology and area-change evidence",
                    (
                        f"{qc_metrics.invalid_face_count} invalid faces · area-change "
                        f"p95 {qc_metrics.distortion_p95:.6g}"
                    ),
                    "Large biologically necessary deformation is not a failure by itself; "
                    "invalid faces and implausible correspondence remain failure evidence.",
                ),
            )
        )
    else:
        quality_items.append(
            ResultReviewItem(
                "Full-cohort registration QC",
                "unavailable",
                qc_unavailable_reason or "No complete subject reconstruction set was found.",
            )
        )
    quality = tuple(quality_items)
    workflow_manifest = run / "manifest.json"
    bundle_manifest = bundle_directory / REFERENCE_PCA_MANIFEST
    return ModernResultReview(
        run_directory=run,
        bundle_directory=bundle_directory,
        project_name=project_name,
        created_at=str(manifest["created_at"]),
        workflow_manifest_path=workflow_manifest,
        workflow_manifest_sha256=sha256_file(workflow_manifest),
        bundle_manifest_path=bundle_manifest,
        bundle_manifest_sha256=sha256_file(bundle_manifest),
        optimizer_converged=None,
        optimizer_termination_reason=(
            atlas_stop.reason if atlas_stop is not None
            else str(optimization_evidence["reported_stop_signal"])
        ),
        optimizer_cycles_completed=(
            accepted_iteration if accepted_iteration is not None else final_iteration
        ),
        optimizer_max_cycles=configured_max,
        overview=overview,
        optimization=optimization,
        atlas_stop_label=atlas_stop.label if atlas_stop else None,
        atlas_stop_mode=stop_mode,
        stopping_criteria=atlas_stop.criteria if atlas_stop else None,
        pca=_pca_items(manifest, ratios),
        quality=quality,
        artifacts=tuple(artifacts),
        scientific_boundaries=(
            str(manifest["scientific_boundary"]),
            *report.convergence_limitations,
            "A completed Deformetrica process and improving objective do not by themselves "
            "establish adequate registration or optimizer convergence.",
            "The linear momenta PCA is descriptive and does not establish taxonomic, "
            "biological, group-separation, or causal claims.",
            "Registration-QC ranking prioritizes inspection; a high residual may reflect "
            "a real biological extreme, underfit, or both and is not an exclusion rule.",
        ),
        pca_pc2_pc3_unavailable_reason=(
            None
            if secondary is not None
            else str(pca["plots"]["scores_pc2_pc3_unavailable_reason"])
        ),
        engine_route="deformetrica_reference",
        anatomy_retention_targets=atlas_retention_targets(
            report.manifest.get("effective_config", {})
        ),
        pca_method_id=str(pca["method_id"]),
        pca_method_label=(
            shape_method_label(str(pca["method_id"]), str(pca["method"]))
            + (" — default" if str(pca["method_id"]) == "lddmm_deformation_kernel_pca" else "")
        ),
        execution_duration_seconds=duration_seconds,
        optimizer_stop_interpretation=(
            atlas_stop.interpretation if atlas_stop is not None
            else str(optimization_evidence["stop_interpretation"])
        ),
        optimizer_last_logged_iteration=final_iteration if accepted_iteration is not None else None,
        additional_artifact_roots=(
            output_directory.resolve(),
            staged_input_directory.resolve(),
            *((deformation_result_directory.resolve(),) if deformation_result is not None else ()),
        ),
        additional_manifest_bindings=(
            (
                (
                    deformation_result_directory / PCA_DEFORMATION_RESULT_NAME,
                    sha256_file(deformation_result_directory / PCA_DEFORMATION_RESULT_NAME),
                ),
            )
            if deformation_result is not None
            else ()
        ),
        registration_qc=registration_qc,
        registration_qc_metric_label=SURFACE_LABEL if surface else VERTEX_LABEL,
        registration_qc_definition=definition(version) if surface else None,
        registration_geometry=geometry,
        pca_excluded_subjects=tuple(cohort["excluded_subjects"]) if cohort is not None else (),
    )


def _bind_reference_qc(review: ModernResultReview, *, initialize: bool) -> ModernResultReview:
    """Freeze the original review binding, even if another PCA is made later."""
    surface = review.registration_qc_definition is not None
    protocol = ({
        "version": 3 if review.registration_geometry else 2,
        **({"registration_geometry": review.registration_geometry}
           if review.registration_geometry else {}),
        "distance_definition": review.registration_qc_definition,
        **_surface_screening(review),
    } if surface else {"version": 1})
    marker = registration_qc_directory(review) / _QC_PCA_WORKFLOW
    legacy = review.run_directory / DEFAULT_REFERENCE_PCA_DIRECTORY / REFERENCE_PCA_MANIFEST
    sources = {"atlas": review.workflow_manifest_path, "legacy-pca": legacy}
    if initialize and not marker.exists() and not marker.is_symlink():
        version = review.registration_qc_definition["version"] if surface else None
        if surface_protocol(review.run_directory) != (version, review.registration_geometry):
            raise ModernResultReviewError("Atlas QC changed during measurement. Reopen the atlas.")
        if any(review.run_directory.glob("analysis/reference-pca-qc-*")):
            raise ModernResultReviewError("The saved PCA cohort lacks its visual-review workflow.")
        scope = "legacy-pca" if legacy.is_file() else "atlas"
        payload = {
            **protocol,
            "atlas_manifest_sha256": review.workflow_manifest_sha256,
            "registration_scope": scope,
            "registration_manifest_sha256": sha256_file(sources[scope]),
        }
        try:
            write_text_safely(marker, json.dumps(payload, sort_keys=True) + "\n", overwrite=False)
        except FileExistsError:
            pass
    if marker.is_symlink() or not marker.is_file():
        raise ModernResultReviewError("The saved PCA review workflow is missing or symbolic.")
    payload = json.loads(marker.read_text(encoding="utf-8"))
    if (
        not isinstance(payload, dict)
        or any(payload.get(key) != value for key, value in protocol.items())
        or payload.get("atlas_manifest_sha256") != review.workflow_manifest_sha256
        or payload.get("registration_scope") not in sources
    ):
        raise ModernResultReviewError(
            "The saved PCA review workflow belongs to different evidence."
        )
    path = sources[payload["registration_scope"]]
    if path.is_symlink() or sha256_file(path) != payload.get("registration_manifest_sha256"):
        raise ModernResultReviewError("The source of the saved visual review has changed.")
    return replace(review, registration_manifest_path=path,
                   registration_manifest_sha256=payload["registration_manifest_sha256"])


def _review_qc_selected_reference(run, *, publish, progress_callback=None, legacy_qc=False):
    from diffeoforge.desktop.registration_release import (
        RELEASE_NAME,
        load_visual_review_draft,
        release_registration_results,
        require_registration_release,
        required_registration_inspections,
    )

    qc_cache = {}
    pending = review_reference_result(
        run, qc_only=True, progress_callback=progress_callback, legacy_qc=legacy_qc,
        _qc_cache=qc_cache,
    )
    if not pending.registration_qc:
        return pending
    check_cancelled()
    pending = _bind_reference_qc(pending, initialize=publish)
    try:
        decisions, inspections = load_visual_review_draft(pending)
        required = required_registration_inspections(pending, decisions)
        release = registration_qc_directory(pending) / RELEASE_NAME
        saved = registration_qc_directory(pending) / _REGISTRATION_QC_FINALIZED
        if (publish and not required and not release.exists() and not release.is_symlink()
                and not saved.exists() and not saved.is_symlink()):
            release_registration_results(pending, decisions, inspections)
        require_registration_release(pending, decisions, inspections)
        finalized = load_finalized_registration_qc_review(pending)
        if finalized is None:
            raise ModernResultReviewError("Finish visual review before computing PCA.")
    except ModernResultReviewError as error:
        return replace(pending, pca_blocked_reason=str(error))

    n_included = len(pending.registration_qc) - sum(value == "fail" for value in decisions.values())
    if n_included < 2:
        return replace(pending, pca_blocked_reason=(
            f"PCA needs two included specimens. The visual review currently leaves {n_included}."
        ))

    def require_unchanged_review() -> None:
        require_registration_release(pending, *load_visual_review_draft(pending))
        current = load_finalized_registration_qc_review(pending)
        if current is None or current.sha256 != finalized.sha256:
            raise ModernResultReviewError(
                "The visual review changed while PCA was prepared. Reload it."
            )

    bundle = pending.run_directory / "analysis" / f"reference-pca-qc-{finalized.sha256}"
    if bundle.is_symlink():
        raise ModernResultReviewError("The saved QC-selected PCA path is symbolic.")
    if not bundle.exists():
        check_cancelled()
        if not publish:
            return replace(pending, pca_blocked_reason="Open the atlas in DF to prepare its PCA.")
        if progress_callback is not None:
            progress_callback(0, 0, f"Computing PCA for {n_included} included specimens")
        try:
            _write_reference_pca_bundle_from_inputs(
                load_reference_momenta(run), bundle,
                qc_cohort={"decisions": decisions, "review_sha256": finalized.sha256},
            )
        except ReferencePCAUnavailableError as error:
            require_unchanged_review()
            return replace(pending, pca_blocked_reason=f"{error}. Your QC decisions are saved.")
    review = review_reference_result(
        run, create_pca_if_missing=False, bundle_directory=bundle,
        progress_callback=progress_callback, legacy_qc=legacy_qc, _qc_cache=qc_cache,
    )
    if review.registration_qc != pending.registration_qc:
        raise ModernResultReviewError("Atlas QC changed during PCA preparation. Reopen the atlas.")
    manifest = json.loads(review.bundle_manifest_path.read_text(encoding="utf-8"))
    cohort = manifest.get("qc_cohort") or {}
    if cohort.get("review_sha256") != finalized.sha256 or cohort.get("decisions") != decisions:
        raise ModernResultReviewError("The verified PCA belongs to a different visual review.")
    require_unchanged_review()
    return replace(
        review,
        registration_manifest_path=pending.registration_manifest_path,
        registration_manifest_sha256=pending.registration_manifest_sha256,
        pca_review_sha256=finalized.sha256,
    )


def review_desktop_reference_result(run_directory, *, progress_callback=None) -> ModernResultReview:
    """Review a complete atlas first and prepare its PCA once the review permits it."""
    run = Path(run_directory).expanduser().resolve()
    return _review_qc_selected_reference(run, publish=True, progress_callback=progress_callback)


def review_current_reference_result(
    run_directory, *, create_pca_if_missing: bool = False, legacy_qc: bool = False,
) -> ModernResultReview:
    """Load the current approved analysis, while retaining legacy run support."""
    run = Path(run_directory).expanduser().resolve()
    marker = run / "reviews" / _QC_PCA_WORKFLOW
    if not marker.exists() and not marker.is_symlink():
        if any(run.glob("analysis/reference-pca-qc-*")):
            raise ModernResultReviewError("The saved PCA cohort lacks its visual-review workflow.")
        return review_reference_result(
            run, create_pca_if_missing=create_pca_if_missing, legacy_qc=legacy_qc,
        )
    review = _review_qc_selected_reference(run, publish=False, legacy_qc=legacy_qc)
    if review.pca_pending:
        raise ModernResultReviewError(review.pca_blocked_reason or "PCA is awaiting visual review.")
    return review
