"""Plan the human-readable files for one verified, released reference atlas."""

from __future__ import annotations

import hashlib
import re
import unicodedata

from diffeoforge.analysis.pca_artifacts import legacy_pca_csv, pca_csv_label
from diffeoforge.desktop.atlas_qc import CROSSING_COLUMNS
from diffeoforge.desktop.atlas_stop_text import incomplete_atlas_warning
from diffeoforge.desktop.result_review import (
    ModernResultArtifact,
    ModernResultReview,
    ModernResultReviewError,
    verify_result_artifact,
)
from diffeoforge.scientific_csv import (
    csv_number_cell,
    csv_table_text,
    csv_text_cell,
    ordered_labels,
)
from diffeoforge.strict_json import load_strict_json_object

_FILES = {
    "estimated-template": "Atlas/Atlas template.vtk",
    "reference-control-points-table": "Atlas/Control points.csv",
    "reference-momenta-table": "Atlas/Momenta.csv",
    "reference-convergence": "Atlas/Convergence.csv",
    "stopping-criteria-summary": "Atlas/Stopping criteria summary.csv",
    "optimizer-convergence-plot": "Atlas/Convergence.svg",
    "pca-scores": "PCA/Scores.csv",
    "pca-loadings": "PCA/Loadings.csv",
    "pca-scree": "PCA/Scree plot.svg",
    "pca-score-plot-pc2-pc3": "PCA/PC2 vs PC3.svg",
}
_DECISIONS = {"pass": "Plausible", "uncertain": "Uncertain", "fail": "Implausible"}
_DEVICE = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", re.I)


def _reconstruction_names(subjects: set[str]) -> dict[str, str]:
    """Keep the original ID in the QC table even when its filename must change."""
    names = {}
    used = set()
    for subject in ordered_labels(subjects):
        stem = re.sub(r"(?:\.vtk)+$", "", unicodedata.normalize("NFC", subject), flags=re.I)
        stem = (
            "".join(c if c.isprintable() and c not in '<>:"/\\|?*' else "_" for c in stem).strip(
                " ."
            )
            or "Specimen"
        )
        # Keep accession numbers at the end of long specimen names.
        if len(stem) > 56:
            stem = stem[:31] + "_" + stem[-24:]
        if _DEVICE.fullmatch(stem.split(".", 1)[0].rstrip()):
            stem = "_" + stem
        name = stem
        number = 1
        while name.upper().casefold() in used:
            number += 1
            name = f"{stem} ({number})"
        used.add(name.upper().casefold())
        names[subject] = f"Reconstructions/{name}.vtk"
    return names


def _explained_variance(review: ModernResultReview) -> tuple[bytes, int]:
    """Export all components from the verified summary, before UI rounding or truncation."""
    path = verify_result_artifact(review, "pca-summary")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != review.artifact("pca-summary").sha256:
        raise ModernResultReviewError("PCA summary changed while preparing results.")
    summary = load_strict_json_object(data, path, label="PCA summary")
    if legacy_pca_csv(summary) and any(
        pca_csv_label(item.subject_name, legacy=True) != csv_text_cell(item.subject_name)
        for item in review.registration_qc
    ):
        raise ModernResultReviewError(
            "This older atlas uses incompatible CSV specimen names. "
            "Use the verified results in DiffeoForge."
        )
    components = zip(
        summary["explained_variance"], summary["explained_variance_ratio"], strict=True
    )
    rows = (
        (
            f"PC{index}",
            csv_number_cell(variance),
            csv_number_cell(ratio),
            csv_number_cell(100 * ratio),
        )
        for index, (variance, ratio) in enumerate(components, 1)
    )
    table = csv_table_text(
        ("Component", "Variance", "Fraction explained", "Variance explained (%)"), rows
    ).encode("utf-8")
    return table, summary["number_of_components"]


def result_files(
    review: ModernResultReview, decisions: dict[str, str]
) -> dict[str, ModernResultArtifact | bytes]:
    """Return copy sources and derived tables without modifying the reviewed project."""
    if review.engine_route != "deformetrica_reference" or review.pca_pending:
        raise ModernResultReviewError("A completed Deformetrica PCA is required.")
    subjects = {item.subject_name for item in review.registration_qc}
    excluded = set(review.pca_excluded_subjects)
    if (
        not subjects
        or len(subjects) != len(review.registration_qc)
        or decisions.keys() - subjects
        or set(decisions.values()) - _DECISIONS.keys()
        or excluded != {name for name, value in decisions.items() if value == "fail"}
    ):
        raise ModernResultReviewError("The specimen review differs from the saved PCA cohort.")

    artifacts = {artifact.key: artifact for artifact in review.artifacts}
    if not {"estimated-template", "pca-scores", "pca-loadings"} <= artifacts.keys():
        raise ModernResultReviewError("The reviewed template or PCA tables are missing.")
    files: dict[str, ModernResultArtifact | bytes] = {
        path: artifacts[key] for key, path in _FILES.items() if key in artifacts
    }
    files["PCA/Explained variance.csv"], components = _explained_variance(review)
    axes = "PC1" if components == 1 else "PC1 vs PC2"
    files[f"PCA/{axes}.svg"] = review.artifact("pca-score-plot")
    names = _reconstruction_names(subjects)
    rows = []
    for item in review.registration_qc:
        subject = item.subject_name
        reconstruction = artifacts.get(item.reconstruction_artifact_key)
        if (
            reconstruction is None
            or reconstruction.kind != "vtk"
            or not reconstruction.key.startswith("subject-reconstruction-")
        ):
            raise ModernResultReviewError("The reviewed reconstruction is unavailable.")
        files[names[subject]] = reconstruction
        rows.append(
            (
                csv_text_cell(subject),
                _DECISIONS[decisions[subject]] if subject in decisions else "Unreviewed",
                csv_text_cell(review.registration_qc_metric_label),
                csv_number_cell(item.residual_p95),
                csv_number_cell((item.surface_qc or {}).get("p95_percent")),
                "No" if subject in excluded else "Yes",
                names[subject],
                *(tuple(csv_number_cell(item.surface_qc["crossings"][key])
                        for key in CROSSING_COLUMNS) if review.registration_geometry else ()),
            )
        )
    files["Quality control.csv"] = csv_table_text(
        (
            "Specimen",
            "Visual decision",
            "Metric",
            "P95",
            "P95 (% of target diagonal)",
            "Included in PCA",
            "Reconstruction",
            *(("Template crossing pairs", "Fit crossing pairs", "New crossing pairs",
               "Faces in new crossing pairs") if review.registration_geometry else ()),
        ),
        rows,
    ).encode("utf-8")
    iteration = (
        "Accepted iteration"
        if review.optimizer_last_logged_iteration is not None
        else "Last logged iteration"
    )
    warning = incomplete_atlas_warning(review)
    notice = f"{warning}\n\n" if warning else ""
    files["Read me.txt"] = (
        f"{notice}"
        f"DiffeoForge — {review.project_name}\n"
        f"Reported stop — {review.optimizer_termination_reason.replace('_', ' ')}\n"
        f"{iteration} {review.optimizer_cycles_completed}\n\n"
        f"{review.pca_method_label}\n"
        f"PCA includes {len(subjects - excluded)} of {len(subjects)} atlas specimens.\n"
        "Match PCA scores to specimens by name. Row order can differ between tables.\n\n"
        "Quality control.csv lists each reconstruction and its visual decision.\n"
        "P95 measures geometric fit. Anatomical accuracy requires visual assessment.\n\n"
        "Keep the original DiffeoForge project to reopen or continue the analysis.\n"
    ).encode()
    return files
