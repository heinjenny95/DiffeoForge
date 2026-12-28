import json
from dataclasses import replace

import pytest

from diffeoforge import pca_media
from diffeoforge.desktop.result_review import ModernResultReview
from diffeoforge.desktop.results_gallery import default_gallery_directory, gallery_files
from diffeoforge.mesh import sha256_file


@pytest.fixture
def review(tmp_path):
    run = tmp_path.resolve() / "selected" / "runs" / "atlas"
    manifest = run / "manifest.json"
    pca = run / "analysis" / "cohort" / pca_media.REFERENCE_PCA_MANIFEST
    endpoints = run / "analysis" / "cohort-deformations-result" / pca_media.RESULT_NAME
    for path in (manifest, pca, endpoints):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(path.name.encode())
    return ModernResultReview(
        run_directory=run, bundle_directory=pca.parent, project_name="Example", created_at="",
        workflow_manifest_path=manifest, workflow_manifest_sha256=sha256_file(manifest),
        bundle_manifest_path=pca, bundle_manifest_sha256=sha256_file(pca),
        additional_manifest_bindings=((endpoints, sha256_file(endpoints)),),
        optimizer_converged=None, optimizer_termination_reason="limit",
        optimizer_cycles_completed=20, optimizer_max_cycles=20, overview=(), optimization=(),
        pca=(), quality=(), artifacts=(), scientific_boundaries=(),
        engine_route="deformetrica_reference",
    )


def _cache(review, *files):
    directory = default_gallery_directory(review)
    directory.mkdir(parents=True)
    records = []
    for relative in files:
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(relative.encode())
        records.append({**pca_media._record(path), "path": relative})
    data = {
        "version": pca_media.MEDIA_VERSION,
        "status": "complete",
        "source_run": str(review.run_directory),
        "sources": [
            pca_media._record(review.workflow_manifest_path),
            pca_media._record(review.bundle_manifest_path),
            pca_media._record(review.additional_manifest_bindings[0][0]),
        ],
        "files": records,
    }
    manifest = directory / "media.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    (directory / "media.sha256").write_text(sha256_file(manifest), encoding="ascii")
    return directory


def test_default_gallery_exports_only_final_plates_scores_and_movies(review):
    originals = {
        "Figures/PC1 - SD shapes.png": "PCA-Gallery/figures/PC1-SD.png",
        "Figures/PC1 - observed range.pdf": "PCA-Gallery/figures/PC1-observed.pdf",
        "Figures/PC2 - plus 2 SD displacement.pdf": "PCA-Gallery/figures/PC2-plus-displacement.pdf",
        "Figures/PC2 - minus 2 SD normal displacement.png":
            "PCA-Gallery/figures/PC2-minus-normal-displacement.png",
        "Figures/PC1 vs PC3 - mesh scores.png": "PCA-Gallery/figures/PCA-PC1-PC3.png",
        "Movies/PC3 - six views.mp4": "PCA-Gallery/videos/PC3-six-views.mp4",
    }
    directory = _cache(
        review, *originals.values(), "PCA-Gallery/figures/unrelated.png",
        "PCA-Gallery/thumbnails/1.png", "coverage/PC1-SD.png", "PCA-Gallery.zip",
        "PCA-Gallery/figures/PC1-SD.exe", "PCA-Gallery/index.html",
    )
    assert directory == pca_media.prepare_reference_media(
        review.run_directory, review.run_directory.parent.parent,
        bundle_directory=review.bundle_directory,
        deformation_directory=review.additional_manifest_bindings[0][0].parent,
    )
    artifacts = gallery_files(review, directory)
    assert artifacts.keys() == originals.keys()
    for name, source in originals.items():
        item = artifacts[name]
        assert item.path == directory / source
        assert item.sha256 == sha256_file(item.path)
        assert item.bytes == len(source.encode())


def test_no_guessing_from_nearby_galleries(review):
    assert default_gallery_directory(replace(review, additional_manifest_bindings=())) is None
    assert default_gallery_directory(replace(review, pca_pending=True)) is None
    assert gallery_files(review, default_gallery_directory(review)) == {}
    directory = _cache(review, "PCA-Gallery/index.html")
    assert gallery_files(review, directory) == {}
    with pytest.raises(ValueError, match="default PCA gallery"):
        gallery_files(review, directory.with_name("view-custom"))


@pytest.mark.parametrize("source", ["run", "pca", "shapes"])
def test_gallery_rejects_replaced_sources_even_with_fresh_media_hashes(review, source):
    files = {
        "run": review.workflow_manifest_path,
        "pca": review.bundle_manifest_path,
        "shapes": review.additional_manifest_bindings[0][0],
    }
    files[source].write_bytes(b"other snapshot")
    directory = _cache(review, "PCA-Gallery/figures/PC1-SD.png")
    with pytest.raises(ValueError, match="differ from the reviewed"):
        gallery_files(review, directory)


def test_tampered_presentation_input_fails_verification(review):
    relative = "PCA-Gallery/videos/PC2-six-views.mp4"
    directory = _cache(review, relative)
    (directory / relative).write_bytes(b"changed")
    with pytest.raises(ValueError, match="verified bytes"):
        gallery_files(review, directory)


def test_duplicate_figure_is_not_silently_overwritten(review):
    relative = "PCA-Gallery/figures/PC2-SD.png"
    directory = _cache(review, relative, relative)
    with pytest.raises(ValueError, match="Duplicate"):
        gallery_files(review, directory)
