"""Version selection for the atlas screen, independent of calibration or PCA settings."""

from __future__ import annotations

import json
from pathlib import Path

from diffeoforge.atlas_crossings import VERSION as CROSSINGS
from diffeoforge.atlas_surface_qc import LEGACY_VERSION, VERSION, definition
from diffeoforge.desktop.result_review import ModernResultReviewError

WORKFLOW = "registration-qc-pca-workflow.json"
SURFACE_LABEL = "Point-to-surface P95 (coordinate units)"
VERTEX_LABEL = "nearest-vertex p95 (proxy)"
SURFACE_COLUMNS = (
    "target_to_reconstruction_p95", "reconstruction_to_target_p95", "target_diagonal",
    "p95_percent",
)
CROSSING_COLUMNS = (
    "template_pairs", "reconstruction_pairs", "additional_pairs", "additional_faces",
)


def metric_definition(review):
    """Describe historical values without changing their original release bindings."""
    if review.registration_qc_definition is not None:
        return review.registration_qc_definition
    if review.engine_route == "deformetrica_reference":
        return {
            "version": "nearest-vertex-v1",
            "method": "nearest-vertex",
            "sampling": "At most 5,000 evenly indexed vertices per surface, including endpoints.",
            "distance": "Euclidean distance to the nearest selected opposing vertex.",
            "aggregation": "Linear 95th percentile of pooled distances in both directions.",
            "normalization": "None. Absolute mesh coordinate units.",
        }
    return None


def _record(path: Path):
    if path.is_symlink() or not path.is_file():
        raise ModernResultReviewError(f"Invalid atlas QC record: {path.name}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            return payload
    except (OSError, ValueError) as error:
        raise ModernResultReviewError(f"Unreadable atlas QC record: {path.name}") from error
    raise ModernResultReviewError(f"Invalid atlas QC record: {path.name}")


def uses_surface_qc(run: Path, *, default: bool = True) -> bool:
    return surface_version(run, default=VERSION if default else None) is not None


def surface_version(run: Path, *, default: str | None = VERSION) -> str | None:
    return surface_protocol(run, default=default)[0]


def surface_protocol(
    run: Path, *, default: str | None = VERSION, new_screen: bool = True,
) -> tuple[str | None, str | None]:
    """Only unscreened cohorts default to the new protocol.

    Earlier workflows have no metric identifier. A draft can also predate
    creation of the QC/PCA workflow marker. Never infer a new method from a
    missing tag, an unreadable record, a PCA version or the installed app.
    """
    folder = run / "reviews"
    methods = set()
    marker = folder / WORKFLOW
    if marker.is_symlink() or marker.exists():
        payload = _record(marker)
        if payload.get("version") == 1 and "distance_definition" not in payload:
            methods.add((None, None))
        elif (payload.get("version") == 3 and payload.get("registration_geometry") == CROSSINGS
              and payload.get("distance_definition") == definition()):
            methods.add((VERSION, CROSSINGS))
        elif payload.get("version") == 2 and payload.get("distance_definition") == definition():
            methods.add((VERSION, None))
        elif (payload.get("version") == 2
              and payload.get("distance_definition") == definition(LEGACY_VERSION)):
            methods.add((LEGACY_VERSION, None))
        else:
            raise ModernResultReviewError("Unsupported saved atlas QC distance definition.")
        if payload.get("version") != 3 and "registration_geometry" in payload:
            raise ModernResultReviewError("Unsupported saved atlas QC geometry definition.")
    records = [folder / name for name in (
        "registration-qc-draft.json", "registration-qc-finalized.json",
        "registration-results-release.json",
    )]
    if not any(p.exists() or p.is_symlink() for p in records):
        records.extend(folder.glob("registration-qc-review-*.json"))
    for path in records:
        if not path.exists() and not path.is_symlink():
            continue
        payload = _record(path)
        source = payload.get("source")
        if not isinstance(source, dict):
            raise ModernResultReviewError("Unsupported saved atlas QC source.")
        version = source.get("registration_metric")
        if "registration_metric" in source and version not in (LEGACY_VERSION, VERSION):
            raise ModernResultReviewError("Unsupported saved atlas QC source.")
        if "distance_definition" in payload:
            saved = payload["distance_definition"]
            if ((version and saved != definition(version)) or
                    (not version and (not isinstance(saved, dict)
                                      or saved.get("version") != "nearest-vertex-v1"))):
                raise ModernResultReviewError("Saved atlas QC distance definition changed.")
        geometry = source.get("registration_geometry")
        if "registration_geometry" in source and (version != VERSION or geometry != CROSSINGS):
            raise ModernResultReviewError("Unsupported saved atlas QC geometry definition.")
        methods.add((version, geometry))
    if len(methods) > 1:
        raise ModernResultReviewError("Conflicting saved atlas QC methods. Check the review.")
    return methods.pop() if methods else (
        default, CROSSINGS if default == VERSION and new_screen else None,
    )


def measurement_text(item):
    """Additional per-specimen measurements for the visual review."""
    if not item.surface_qc:
        return ""
    evidence = item.surface_qc
    geometry = evidence.get("crossings")
    extra = ""
    if geometry is not None:
        extra = (
            f"Crossing triangle pairs · estimated template {geometry['template_pairs']:,} · "
            f"fit {geometry['reconstruction_pairs']:,} · new {geometry['additional_pairs']:,}\n"
        )
    return (
        f"Point-to-surface P95 {item.residual_p95:.6g} "
        f"({evidence['p95_percent']:.4g}% of target diagonal)\n"
        f"Original → fit {evidence['target_to_reconstruction_p95']:.6g} · "
        f"Fit → original {evidence['reconstruction_to_target_p95']:.6g}\n"
        f"{extra}"
    )
