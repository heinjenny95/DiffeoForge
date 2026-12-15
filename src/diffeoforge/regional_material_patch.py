"""Geometric movable-material proposals; never anatomical correspondences."""

import heapq

import numpy as np

from diffeoforge.mesh_filter_worker import current_cancellation


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError("Surface checks cancelled; saved fit retained")


def _all_incident_neighbors(faces, free, cancelled):
    """Keep every pair on a nonmanifold edge in the original insertion order."""
    adjacency = [[] for _ in faces]
    edges = {}
    for index, i in enumerate(free):
        if index % 1024 == 0:
            _check_cancelled(cancelled)
        a, b, c = faces[i]
        for x, y in ((a, b), (b, c), (c, a)):
            key = (int(min(x, y)), int(max(x, y)))
            for other in edges.get(key, ()):
                adjacency[i].append(other)
                adjacency[other].append(int(i))
            edges.setdefault(key, []).append(int(i))
    return adjacency.__getitem__


def _paired_face_rows(faces, free, cancelled):
    """Return each shared edge in insertion order, or None for a nonmanifold edge."""
    _check_cancelled(cancelled)
    triangles = faces[free]
    end = triangles[:, [1, 2, 0]]
    lo = np.minimum(triangles, end).ravel()
    hi = np.maximum(triangles, end).ravel()
    del triangles, end
    # Stable sorting preserves the original face/edge order within each key.
    # Keep both vertex IDs separate so high indices cannot collide by overflow.
    order = np.lexsort((hi, lo))
    _check_cancelled(cancelled)
    a, b = order[:-1], order[1:]
    paired = (lo[a] == lo[b]) & (hi[a] == hi[b])
    del lo, hi
    if (paired[:-1] & paired[1:]).any():
        return None

    # The original loop appends both neighbors on visiting the *second* edge.
    # Restore that chronological order before grouping rows by source face.
    insertion = np.argsort(b[paired], kind="stable")
    first = free[a[paired][insertion] // 3]
    second = free[b[paired][insertion] // 3]
    return np.column_stack((second, first))


def _free_neighbors(faces, free, cancelled):
    """Index edge neighbors in compact rows without changing the patch traversal."""
    rows = _paired_face_rows(faces, free, cancelled)
    if rows is None:
        return _all_incident_neighbors(faces, free, cancelled)
    source = rows.ravel()
    adjacent = rows[:, ::-1].ravel()[np.argsort(source, kind="stable")]
    offsets = np.concatenate(([0], np.bincount(source, minlength=len(faces)).cumsum()))
    _check_cancelled(cancelled)

    def neighbors(i):
        return adjacent[offsets[i]:offsets[i + 1]].tolist()

    return neighbors


def select(vertices, faces, target_vertices, target_faces, regions, fixed_ids=(), *,
           infer=True, extend_partial=False, target_masks=None, material_lineage=None,
           excluded_faces=None):
    """Exclude every fixed-incident face, including in absent-feature fallbacks.

    An absent feature gets one connected free patch, grown by edge distance until
    it covers the marked target area. A coordinate brush around the nearest face
    can otherwise consume a nearby retained tooth and unrelated surface parts.
    New protected-capture plans can also grow an insufficient nonempty brush.
    Explicit Retain overlap and legacy/default selection keep their old scope.
    """
    from diffeoforge.regional_fit import mask

    cancelled = current_cancellation()
    _check_cancelled(cancelled)
    v, f = np.asarray(vertices, float), np.asarray(faces, int)
    tv, tf = np.asarray(target_vertices, float), np.asarray(target_faces, int)
    centres, target_centres = v[f].mean(1), tv[tf].mean(1)
    blocked = np.isin(f, fixed_ids).any(1)
    if excluded_faces is not None:
        blocked |= excluded_faces
    selected = np.zeros(len(f), bool)
    proposals = []
    neighbors = None
    triangles = v[f]
    areas = np.linalg.norm(np.cross(triangles[:, 1]-triangles[:, 0],
                                    triangles[:, 2]-triangles[:, 0]), axis=1)*.5
    for index, region in enumerate(regions):
        _check_cancelled(cancelled)
        target_selected = (mask(target_centres, [region]) if target_masks is None
                           else np.asarray(target_masks[index], bool))
        reconstruction = region.get("reconstruction")
        if not target_selected.any() and not reconstruction:
            raise ValueError('The marked original area contains no face centres; enlarge it')
        if reconstruction:
            from diffeoforge.reconstruction_feedback import material_mask

            chosen = material_mask(v, f, [region], lineage=material_lineage)
            if (chosen & blocked).any():
                raise ValueError('The marked reconstruction material overlaps a Retain area. '
                                 'Separate the correction and Retain areas.')
            selected |= chosen
            proposals.append(dict(region=index, source_faces=np.flatnonzero(chosen).tolist(),
                method='inspected-reconstruction-material-v1',
                reconstruction_sha256=reconstruction['sha256'],
                biological_correspondence_claim=False))
            continue
        brush = mask(centres, [region])
        if not infer and (brush & blocked).any():
            raise ValueError('Shape-preservation guides overlap a Retain area. '
                             'Separate the areas or use local shape matching.')
        chosen = brush & ~blocked
        initial_area = float(areas[chosen].sum())
        target_area = None
        partial = False
        if extend_partial and infer and chosen.any() and not (brush & blocked).any():
            target_triangles = tv[tf[target_selected]]
            target_area = float(np.linalg.norm(np.cross(
                target_triangles[:, 1]-target_triangles[:, 0],
                target_triangles[:, 2]-target_triangles[:, 0]), axis=1).sum()*.5)
            partial = initial_area + target_area*1e-12 < target_area
        if not chosen.any() or partial:
            if not infer:
                raise ValueError('The marked source has no movable surface outside Retain areas. '
                                 'Review the areas or use local shape matching.')
            free = np.flatnonzero(~blocked & (areas > 0))
            if not len(free):
                raise ValueError('No movable source surface remains outside Retain areas. '
                                 'Review the problem and Retain areas.')
            if target_area is None:
                target_triangles = tv[tf[target_selected]]
                target_area = float(np.linalg.norm(np.cross(
                    target_triangles[:, 1]-target_triangles[:, 0],
                    target_triangles[:, 2]-target_triangles[:, 0]), axis=1).sum()*.5)
            if partial:
                seeds = np.flatnonzero(chosen).tolist()
            else:
                centre = target_centres[target_selected].mean(0)
                seeds = [int(free[np.argmin(np.linalg.norm(centres[free]-centre, axis=1))])]
            if neighbors is None:
                neighbors = _free_neighbors(f, free, cancelled)
            queue = [(0., i) for i in seeds]
            heapq.heapify(queue)
            lengths, visited, area = dict.fromkeys(seeds, 0.), set(), initial_area
            while queue and area < target_area:
                if len(visited) % 256 == 0:
                    _check_cancelled(cancelled)
                distance, i = heapq.heappop(queue)
                if i in visited or distance != lengths[i]:
                    continue
                visited.add(i)
                if not chosen[i]:
                    chosen[i] = True
                    area += float(areas[i])
                for other in neighbors(i):
                    length = distance+float(np.linalg.norm(centres[other]-centres[i]))
                    if other not in visited and length < lengths.get(other, np.inf):
                        lengths[other] = length
                        heapq.heappush(queue, (length, other))
            if area+target_area*1e-12 < target_area:
                raise ValueError('The nearest free source patch is too small for this mark. '
                                 'Review the problem and Retain areas; '
                                 'no retained part was selected.')
            proposals.append(dict(region=index, source_faces=np.flatnonzero(chosen).tolist(),
                source_patch_area=area, target_patch_area=target_area,
                biological_correspondence_claim=False))
            if partial:
                proposals[-1].update(partial_brush_extended=True,
                    initial_brush_area=initial_area, method='partial-brush-geodesic-area-v1')
        selected |= chosen
    assert not blocked[selected].any()
    return selected, proposals
