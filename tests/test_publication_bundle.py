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
