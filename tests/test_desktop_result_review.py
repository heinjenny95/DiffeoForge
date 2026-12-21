from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from test_reference_pca import _completed_reference_run  # noqa: E402

from diffeoforge.desktop.reference_result_review import review_reference_result  # noqa: E402
from diffeoforge.desktop.result_review import (  # noqa: E402
    ModernResultReviewError,
    review_modern_result,
    verify_result_artifact,
)
from diffeoforge.desktop.worker_protocol import sha256_file  # noqa: E402


def test_legacy_reader_rejects_incomplete_workflow_even_with_matching_checksum(
    tmp_path: Path,
) -> None:
    manifest = tmp_path / "workflow-manifest.json"
    manifest.write_text("{}\n", encoding="utf-8")
    (tmp_path / "workflow-manifest.sha256").write_text(
        f"{sha256_file(manifest)}  {manifest.name}\n", encoding="ascii"
    )

    with pytest.raises(ModernResultReviewError, match="manifest schema validation failed"):
        review_modern_result(tmp_path)


def test_verified_result_exposes_bounded_summary_and_inventory(
    tmp_path: Path,
) -> None:
    run = _completed_reference_run(tmp_path)

    review = review_reference_result(run)

    assert review.run_directory == run.resolve()
    assert review.project_name == "minimal-example"
    assert review.engine_route == "deformetrica_reference"
    assert review.workflow_manifest_sha256 == sha256_file(review.workflow_manifest_path)
    assert review.bundle_manifest_sha256 == sha256_file(review.bundle_manifest_path)
    assert review.optimizer_converged is None
    assert review.optimizer_termination_reason == "tolerance_threshold"
    assert review.optimizer_cycles_completed == 1
    assert review.optimizer_max_cycles == 100
    assert {item.label for item in review.overview} >= {
        "Project",
        "Engine",
        "Dataset",
        "PCA method",
    }
    assert {item.label for item in review.optimization} >= {
        "Execution",
        "Observed iterations",
        "Reported stop signal",
    }
    assert review.pca[0].label == review.pca_method_label
    assert any(item.label == "PC1" for item in review.pca)
    assert {artifact.key for artifact in review.artifacts} >= {
        "estimated-template",
        "reference-convergence",
        "optimizer-convergence-plot",
        "pca-summary",
        "pca-scores",
        "pca-scree",
        "pca-score-plot",
    }
    reconstruction_artifacts = tuple(
        artifact
        for artifact in review.artifacts
        if artifact.key.startswith("subject-reconstruction-")
    )
    assert len(reconstruction_artifacts) == 5
    assert len(review.registration_qc) == 5
    assert review.registration_qc_metric_label == "Point-to-surface P95 (coordinate units)"
    assert review.registration_qc_definition["method"] == "point-to-surface"
    for item in review.registration_qc:
        assert item.surface_qc["p95"] == item.residual_p95
        assert len(item.surface_qc["repeats"]) == 2
        original = verify_result_artifact(review, item.original_artifact_key)
        assert original.is_relative_to(run / "input")
        assert verify_result_artifact(review, item.reconstruction_artifact_key).is_file()
    assert {artifact.label for artifact in reconstruction_artifacts} == {
        f"Subject reconstruction: subject-0{index}" for index in range(1, 6)
    }
    engine = next(item for item in review.overview if item.label == "Engine")
    assert engine.value.startswith("Deformetrica reference")
    assert len({artifact.key for artifact in review.artifacts}) == len(review.artifacts)
    assert all(artifact.path.is_file() for artifact in review.artifacts)
    assert any("biological" in boundary.lower() for boundary in review.scientific_boundaries)
    assert verify_result_artifact(review, "pca-scree") == review.artifact("pca-scree").path
    assert verify_result_artifact(review, "optimizer-convergence-plot") == review.artifact(
        "optimizer-convergence-plot"
    ).path


def test_visual_review_preserves_source_artifacts(tmp_path: Path) -> None:
    from diffeoforge.desktop.reference_result_review import save_registration_qc_draft
    from diffeoforge.desktop.registration_release import (
        inspection_binding,
        release_registration_results,
        require_registration_release,
    )

    run = _completed_reference_run(tmp_path)
    review = review_reference_result(run)

    def source_hashes() -> dict[Path, str]:
        return {
            path.relative_to(run): sha256_file(path)
            for path in run.rglob("*")
            if path.is_file() and not path.is_relative_to(run / "reviews")
        }

    before = source_hashes()
    decisions = {item.subject_name: "pass" for item in review.registration_qc}
    inspections = {subject: inspection_binding(review, subject) for subject in decisions}
    save_registration_qc_draft(review, decisions, visual_inspections=inspections)
    release_registration_results(review, decisions, inspections)
    reopened = review_reference_result(run)
    require_registration_release(reopened, decisions, inspections)
    assert before == source_hashes()


def test_artifact_handoff_refuses_tampering_manifest_changes_and_path_escape(
    tmp_path: Path,
) -> None:
    run = _completed_reference_run(tmp_path)
    review = review_reference_result(run)
    artifact = review.artifact("pca-scree")
    original = artifact.path.read_bytes()

    artifact.path.write_bytes(original + b"\n<!-- changed -->\n")
    with pytest.raises(ModernResultReviewError, match="artifact changed"):
        verify_result_artifact(review, artifact.key)
    artifact.path.write_bytes(original)
    assert verify_result_artifact(review, artifact.key) == artifact.path

    outside = tmp_path / "outside.svg"
    outside.write_bytes(original)
    escaped = replace(
        review,
        artifacts=(
            replace(
                artifact,
                path=outside,
                bytes=outside.stat().st_size,
                sha256=sha256_file(outside),
            ),
        ),
    )
    with pytest.raises(ModernResultReviewError, match="escapes"):
        verify_result_artifact(escaped, artifact.key)

    workflow_manifest = review.workflow_manifest_path
    workflow_manifest.write_bytes(workflow_manifest.read_bytes() + b"\n")
    with pytest.raises(ModernResultReviewError, match="Workflow manifest changed"):
        verify_result_artifact(review, artifact.key)


def test_unknown_artifact_key_is_not_opened(tmp_path: Path) -> None:
    review = review_reference_result(_completed_reference_run(tmp_path))

    with pytest.raises(ModernResultReviewError, match="Unknown result artifact"):
        verify_result_artifact(review, "not-in-the-inventory")
