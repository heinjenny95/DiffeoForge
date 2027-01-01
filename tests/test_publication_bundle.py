from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("numpy")

from test_pca_endpoint_topology import _execute as _synthetic_shooting  # noqa: E402
from test_reference_pca import _completed_reference_run, _reference_run_with_pca  # noqa: E402

from diffeoforge.cli import main  # noqa: E402
from diffeoforge.desktop.reference_result_review import review_reference_result  # noqa: E402
from diffeoforge.desktop.result_review import ModernResultReviewError  # noqa: E402
from diffeoforge.publication_bundle import (  # noqa: E402
    PUBLICATION_CAPTIONS,
    PUBLICATION_INDEX,
    PUBLICATION_README,
    PublicationBundleError,
    verify_publication_bundle,
    write_publication_bundle,
)
from diffeoforge.reference_pca import (  # noqa: E402
    CARTESIAN_REFERENCE_PCA_METHOD_ID,
    LDDMM_REFERENCE_PCA_METHOD_ID,
    REFERENCE_PCA_MANIFEST,
    write_reference_pca_bundle,
)
from diffeoforge.reference_pca_deformations import (  # noqa: E402
    DEFAULT_RESULT_DIRECTORY,
    create_reference_pca_deformation_design,
)
from diffeoforge.scientific_report import (  # noqa: E402
    ScientificReportError,
    collect_scientific_atlas_report,
)

FIXED_TIME = "2026-08-30T12:00:00+00:00"


@pytest.mark.parametrize("publication", [False, True])
def test_export_does_not_publish_when_final_result_allocation_fails(
    tmp_path, monkeypatch, publication,
):
    from diffeoforge import publication_bundle, scientific_report

    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    target = tmp_path / "export"
    before = set(tmp_path.iterdir())
    module, name = (
        (publication_bundle, "PublicationBundleArtifact") if publication
        else (scientific_report, "ScientificReportArtifact")
    )
    original = getattr(module, name)

    def fail_at_publication(directory, manifest):
        if directory == target:
            raise MemoryError("out of memory")
        return original(directory, manifest)

    monkeypatch.setattr(module, name, fail_at_publication)
    with pytest.raises(MemoryError, match="out of memory"):
        if publication:
            write_publication_bundle(run, target, created_at=FIXED_TIME)
        else:
            report = collect_scientific_atlas_report(run, created_at=FIXED_TIME)
            scientific_report.write_scientific_atlas_report(report, target)
    assert set(tmp_path.iterdir()) == before


@pytest.mark.parametrize("reason,mode,incomplete", [
    ("line_search_exhausted", "morphospace_stability", True),
    ("iteration_limit", "morphospace_stability", True),
    ("iteration_limit", "deformetrica_convergence", True),
    ("iteration_limit", "gradient_convergence", True),
    ("cancelled", "morphospace_stability", True),
    ("morphospace_stable", "morphospace_stability", False),
    ("iteration_limit", "iteration_target", False),
])
def test_scientific_exports_keep_verified_stop_visible(
    tmp_path, monkeypatch, reason, mode, incomplete,
):
    from dataclasses import replace

    import diffeoforge.publication_bundle as bundle
    import diffeoforge.scientific_report as reports
    from diffeoforge.desktop.atlas_stop_text import reason_label

    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    original = reports._review_atlas(run)
    label = reason_label(reason, mode)
    review = replace(
        original, optimizer_termination_reason=reason, optimizer_last_logged_iteration=1,
        optimizer_cycles_completed=1, atlas_stop_mode=mode, atlas_stop_label=label,
        optimizer_stop_interpretation=f"{label} at accepted joint-atlas iteration 1.",
    )
    monkeypatch.setattr(reports, "_review_atlas", lambda *args, **kwargs: review)
    report = collect_scientific_atlas_report(run)
    claim = next(c for c in report.claims if c.claim_id == "optimizer_convergence")
    assert (claim.status == "not_supported") == incomplete
    assert bool(report.as_manifest()["technical_summary"]["diagnostic_warning"]) == incomplete
    path = write_publication_bundle(run, tmp_path / "export").directory
    scientific = path / bundle.SCIENTIFIC_REPORT_DIRECTORY
    for artifact in (
        path / bundle.PUBLICATION_INDEX, path / bundle.PUBLICATION_README,
        path / bundle.PUBLICATION_CAPTIONS, scientific / reports.SCIENTIFIC_REPORT_HTML,
        scientific / reports.SCIENTIFIC_METHODS_TEXT, scientific / reports.SCIENTIFIC_CLAIMS_CSV,
    ):
        content = artifact.read_text(encoding="utf-8")
        assert ("Atlas incomplete." in content) == incomplete, artifact
        if incomplete:
            assert "iteration 1." in content and "diagnosis only" in content
            assert "Paper-ready" not in content


def test_reverify_pre_v303_failed_search_report(tmp_path, monkeypatch):
    from dataclasses import replace

    import diffeoforge.scientific_report as reports

    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    previous = replace(
        reports._review_atlas(run), optimizer_termination_reason="line_search_exhausted",
        atlas_stop_mode="morphospace_stability", optimizer_last_logged_iteration=1,
        optimizer_cycles_completed=1,
        optimizer_stop_interpretation="Line search exhausted at accepted joint-atlas iteration 1.",
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(reports, "_review_atlas", lambda *args, **kwargs: previous)
        legacy.setattr(reports, "SCIENTIFIC_REPORT_VERSION", "0.2")
        legacy.setattr(reports, "_diagnostic_warning", lambda review: "")
        old = reports.write_scientific_atlas_report(
            reports.collect_scientific_atlas_report(run), tmp_path / "old",
        )
    current = replace(previous, optimizer_stop_interpretation=(
        "Line search exhausted · morphospace stability unconfirmed "
        "at accepted joint-atlas iteration 1."
    ))
    monkeypatch.setattr(reports, "_review_atlas", lambda *args, **kwargs: current)
    reports.verify_scientific_atlas_report(old.directory)
    other = replace(current, optimizer_stop_interpretation=(
        "Line search exhausted at accepted joint-atlas iteration 2."
    ))
    monkeypatch.setattr(reports, "_review_atlas", lambda *args, **kwargs: other)
    with pytest.raises(ScientificReportError, match="claims or evidence differ"):
        reports.verify_scientific_atlas_report(old.directory)


@pytest.mark.parametrize(
    "method", [CARTESIAN_REFERENCE_PCA_METHOD_ID, LDDMM_REFERENCE_PCA_METHOD_ID]
)
def test_default_shooting_result_must_belong_to_selected_pca(tmp_path, monkeypatch, method):
    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    other = write_reference_pca_bundle(
        run, run / "analysis" / "other", method_id=method, created_at=FIXED_TIME
    )
    design = create_reference_pca_deformation_design(run, pca_bundle=other, components=1)
    _synthetic_shooting(design, run / DEFAULT_RESULT_DIRECTORY, monkeypatch)

    # This is a valid result, but only when viewing the bundle used for Shooting.
    selected = review_reference_result(run, bundle_directory=other)
    assert selected.pca_method_id == method
    assert selected.artifact("pc1-plus").path.is_file()
    target = tmp_path / "publication"
    with pytest.raises(ScientificReportError, match="different PCA"):
        write_publication_bundle(run, target, created_at=FIXED_TIME)
    assert not target.exists()
    assert not list(tmp_path.glob(".publication.tmp-*"))
    with pytest.raises(ScientificReportError, match="different PCA"):
        collect_scientific_atlas_report(run)
    with pytest.raises(ModernResultReviewError, match="different PCA"):
        review_reference_result(run)


def test_cartesian_publication_keeps_matching_endpoints_and_rechecks_source(tmp_path, monkeypatch):
    run = _completed_reference_run(tmp_path)
    bundle = write_reference_pca_bundle(run, method_id=CARTESIAN_REFERENCE_PCA_METHOD_ID)
    design = create_reference_pca_deformation_design(run, pca_bundle=bundle, components=1)
    _synthetic_shooting(design, run / DEFAULT_RESULT_DIRECTORY, monkeypatch)
    publication = write_publication_bundle(run, tmp_path / "publication", created_at=FIXED_TIME)
    keys = {item["source_key"] for item in publication.manifest["selection"]["copied_artifacts"]}
    assert {"pca-scores", "pca-mean-shape", "pc1-minus", "pc1-plus"} <= keys

    manifest = bundle / REFERENCE_PCA_MANIFEST
    manifest.write_bytes(manifest.read_bytes() + b"\n")
    with pytest.raises(PublicationBundleError, match="source evidence changed"):
        verify_publication_bundle(publication.directory)


def test_publication_bundle_packages_verified_open_artifacts(tmp_path: Path) -> None:
    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)

    artifact = write_publication_bundle(
        run,
        tmp_path / "publication",
        created_at=FIXED_TIME,
    )

    verified = verify_publication_bundle(artifact.directory)
    copied = verified.manifest["selection"]["copied_artifacts"]
    roles = {record["role"] for record in copied}
    keys = {record["source_key"] for record in copied}
    assert {"figures", "tables-and-evidence", "meshes"} <= roles
    assert {"estimated-template", "pca-scores", "pca-scree", "pca-score-plot"} <= keys
    assert not {"pca-mean-shape", "pc1-minus", "pc1-plus"} & keys
    assert not (artifact.directory / "reconstructions").exists()
    assert (artifact.directory / "scientific-report" / "scientific-report.html").is_file()
    assert (artifact.directory / PUBLICATION_INDEX).is_file()
    assert (artifact.directory / PUBLICATION_CAPTIONS).is_file()
    readme = (artifact.directory / PUBLICATION_README).read_text(encoding="utf-8")
    assert "check local paths" in readme
    assert "specimen identifiers" in readme
    assert "not synthesized from endpoint meshes" in readme


def test_publication_bundle_detects_tampering_and_verify_cli(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    artifact = write_publication_bundle(
        _reference_run_with_pca(tmp_path, created_at=FIXED_TIME),
        tmp_path / "publication",
        created_at=FIXED_TIME,
    )
    assert main(["publication-verify", str(artifact.directory)]) == 0
    assert "Publication bundle verified" in capsys.readouterr().out

    index = artifact.directory / PUBLICATION_INDEX
    index.write_bytes(index.read_bytes() + b"\n")
    with pytest.raises(PublicationBundleError, match="artifact changed"):
        verify_publication_bundle(artifact.directory)
