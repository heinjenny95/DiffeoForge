"""Select presentation files from the default gallery for one reviewed PCA."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from diffeoforge.desktop.result_review import ModernResultReview
from diffeoforge.pca_media import MEDIA_VERSION, _media_source_directories, verify_media
from diffeoforge.reference_pca_deformations import RESULT_NAME


@dataclass(frozen=True)
class GalleryArtifact:
    path: Path
    bytes: int
    sha256: str


def default_gallery_directory(review: ModernResultReview) -> Path | None:
    """Mirror prepare_reference_media's cache key, never select by modification time."""
    if review.engine_route != "deformetrica_reference" or review.pca_pending:
        return None
    endpoints = [
        digest for path, digest in review.additional_manifest_bindings if path.name == RESULT_NAME
    ]
    if not endpoints:
        return None
    if len(endpoints) != 1:
        raise ValueError("Ambiguous PC shape results for this gallery")
    key = hashlib.sha256((review.bundle_manifest_sha256 + endpoints[0]).encode()).hexdigest()
    root = review.run_directory.parent.parent / "visualizations"
    return root / f"pca-{key[:20]}-v{MEDIA_VERSION}"


def _presentation_files() -> dict[str, str]:
    """Only final default plates, score plots and movies from the first three PCs."""
    axes = ("PC1", "PC2", "PC3")
    plots = {f"PCA-{a}-{b}": f"{a} vs {b} - mesh scores" for a, b in combinations(axes, 2)}
    for pc in axes:
        plots[f"{pc}-SD"] = f"{pc} - SD shapes"
        plots[f"{pc}-observed"] = f"{pc} - observed range"
        for side in ("minus", "plus"):
            for kind in ("displacement", "normal-displacement"):
                plots[f"{pc}-{side}-{kind}"] = f"{pc} - {side} 2 SD {kind.replace('-', ' ')}"
    return {
        f"PCA-Gallery/figures/{stem}.{ext}": f"Figures/{label}.{ext}"
        for stem, label in plots.items()
        for ext in ("png", "pdf")
    } | {
        f"PCA-Gallery/videos/{pc}-six-views.mp4": f"Movies/{pc} - six views.mp4"
        for pc in axes
    }


def gallery_files(review: ModernResultReview, media: Path) -> dict[str, GalleryArtifact]:
    """Return copy inputs bound to the exact run, reviewed cohort and PC shapes."""
    expected = default_gallery_directory(review)
    if expected is None or media != expected or media.resolve() != expected:
        raise ValueError("Expected this atlas's default PCA gallery")
    if not media.exists():
        return {}
    if any((media / name).is_symlink() for name in ("media.json", "media.sha256")):
        raise ValueError("Linked PCA gallery manifest")
    data = verify_media(media, source_run=review.run_directory)
    if data["version"] != MEDIA_VERSION or "view_source_sha256" in data:
        raise ValueError("Expected the current default PCA gallery")
    bundle, endpoints = _media_source_directories(data)
    if bundle != review.bundle_directory or endpoints / RESULT_NAME not in dict(
        review.additional_manifest_bindings
    ):
        raise ValueError("Gallery belongs to another PCA or PC shape result")
    for path, digest in (
        (review.workflow_manifest_path, review.workflow_manifest_sha256),
        (review.bundle_manifest_path, review.bundle_manifest_sha256),
        *review.additional_manifest_bindings,
    ):
        matches = [r["sha256"] for r in data["sources"] if Path(r["path"]) == path]
        if matches != [digest]:
            raise ValueError("Gallery sources differ from the reviewed atlas or PCA")

    names = _presentation_files()
    selection = {}
    for record in data["files"]:
        name = names.get(record["path"])
        if name is None:
            continue
        path = media / record["path"]
        if name in selection or path.resolve() != path or not path.is_file():
            raise ValueError("Duplicate or unsafe PCA gallery presentation file")
        selection[name] = GalleryArtifact(path, record["bytes"], record["sha256"])
    return selection
