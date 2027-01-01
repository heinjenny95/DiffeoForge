"""Bounded Float64 closest-point queries on complete triangle meshes."""

import numpy as np

_MAX_PAIRS = 1 << 15


def _scale_exponent(*arrays):
    """Keep squared coordinate differences in range with room for sums."""
    # A power of two preserves the significands. Leave ordinary meshes
    # untouched, including their historical order of arithmetic.
    largest = max(max(abs(float(a.max())), abs(float(a.min())))
                  for a in arrays if a.size)
    if not np.isfinite(largest):
        raise ValueError("Nonfinite surface coordinates")
    if largest == 0:
        return 0
    exponent = int(np.frexp(largest)[1])
    # Leave as much dynamic range as possible for smaller triangles.
    return exponent - max(-450, min(450, exponent))


def _dot(left, right):
    return np.einsum("ij,ij->i", left, right)


def _triangle_squared(points, triangles):
    """Classify the nearest Voronoi region for each matched point and triangle."""
    a, b, c = triangles.transpose(1, 0, 2)
    ab, ac, bc = b - a, c - a, c - b
    ap, bp, cp = points - a, points - b, points - c
    # Condition the normal per face. A distant query or an unused
    # outlier vertex must not shrink a normal on an unrelated triangle.
    span = np.maximum(np.abs(ab), np.abs(ac)).max(axis=1)
    extreme = (span > 2.**120) | ((span > 0) & (span < 2.**-120))
    if extreme.any():
        if ((span > 0) & (span < 2.**-500)).any():
            raise FloatingPointError("Mixed triangle scales exceed squared-distance range")
        shift = np.where(extreme, -np.frexp(span)[1], 0)[:, None]
        normal = np.cross(np.ldexp(ab, shift), np.ldexp(ac, shift))
    else:
        normal = np.cross(ab, ac)
    area2 = _dot(normal, normal)
    # Begin with the vertex regions. A degenerate face contributes the union
    # of its nonempty closed edges, even when two vertices coincide.
    best = np.minimum(np.minimum(_dot(ap, ap), _dot(bp, bp)), _dot(cp, cp))
    interior = area2 > 0
    for edge, relative in ((ab, ap), (bc, bp), (-ac, cp)):
        # Signed subareas avoid subtracting the products of near-parallel
        # edge dot products in the normal equations of a skinny triangle.
        signed = _dot(np.cross(edge, relative), normal)
        interior &= signed >= 0
        along = _dot(relative, edge)
        length2 = _dot(edge, edge)
        region = (signed <= 0) & (along > 0) & (along < length2)
        fraction = along[region] / length2[region]
        residual = relative[region] - edge[region] * fraction[:, None]
        best[region] = np.minimum(best[region], _dot(residual, residual))
    height = _dot(normal[interior], ap[interior])
    # Divide before squaring only where the historical order can
    # overflow or round a nonzero squared height to zero.
    unstable = (np.abs(height) > 2.**500) | (np.abs(height) < 2.**-500)
    area = area2[interior]
    if unstable.any():
        height[unstable] /= np.sqrt(area[unstable])
        area[unstable] = 1.
    best[interior] = height * height / area
    return best


def _hierarchy(vertices, faces):
    """A linear bounding volume hierarchy with Morton-ordered leaves."""
    # The key orders leaves only. Never quantize vertices, bounds or queries.
    lows = np.empty((len(faces), 3), dtype=np.float64)
    highs = np.empty_like(lows)
    for i in range(0, len(faces), _MAX_PAIRS):
        block = slice(i, i + _MAX_PAIRS)
        corners = vertices[faces[block]]
        lows[block], highs[block] = corners.min(axis=1), corners.max(axis=1)
        del corners
    centers = (lows + highs) * 0.5
    scale = np.ptp(centers, axis=0)
    centers -= centers.min(axis=0)
    centers /= np.where(scale > 0, scale, 1)
    centers *= 1023
    bins = centers.astype(np.uint32)
    del centers
    code = np.zeros(len(faces), dtype=np.uint32)
    for axis in range(3):
        for bit in range(10):
            code |= ((bins[:, axis] >> bit) & 1) << (3 * bit + axis)
    del bins
    order = np.argsort(code, kind="stable")
    del code
    levels = [(lows[order], highs[order])]
    del lows, highs
    while len(levels[-1][0]) > 1:
        lower, upper = levels[-1]
        # Preserve a final unpaired leaf without gathering two full levels.
        lo, hi = lower[::2].copy(), upper[::2].copy()
        pairs = len(lower) // 2
        np.minimum(lo[:pairs], lower[1::2], out=lo[:pairs])
        np.maximum(hi[:pairs], upper[1::2], out=hi[:pairs])
        levels.append((lo, hi))
    return levels, faces[order]


def _lower_bound(points, bounds, nodes):
    lo, hi = bounds
    gap = np.maximum(0., np.maximum(lo[nodes] - points, points - hi[nodes]))
    return _dot(gap, gap)


def _batch(points, vertices, faces, levels):
    if len(faces) == 1:
        return _triangle_squared(points, np.broadcast_to(vertices[faces], (len(points), 3, 3)))

    # An actual triangle supplies a finite initial upper bound for each query.
    nodes = np.zeros(len(points), dtype=np.intp)
    for bounds in reversed(levels[:-1]):
        left = 2 * nodes
        right = np.minimum(left + 1, len(bounds[0]) - 1)
        pick = _lower_bound(points, bounds, right) < _lower_bound(points, bounds, left)
        nodes = np.where(pick, right, left)
    best = _triangle_squared(points, vertices[faces[nodes]])

    # A branch may be discarded only when its box is already farther than
    # the current candidate. Expand the bound slightly for rounding in the
    # three squared components. Split broad frontiers before expanding again.
    # Search hints only. These bounds never supply the returned distance.
    limit = best.copy()
    pending = [(len(levels) - 1, np.arange(len(points)), np.zeros(len(points), dtype=np.intp))]
    slack = 1 + 16 * np.finfo(np.float64).eps
    while pending:
        level, rows, cells = pending.pop()
        if level == 0:
            keep = cells != nodes[rows]
            index = rows[keep]
            values = _triangle_squared(points[index], vertices[faces[cells[keep]]])
            np.minimum.at(best, index, values)
            continue
        next_bounds = levels[level - 1]
        children = np.column_stack((2 * cells, 2 * cells + 1)).ravel()
        valid = children < len(next_bounds[0])
        children = children[valid]
        parents = np.repeat(rows, 2)[valid]
        lower = _lower_bound(points[parents], next_bounds, children)
        # A node at height h contains the leaf at index node * 2**h, even when
        # the last branch is incomplete. Any vertex of that leaf is a point on
        # the surface. Its distance tightens the search before reaching leaves
        # when several overlapping boxes gave a poor initial triangle.
        if level > 1:
            representative = faces[children << (level - 1), 0]
            delta = vertices[representative] - points[parents]
            np.minimum.at(limit, parents, _dot(delta, delta))
        keep = lower <= np.minimum(best[parents], limit[parents]) * slack
        children, parents = children[keep], parents[keep]
        for start in range(0, len(children), _MAX_PAIRS):
            subset = slice(start, start + _MAX_PAIRS)
            pending.append((level - 1, parents[subset], children[subset]))
    return best


def distances(points, vertices, faces):
    """Unsigned Euclidean distances with no radius cutoff or vertex substitution."""
    points = np.asarray(points, dtype=np.float64)
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces)
    if (points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all()
            or vertices.ndim != 2 or vertices.shape[1] != 3 or not np.isfinite(vertices).all()
            or faces.ndim != 2 or faces.shape[1] != 3 or not len(faces)
            or faces.dtype.kind not in "iu" or faces.min() < 0 or faces.max() >= len(vertices)):
        raise ValueError("Invalid point-to-surface query")
    with np.errstate(over="raise", under="raise", divide="raise", invalid="raise"):
        exponent = _scale_exponent(points, vertices)
        if exponent:
            points = np.ldexp(points, -exponent)
            vertices = np.ldexp(vertices, -exponent)
        levels, ordered = _hierarchy(vertices, faces)
        output = np.empty(len(points), dtype=np.float64)
        for start in range(0, len(points), _MAX_PAIRS):
            batch = slice(start, start + _MAX_PAIRS)
            output[batch] = _batch(points[batch], vertices, ordered, levels)
        result = np.sqrt(output)
        return np.ldexp(result, exponent) if exponent else result
