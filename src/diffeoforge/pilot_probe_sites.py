"""Local control sites for a matched pair of additional-control and motion probes."""

import numpy as np


def _surfaces(vertices, faces):
    v, f = np.asarray(vertices, float), np.asarray(faces)
    if (v.ndim != 2 or v.shape[1:] != (3,) or not np.isfinite(v).all()
            or f.ndim != 2 or f.shape[1:] != (3,) or not len(f)
            or f.dtype.kind not in "iu" or f.min() < 0 or f.max() >= len(v)):
        raise ValueError("Local controls need the complete source and target triangular surfaces")
    return v, f


def _sites(v, f, tv, tf, red, fixed, unresolved, joint, material, evaluation):
    """Use the same geometric patches as the objective, including bound reconstruction faces."""
    from diffeoforge.reconstruction_feedback import target_support
    from diffeoforge.reconstruction_material_lineage import from_evaluation
    from diffeoforge.regional_joint_surface import patches
    from diffeoforge.regional_material_patch import select
    from diffeoforge.regional_preservation import vertex_ids

    frame = v if material is None else np.asarray(material, float)
    if frame.shape != v.shape or not np.isfinite(frame).all():
        raise ValueError("Local controls need matching retained material coordinates")
    fixed_ids = vertex_ids(frame, f, list(fixed.values())) if fixed else []
    if joint:
        # Include settled regions in the assignment so their material is not
        # reassigned to a different missing projection.
        parts = patches(frame, f, tv, tf, list(red.values()), fixed_ids)
        paired = dict(zip(red, parts, strict=True))
    else:
        has_binding = any(red[key].get("reconstruction") for key in unresolved)
        lineage = from_evaluation(evaluation or {}) if has_binding else None
    result = {}
    for key in unresolved:
        if joint:
            src, dst, _ = paired[key]
        else:
            src, _ = select(v, f, tv, tf, [red[key]], fixed_ids, material_lineage=lineage)
            dst, _ = target_support(v, f, tv, tf, [red[key]], material_lineage=lineage)
        if not src.any() or not dst.any():
            raise ValueError("Missing source or target support for local controls at " + key)
        result[key] = np.vstack((v[np.unique(f[src])], tv[np.unique(tf[dst])]))
    return result


def _cells(vertices, origin, spacing):
    cells = np.floor((vertices - origin) / spacing)
    if not np.isfinite(cells).all() or np.max(np.abs(cells)) >= 2**52:
        raise ValueError("Local control grid cannot represent the declared movement scale")
    return np.unique(cells.astype(np.int64), axis=0)


def additions(source, source_faces, target, target_faces, red, fixed, unresolved,
              points, width, *, joint, material, evaluation, limit=2000):
    """Fill every unoccupied cell of every unresolved patch on one common grid."""
    from diffeoforge.pilot_adaptive_fit import WIDE_PROBES

    v, f = _surfaces(source, source_faces)
    tv, tf = _surfaces(target, target_faces)
    if not unresolved or len(points) >= limit:
        raise ValueError("No unresolved region or capacity for a larger control basis")
    sites = _sites(v, f, tv, tf, red, fixed, unresolved, joint, material, evaluation)
    origin = np.minimum(v.min(0), tv.min(0))
    # Aim for five cells per incoming movement width. With the narrower
    # movement kernel this still leaves 2.5 cells per width. If a patch is
    # already covered, try finer cells. If capacity binds, coarsen the entire
    # grid together so no patch is silently dropped to fit the budget.
    for fraction in (.2, .16, .125, .25, .3, .4, .5):
        spacing = width * fraction
        occupied = set(map(tuple, _cells(points, origin, spacing)))
        extra, counts = set(), {}
        for key, vertices in sites.items():
            cells = _cells(vertices, origin, spacing)
            if len(cells) > limit:
                break
            new = set(map(tuple, cells)) - occupied
            extra.update(new)
            if not new or len(points) + len(extra) > limit:
                break
            counts[key] = len(new)
        else:
            added = origin + (np.asarray(sorted(extra)) + .5) * spacing
            return added, spacing, dict(
                version=WIDE_PROBES, scope="unresolved_source_and_target_patches",
                spacing=spacing, spacing_over_width=fraction, limit=limit,
                added_sites=len(added), added_sites_by_mark_including_shared=counts,
            )
    raise ValueError(
        "No complete larger control grid covers every unresolved patch within the control limit"
    )
