"""Disposable per-content inspection evidence; project approvals are never shared."""

import hashlib
import logging
import math
from dataclasses import replace

from diffeoforge.analysis.mesh_scaling import MESH_SCALE_VERSION, MeshScaleMetrics
from diffeoforge.mesh_quality import MeshQualityResult
from diffeoforge.project_checkpoint import CheckpointUnavailable, load_checkpoint, save_checkpoint
from diffeoforge.surface_io import STL_READER_VERSION, SurfaceMeshMetadata

INSPECTION_VERSION = f"surface-{MESH_SCALE_VERSION}"
_VTK_RULES = "ordered-triangles-v1"
LOG = logging.getLogger(__name__)


def key(path, digest):
    from diffeoforge.mesh_quality import QUALITY_DEFINITIONS_VERSION

    suffix = path.suffix.lower()
    rules = f":{_VTK_RULES}" if suffix == ".vtk" else ""
    if suffix == ".stl":
        rules = f":{STL_READER_VERSION}"
    return (
        INSPECTION_VERSION
        + "-"
        + hashlib.sha256(
            f"{digest}:{suffix}:{QUALITY_DEFINITIONS_VERSION}{rules}".encode()
        ).hexdigest()
    )


def _vtk_header(path, meta):
    """Check cached scalar evidence against the same header reader used on a miss."""
    from diffeoforge.mesh import _VTKReader

    with path.open("rb") as stream:
        reader = _VTKReader(stream, path)
        reader.point_header()
    if (reader.point_count != meta.points or not isinstance(meta.encoding, str)
            or reader.encoding != meta.encoding.upper()):
        raise ValueError("Saved VTK header differs from the mesh")
    return reader


def read(path, digest, roots):
    """Fresh caller hash plus typed, finite evidence; names/paths grant no trust."""
    for root in roots:
        if root is None:
            continue
        try:
            row = load_checkpoint(root, key(path, digest))
            if (
                not isinstance(row, tuple)
                or len(row) != 3
                or not isinstance(row[0], SurfaceMeshMetadata)
                or not isinstance(row[1], MeshQualityResult)
                or not isinstance(row[2], MeshScaleMetrics)
            ):
                continue
            meta, quality, scale = row
            if (
                meta.sha256 != digest
                or meta.bytes != path.stat().st_size
                or meta.points != quality.points
                or meta.triangles != quality.triangles
                or meta.points < 3
                or meta.triangles < 1
                or not math.isfinite(meta.bounding_box_diagonal)
                or meta.bounding_box_diagonal <= 0
                or len(meta.bounds) != 6
                or not all(math.isfinite(v) for v in meta.bounds)
            ):
                continue
            if path.suffix.lower() == ".vtk":
                if meta.source_format != "legacy_vtk":
                    continue
                _vtk_header(path, meta)
            LOG.info("Mesh inspection reused: %s · content %s", path, digest)
            return replace(meta, path=str(path)), quality, scale
        except (CheckpointUnavailable, OSError, ValueError, TypeError):
            continue
    LOG.info("Mesh inspection cache miss: %s · content %s · rules %s", path, digest,
             INSPECTION_VERSION)
    return None


def write(path, digest, row, roots):
    for root in roots:
        if root is None:
            continue
        try:
            save_checkpoint(root, key(path, digest), row)
        except (OSError, ValueError):
            pass  # Unwritable cache never changes the source inspection result.


def vtk_key(digest, *, legacy=False):
    """Keep the scalar schema while invalidating older connectivity checks."""
    from diffeoforge.mesh_quality import QUALITY_DEFINITIONS_VERSION

    rules = "" if legacy else f":{_VTK_RULES}"
    content = f"{digest}:{QUALITY_DEFINITIONS_VERSION}{rules}".encode()
    return "vtk-1-" + hashlib.sha256(content).hexdigest()


def vtk_check(path, digest, roots, *, require_current=False):
    """Only advisory topology hints can reuse counts from older readers."""
    from diffeoforge.mesh import MeshMetadata

    name = vtk_key(digest)
    for root in roots:
        if root is None:
            continue
        try:
            try:
                row = load_checkpoint(root, name)
            except CheckpointUnavailable:
                if require_current:
                    continue
                row = load_checkpoint(root, vtk_key(digest, legacy=True))
            if (
                isinstance(row, tuple)
                and len(row) == 2
                and isinstance(row[0], MeshMetadata)
                and isinstance(row[1], MeshQualityResult)
                and row[0].sha256 == digest
                and row[0].bytes == path.stat().st_size
                and row[0].triangular
                and row[0].points == row[1].points
                and row[0].cells == row[1].triangles
            ):
                if require_current and _vtk_header(path, row[0]).version != row[0].vtk_version:
                    continue
                return replace(row[0], path=str(path)), row[1]
        except (CheckpointUnavailable, OSError, ValueError, TypeError):
            continue
    return None


def surface_vtk_metadata(path, meta):
    """Reconstruct the native reader's scalar header for a checked VTK surface."""
    from diffeoforge.mesh import MeshMetadata

    if (meta.source_format != "legacy_vtk" or meta.encoding not in ("ascii", "binary")
            or path.suffix.lower() != ".vtk"):
        raise ValueError("Expected a VTK surface inspection")
    header = _vtk_header(path, meta)
    return MeshMetadata(
        path=str(path), bytes=meta.bytes, sha256=meta.sha256,
        vtk_version=header.version, encoding=header.encoding,
        dataset_type="POLYDATA", points=meta.points, cells=meta.triangles,
        triangular=True, bounds=meta.bounds, bounding_box_extents=meta.bounding_box_extents,
        bounding_box_diagonal=meta.bounding_box_diagonal,
    )


def current_vtk_check(path, digest, roots):
    """Reuse either current inspection format, never the older connectivity rules."""
    checked = vtk_check(path, digest, roots, require_current=True)
    if checked is not None:
        return checked
    surface = read(path, digest, roots)
    if surface is None:
        return None
    try:
        return surface_vtk_metadata(path, surface[0]), surface[1]
    except (OSError, ValueError):
        return None


def prime_vtk(paths, roots):
    """Prime the bounded scalar metadata cache from fresh content-bound evidence."""
    from diffeoforge import mesh

    for path in paths:
        digest = mesh.sha256_file(path)
        row = current_vtk_check(path, digest, roots)
        if row is None:
            continue
        with mesh._METADATA_LOCK:
            mesh._METADATA_CACHE[digest] = row[0]
            while len(mesh._METADATA_CACHE) > 256:
                mesh._METADATA_CACHE.popitem(last=False)


def desktop_locations():
    """Bounded migration from existing user-selected projects, without opening runs."""
    from diffeoforge.desktop.recent_projects import default_store_path, load_recent_projects

    shared = default_store_path().parent / "cache" / "mesh-inspections"
    return shared, tuple(r.project_directory for r in load_recent_projects())
