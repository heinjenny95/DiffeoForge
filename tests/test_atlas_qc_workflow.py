"""Protocol selection and immutability across atlas review generations."""

import json

import pytest
from test_reference_pca import _completed_reference_run

from diffeoforge import atlas_surface_qc
from diffeoforge.desktop import reference_result_review as results
from diffeoforge.desktop.atlas_qc import (
    SURFACE_LABEL,
    VERTEX_LABEL,
    WORKFLOW,
    measurement_text,
    uses_surface_qc,
)
from diffeoforge.desktop.registration_release import (
    RELEASE_NAME,
    inspection_binding,
    registration_inspection_plan,
    release_registration_results,
)
from diffeoforge.desktop.result_review import ModernResultReviewError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_pca import DEFAULT_REFERENCE_PCA_DIRECTORY
from diffeoforge.registration_screening import inspection_threshold


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


def _manual_release(review):
    decisions = dict.fromkeys((item.subject_name for item in review.registration_qc), "pass")
    inspections = {name: inspection_binding(review, name) for name in decisions}
    results.save_registration_qc_draft(review, decisions, visual_inspections=inspections)
    release_registration_results(review, decisions, inspections)
    return decisions


def test_surface_workflow_stores_per_subject_distances_and_absolute_fence(tmp_path, monkeypatch):
    run = _completed_reference_run(tmp_path)
    collect = results._collect_reference_calibration_metrics_from_report
    calls = []

    def measured(*args, **kwargs):
        calls.append(kwargs["atlas_surface"])
        return collect(*args, **kwargs)

    monkeypatch.setattr(results, "_collect_reference_calibration_metrics_from_report", measured)
    review = results.review_desktop_reference_result(run)
    assert calls == [True]
    assert review.registration_qc_metric_label == SURFACE_LABEL
    assert review.registration_source["registration_metric"] == atlas_surface_qc.VERSION
    marker = run / "reviews" / WORKFLOW
    saved = read(marker)
    assert saved["version"] == 3
    assert saved["registration_geometry"] == review.registration_geometry
    assert saved["distance_definition"] == atlas_surface_qc.definition()
    plan = registration_inspection_plan(review)
    assert saved["screening"] == plan
    assert plan["threshold"] == inspection_threshold(
        tuple(item.residual_p95 for item in review.registration_qc)
    )
    for item in review.registration_qc:
        row = plan["surface_qc"][item.subject_name]
        assert row == item.surface_qc
        assert item.residual_p95 == max(r["p95"] for r in row["repeats"])
        assert row["p95_percent"] == pytest.approx(100 * item.residual_p95 / row["target_diagonal"])
        assert "% of target diagonal" in measurement_text(item)
    decisions = _manual_release(review)
    finalized = results.load_finalized_registration_qc_review(review)
    exported = results.export_registration_qc_review(review, decisions)
    for path in (finalized.path, exported.path):
        payload = read(path)
        assert payload["distance_definition"] == saved["distance_definition"]
        rows = {s["subject_name"]: s["surface_qc"] for s in payload["subjects"]}
        assert rows == plan["surface_qc"]
        assert {s["subject_name"]: s["decision"] for s in payload["subjects"]} == decisions
    assert read(marker.with_name(RELEASE_NAME))["visual_review_scope"]["screening"] == plan
    reopened = results.review_desktop_reference_result(run)
    assert calls == [True, True]
    assert not reopened.pca_pending and reopened.registration_qc == review.registration_qc
    assert results.load_registration_qc_draft(reopened) == decisions
    name = review.registration_qc[0].subject_name
    saved["screening"]["surface_qc"][name]["p95_percent"] += 0.1
    write(marker, saved)
    with pytest.raises(ModernResultReviewError, match="different evidence"):
        results.review_desktop_reference_result(run)


def test_legacy_marker_keeps_original_decisions_and_pooled_vertex_values(tmp_path, monkeypatch):
    run = _completed_reference_run(tmp_path)
    folder = run / "reviews"
    folder.mkdir(exist_ok=True)
    identity = sha256_file(run / "manifest.json")
    write(folder / WORKFLOW, {
        "version": 1, "atlas_manifest_sha256": identity, "registration_scope": "atlas",
        "registration_manifest_sha256": identity,
    })
    monkeypatch.setattr(atlas_surface_qc, "surface_qc_many",
                        lambda *_: pytest.fail("Historical screen was relabelled"))
    review = results.review_desktop_reference_result(run)
    assert review.registration_qc_metric_label == VERTEX_LABEL
    assert all(item.surface_qc is None for item in review.registration_qc)
    assert "registration_metric" not in review.registration_source
    assert "distance_definition" not in registration_inspection_plan(review)
    decisions = _manual_release(review)
    # Recreate an untagged draft as saved before the protocol change.
    draft = folder / "registration-qc-draft.json"
    old = read(draft)
    del old["distance_definition"]
    write(draft, old)
    before = {p.name: sha256_file(p) for p in folder.iterdir()}
    reopened = results.review_desktop_reference_result(run)
    assert not reopened.pca_pending
    assert results.load_registration_qc_draft(reopened) == decisions
    assert reopened.registration_qc == review.registration_qc
    assert before == {p.name: sha256_file(p) for p in folder.iterdir()}
    exported = read(results.export_registration_qc_review(reopened, decisions).path)
    assert exported["distance_definition"]["method"] == "nearest-vertex"
    assert all("surface_qc" not in item for item in exported["subjects"])


@pytest.mark.parametrize("filename", [
    "registration-qc-draft.json", "registration-qc-finalized.json",
    "registration-qc-review-legacy.json", RELEASE_NAME,
])
def test_pre_workflow_evidence_cannot_be_overwritten_by_stale_window(tmp_path, filename):
    run = _completed_reference_run(tmp_path)
    review = results.review_reference_result(run, qc_only=True)
    assert uses_surface_qc(run)
    folder = run / "reviews"
    folder.mkdir(exist_ok=True)
    path = folder / filename
    write(path, {"source": {"run": "historical"}})
    digest = sha256_file(path)
    assert not uses_surface_qc(run)
    with pytest.raises(ModernResultReviewError, match="method changed"):
        results.save_registration_qc_draft(review, {})
    assert sha256_file(path) == digest
    write(folder / WORKFLOW, {"version": 2, "distance_definition": atlas_surface_qc.definition()})
    with pytest.raises(ModernResultReviewError, match="Conflicting"):
        uses_surface_qc(run)


def test_worker_failure_cannot_release_atlas_or_switch_metric(tmp_path, monkeypatch):
    run = _completed_reference_run(tmp_path)

    def fail(*args):
        raise RuntimeError("Triangle worker unavailable")

    monkeypatch.setattr(atlas_surface_qc, "surface_qc_many", fail)
    review = results.review_desktop_reference_result(run)
    assert review.pca_pending and not review.registration_qc
    assert "Triangle worker unavailable" in review.pca_blocked_reason
    assert not (run / DEFAULT_REFERENCE_PCA_DIRECTORY).exists()
    assert not list((run / "reviews").glob("*.json"))


def test_unknown_saved_definition_blocks_before_any_pca_is_made(tmp_path):
    run = _completed_reference_run(tmp_path)
    folder = run / "reviews"
    folder.mkdir(exist_ok=True)
    write(folder / WORKFLOW, {"version": 2, "distance_definition": {"version": "future"}})
    with pytest.raises(ModernResultReviewError, match="Unsupported"):
        results.review_reference_result(run)
    assert not (run / DEFAULT_REFERENCE_PCA_DIRECTORY).exists()
