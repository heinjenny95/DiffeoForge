"""Cross-stage software checks using CC0 meshes and synthetic backend outputs only."""

import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pytest
from test_pca_endpoint_topology import _execute as _synthetic_shooting
from test_reference_calibration_study import _project
from test_reference_pca import _completed_reference_run
from test_scientific_provenance import _SyntheticController

from diffeoforge import pca_media
from diffeoforge import reference_calibration_study as study
from diffeoforge.config import load_config, validate_input_paths
from diffeoforge.desktop import project_setup
from diffeoforge.desktop import reference_result_review as results
from diffeoforge.desktop.registration_release import (
    inspection_binding,
    release_registration_results,
)
from diffeoforge.desktop.result_review import ModernResultReviewError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_handoff import _write_linked_atlas_config, initialization
from diffeoforge.reference_atlas_stop import OPTIMIZER_CONVERGENCE, stop_policy
from diffeoforge.reference_pca import (
    REFERENCE_PCA_MANIFEST,
    load_reference_momenta,
    read_deformetrica_momenta,
    verify_reference_pca_bundle,
    write_reference_pca_bundle,
)
from diffeoforge.reference_pca_deformations import create_reference_pca_deformation_design
from diffeoforge.reference_pca_stability import (
    verify_reference_pca_stability,
    write_reference_pca_stability,
)
from diffeoforge.reference_stage_retention import keep_previous_fit
from diffeoforge.scientific_report import (
    SCIENTIFIC_REPORT_MANIFEST,
    SCIENTIFIC_REPORT_SIDECAR,
    ScientificReportError,
    collect_scientific_atlas_report,
    verify_scientific_atlas_report,
    write_scientific_atlas_report,
)


def _select_reviewed_candidate(stage):
    """Simulate explicit decisions in this temporary synthetic study only."""
    candidate_id = stage.candidates[0].candidate_id
    root = stage.study_directory
    assert stage.status == "awaiting_review"
    assert not stage.visual_reviews
    with pytest.raises(study.ReferenceCalibrationStudyError, match="Every pilot specimen"):
        study.record_reference_calibration_stage_review(
            root,
            selected_candidate_id=candidate_id,
            visual_approvals={},
        )
    labels = [subject.filename for subject in stage.plan.selected_pilot_subjects]
    study.record_reference_calibration_candidate_review(
        root,
        candidate_id=candidate_id,
        approved=True,
        reviewed_subjects=labels,
        subject_decisions=dict.fromkeys(labels, "pass"),
        anatomical_notes="Synthetic workflow fixture only.",
    )
    selected, _ = study.record_reference_calibration_stage_review(
        root,
        selected_candidate_id=candidate_id,
        visual_approvals={},
    )
    return selected


@pytest.fixture(scope="module")
def calibrated_pilot(tmp_path_factory):
    root = tmp_path_factory.mktemp("pilot")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DIFFEOFORGE_STATE_HOME", str(root / "state"))
        patch.setattr(
            project_setup,
            "select_preferred_reference_launcher",
            lambda: {"type": "native", "executable": "deformetrica"},
        )
        source = _project(root)
    pilot = study.create_reference_calibration_study(
        source, root / "study", pilot_max_iterations=50
    )
    runner = study.ReferenceCalibrationStudyRunner(
        pilot.study_directory,
        controller_factory=_SyntheticController,
    )
    second = _select_reviewed_candidate(runner.run_current_stage())
    third = keep_previous_fit(second.study_directory)
    keep_previous_fit(third.study_directory)
    integration = runner.run_current_stage()
    assert integration.integration_tolerances
    _select_reviewed_candidate(integration)
    reopened = study.load_reference_calibration_study(pilot.study_directory)
    assert reopened.status == "completed"
    return reopened.final_config_path, integration.candidates[0].run_directory


@pytest.fixture(scope="module")
def legacy_export_pilot(calibrated_pilot):
    # _completed_reference_run simulates the historical mesh-only output.
    # Declare that policy explicitly without altering the approved pilot.
    config_path, pilot_run = calibrated_pilot
    config = load_config(config_path)
    config["project"]["atlas_stop"] = stop_policy(OPTIMIZER_CONVERGENCE)
    path = _write_linked_atlas_config(config, config_path.with_name("legacy-export.yaml"))
    return path, pilot_run


def test_mesh_only_export_cannot_certify_a_monitored_run(calibrated_pilot, tmp_path):
    run = _completed_reference_run(tmp_path, config_path=calibrated_pilot[0])
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    policy = manifest["effective_config"]["project"]["atlas_stop"]
    assert policy["monitor"] is True and policy["mode"] == "morphospace_stability"
    with pytest.raises(ModernResultReviewError, match="joint stopping measurements"):
        results.review_reference_result(run, qc_only=True)


def test_pilot_handoff_to_joint_pca_stability_and_bound_report(legacy_export_pilot, tmp_path):
    config_path, pilot_run = legacy_export_pilot
    config = load_config(config_path)
    inputs = validate_input_paths(config, config_path)
    pilot = load_reference_momenta(pilot_run)
    plan = initialization(config)
    labels = tuple(subject.name for subject in inputs.subjects)
    indices = [labels.index(name) for name in pilot.subject_labels]
    assert len(indices) == 3 and len(labels) == 5
    assert plan["pilot_indices"] == indices
    assert plan["source_run_manifest_sha256"] == sha256_file(pilot_run / "manifest.json")
    assert plan["pilot_momenta_sha256"] == sha256_file(pilot.momenta_path)
    assert sha256_file(inputs.initial_control_points) == sha256_file(pilot.control_points_path)
    initial = read_deformetrica_momenta(inputs.initial_momenta)
    expected = np.zeros_like(initial)
    expected[indices] = pilot.momenta
    np.testing.assert_array_equal(initial, expected)

    # Distinct synthetic joint estimates share the same reviewed pilot and control basis.
    paths = (config_path, inputs.template, inputs.initial_control_points, inputs.initial_momenta)
    protected = {path: sha256_file(path) for path in paths}
    run = _completed_reference_run(
        tmp_path,
        config_path=config_path,
        run_id="atlas",
        three_components=True,
    )
    other = _completed_reference_run(tmp_path, config_path=config_path, run_id="comparison")
    joint = load_reference_momenta(run)
    assert initialization(joint.run_report.manifest["effective_config"]) == plan
    assert joint.subject_labels == labels
    assert not np.array_equal(joint.momenta[indices], pilot.momenta)
    review = results.review_desktop_reference_result(run)
    comparison = results.review_desktop_reference_result(other)
    bundle = verify_reference_pca_bundle(review.bundle_directory, source_run=run)
    assert bundle.pca.sample_labels == labels
    np.testing.assert_allclose(
        bundle.pca.reconstruct_training_data(),
        joint.momenta.reshape(len(labels), -1),
        atol=1e-10,
    )
    pair = write_reference_pca_stability(
        review.bundle_directory,
        comparison.bundle_directory,
        tmp_path / "pair",
        component_count=2,
    )
    verified = verify_reference_pca_stability(pair)
    assert verified.evidence.sample_labels == labels
    assert verified.evidence.feature_subspace_available
    assert verified.manifest["reference"]["momenta_sha256"] == sha256_file(joint.momenta_path)
    assert verified.manifest["comparison"]["manifest_sha256"] == comparison.bundle_manifest_sha256
    report = collect_scientific_atlas_report(run, pca_stability=pair)
    assert report.pca_stability["score_linear_cka"] == verified.evidence.score_linear_cka
    assert all(row.researcher_decision == "unreviewed" for row in report.subjects)
    claims = {claim.claim_id: claim.status for claim in report.claims}
    assert claims["pca_stability"] == "partial"
    assert claims["biological_validity"] == "not_assessed"
    artifact = write_scientific_atlas_report(report, tmp_path / "report")

    # A new exclusion changes the selected bundle, never the existing paired evidence.
    decisions = {labels[1]: "fail"}
    visual = {labels[1]: inspection_binding(review, labels[1])}
    results.save_registration_qc_draft(review, decisions, visual_inspections=visual)
    release_registration_results(review, decisions, visual)
    revised = results.review_desktop_reference_result(run)
    assert revised.pca_excluded_subjects == (labels[1],)
    with pytest.raises(ScientificReportError, match="selected PCA bundle"):
        collect_scientific_atlas_report(run, pca_stability=pair)
    assert verify_scientific_atlas_report(artifact.directory).manifest == artifact.manifest
    assert {path: sha256_file(path) for path in paths} == protected


def _gallery_with_synthetic_thumbnails(root, pca, reconstructions, endpoints, *args, **kwargs):
    """Use the production offline writer and archiver without graphics or video backends."""
    image = pytest.importorskip("PIL.Image")
    assert len(endpoints) == 1 + 2 * pca.number_of_components
    gallery = root / "PCA-Gallery"
    thumbnails = gallery / "thumbnails"
    thumbnails.mkdir(parents=True)
    for index, (record, label) in enumerate(
        zip(reconstructions, pca.sample_labels, strict=True),
        start=1,
    ):
        assert Path(record["path"]).name.endswith(f"__subject_{label}.vtk")
        image.new("RGB", (16, 16), (0, 60 * index, 100)).save(thumbnails / f"{index}.png")
    pca_media._write_gallery(gallery, [], [], pca, max_columns=3)
    pca_media._archive_gallery(gallery, root / "PCA-Gallery.zip")


@pytest.mark.parametrize(("indices", "axes"), [([0, 4], "0"), ([0, 2, 4], "0,1")])
def test_reviewed_cohort_binds_shooting_and_offline_gallery(
    legacy_export_pilot,
    tmp_path,
    monkeypatch,
    indices,
    axes,
):
    config_path, _ = legacy_export_pilot
    run = _completed_reference_run(
        tmp_path,
        config_path=config_path,
        run_id="atlas",
        three_components=True,
    )
    atlas = load_reference_momenta(run)
    labels = atlas.subject_labels
    included = tuple(labels[i] for i in indices)
    excluded = tuple(name for name in labels if name not in included)
    review = results.review_reference_result(run, qc_only=True)
    decisions = dict.fromkeys(excluded, "fail")
    decisions[included[0]] = "uncertain"
    visual = {name: inspection_binding(review, name) for name in decisions}
    results.save_registration_qc_draft(review, decisions, visual_inspections=visual)
    pending = results.review_desktop_reference_result(run)
    assert pending.pca_pending
    assert not list(run.glob("analysis/reference-pca-*"))
    release_registration_results(pending, decisions, visual)

    ready = results.review_desktop_reference_result(run)
    assert not ready.pca_pending
    assert ready.pca_excluded_subjects == excluded
    assert {row.subject_name for row in ready.registration_qc} == set(labels)
    bundle = verify_reference_pca_bundle(ready.bundle_directory, source_run=run)
    assert bundle.manifest["qc_cohort"]["review_sha256"] == ready.pca_review_sha256
    assert bundle.manifest["qc_cohort"]["decisions"] == decisions
    assert bundle.pca.sample_labels == included
    assert bundle.pca.number_of_components == len(included) - 1
    np.testing.assert_allclose(
        bundle.pca.reconstruct_training_data(),
        atlas.momenta[indices].reshape(len(indices), -1),
        atol=1e-10,
    )
    design = create_reference_pca_deformation_design(
        run,
        pca_bundle=ready.bundle_directory,
        components=bundle.pca.number_of_components,
    )
    endpoints = _synthetic_shooting(
        design,
        ready.bundle_directory.with_name(ready.bundle_directory.name + "-deformations-result"),
        monkeypatch,
    )
    monkeypatch.setattr(pca_media, "_render_media", _gallery_with_synthetic_thumbnails)
    media = pca_media.prepare_reference_media(
        run,
        tmp_path,
        bundle_directory=ready.bundle_directory,
        deformation_directory=endpoints,
    )
    verified = pca_media.verify_media(media, source_run=run)
    assert verified["specimen_labels"] == list(included)
    assert verified["anatomical_approval"] is False
    with zipfile.ZipFile(media / "PCA-Gallery.zip") as archive:
        assert archive.testzip() is None
        page = archive.read("PCA-Gallery/mesh-pca.html").decode("utf-8")
        rows = json.loads(archive.read("PCA-Gallery/mesh-pca.json"))
    assert re.findall(r'<option value="([^"]*)"', page) == [axes]
    assert [row["label"] for row in rows] == list(included)
    assert all(name not in page for name in excluded)
    np.testing.assert_array_equal([row["scores"] for row in rows], bundle.pca.scores)

    report = collect_scientific_atlas_report(run)
    assert report.pca_cohort == bundle.manifest["qc_cohort"]
    assert {row.subject: row.researcher_decision for row in report.subjects} == {
        name: decisions.get(name, "unreviewed") for name in labels
    }
    assert next(c.status for c in report.claims if c.claim_id == "registration_quality") == (
        "not_supported"
    )
    assert load_reference_momenta(run).source_hashes == atlas.source_hashes


def test_resealed_report_rejects_changed_decision_even_with_same_review_hash_and_rows(tmp_path):
    run = _completed_reference_run(tmp_path)
    review = results.review_reference_result(run, qc_only=True)
    label = review.registration_qc[0].subject_name
    decisions = {label: "uncertain"}
    visual = {label: inspection_binding(review, label)}
    results.save_registration_qc_draft(review, decisions, visual_inspections=visual)
    release_registration_results(review, decisions, visual)
    ready = results.review_desktop_reference_result(run)
    report = collect_scientific_atlas_report(run)
    artifact = write_scientific_atlas_report(report, tmp_path / "report")
    verify_scientific_atlas_report(artifact.directory)

    # A separately valid numerical bundle could claim a pass for this same specimen.
    changed = write_reference_pca_bundle(
        run,
        run / "analysis" / "changed",
        qc_cohort={"review_sha256": ready.pca_review_sha256, "decisions": {label: "pass"}},
    )
    replacement = changed / REFERENCE_PCA_MANIFEST
    path = artifact.directory / SCIENTIFIC_REPORT_MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    evidence = manifest["source"]["evidence"]
    record = next(item for item in evidence if item["role"] == "analysis_manifest")
    record.update(path=str(replacement), sha256=sha256_file(replacement))
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (artifact.directory / SCIENTIFIC_REPORT_SIDECAR).write_text(sha256_file(path), encoding="ascii")
    with pytest.raises(ScientificReportError, match="Decision review does not match"):
        verify_scientific_atlas_report(artifact.directory)
