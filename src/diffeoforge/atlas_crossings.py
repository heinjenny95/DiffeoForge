"""Transverse self-crossings on the ordered material triangles of an atlas.

A crossing requires a positive-length segment in *both* relative interiors.
Edge/point touches, coplanar contacts and adjacency alone do not qualify.
Use closed boxes for candidate generation. Only reject pairs on reliable
plane signs. Resolve all remaining pairs exactly on the binary64 inputs.
"""

from __future__ import annotations

import hashlib
from fractions import Fraction

import numpy as np

from diffeoforge.atlas_surface_qc import _arrays
from diffeoforge.mesh_filter_worker import current_cancellation

VERSION = "atlas-transverse-crossings-v1"
_BATCH = 32_768
_PAIR_LIMIT = 500_000
_EXACT_LIMIT = 2_000_000


def check_cancelled():
    """Share the distance worker's cancellation with the parent-side geometry check."""
    cancelled = current_cancellation()
    if cancelled is not None and cancelled():
        raise InterruptedError("Atlas QC cancelled. Saved atlas files are unchanged.")


def _subtract(a, b):
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _normal(triangle):
    a, b, c = triangle
    return _cross(_subtract(b, a), _subtract(c, a))


def _side(triangle, normal, origin):
    x, y, z = normal
    a, b, c = origin
    return tuple(x * (i - a) + y * (j - b) + z * (k - c) for i, j, k in triangle)


def _interval(triangle, offsets, axis):
    # A strict straddle cuts the triangle at two endpoints. Project them
    # onto a nonconstant coordinate of the planes' intersection line.
    ends = [p[axis] for p, d in zip(triangle, offsets, strict=True) if d == 0]
    for i, j in ((0, 1), (1, 2), (2, 0)):
        a, b = offsets[i], offsets[j]
        if a * b < 0:
            ends.append(Fraction(a * triangle[j][axis] - b * triangle[i][axis], a - b))
    return min(ends), max(ends)


def _crosses(points):
    values = [float(v).as_integer_ratio() for v in points.flat]
    scale = max(q for _, q in values)
    ints = iter(n * (scale // q) for n, q in values)
    xyz = list(zip(ints, ints, ints, strict=True))
    a, b = xyz[:3], xyz[3:]
    n, m = _normal(a), _normal(b)
    da = _side(a, m, b[0])
    if not min(da) < 0 < max(da):
        return False
    db = _side(b, n, a[0])
    if not min(db) < 0 < max(db):
        return False
    axis = max(range(3), key=lambda k: abs(_cross(n, m)[k]))
    low, high = _interval(a, da, axis)
    start, stop = _interval(b, db, axis)
    return max(low, start) < min(high, stop)


def _boxes(triangles):
    # Morton order affects speed only. All culling uses original coordinates.
    lo, hi = triangles.min(axis=1), triangles.max(axis=1)
    centers = (lo + hi) / 2
    span = np.ptp(centers, axis=0)
    quantized = ((centers - centers.min(axis=0)) / np.where(span, span, 1) * 1023)
    morton = np.zeros(len(lo), dtype=np.uint32)
    for k, column in enumerate(quantized.astype(np.uint32).T):
        for bit in range(10):
            morton |= ((column >> bit) & 1) << (3 * bit + k)
    order = np.argsort(morton, kind="stable")
    lo, hi = lo[order].T.copy(), hi[order].T.copy()
    tree = [(lo, hi)]
    while lo.shape[1] > 1:
        check_cancelled()
        lo = np.minimum.reduceat(lo, np.arange(0, lo.shape[1], 2), axis=1)
        hi = np.maximum.reduceat(hi, np.arange(0, hi.shape[1], 2), axis=1)
        tree.append((lo, hi))
    return order, tree


def _candidate_pairs(triangles, progress):
    order, tree = _boxes(triangles)
    budget = max(1_000_000, len(order) * 500)
    stack = [(len(tree) - 1, np.array([0]), np.array([0]))]
    while stack:
        check_cancelled()
        depth, a, b = stack.pop()
        if progress is not None:
            progress()
        if depth == 0:
            different = a != b
            yield order[a[different]], order[b[different]]
            continue
        lo, hi = tree[depth - 1]
        left, right = a * 2, b * 2
        # The four children are unique. Retain the upper half of the tree.
        x = np.concatenate((left, left, left + 1, left + 1))
        y = np.concatenate((right, right + 1, right, right + 1))
        budget -= len(x)
        if budget < 0:
            raise ValueError("Too many overlapping boxes to verify atlas crossings")
        valid = (x <= y) & (y < lo.shape[1])
        i, j = x[valid], y[valid]
        keep = np.ones(len(i), dtype=bool)
        for low, high in zip(lo, hi, strict=True):
            keep &= (low[i] <= high[j]) & (low[j] <= high[i])
        i, j = i[keep], j[keep]
        for first in range(0, len(i), _BATCH):
            part = slice(first, first + _BATCH)
            stack.append((depth - 1, i[part], j[part]))


def _may_straddle(vertices, faces, i, j):
    # Conservative filter for orient3d. The determinant expansion has six
    # three-factor products of coordinate differences. 64 eps times the sum
    # of their magnitudes exceeds the rounding bound for this evaluation.
    # A shared indexed point has zero offset by construction. Uncertain
    # non-shared offsets must remain eligible on both sides.
    a, b, c = faces[i].T
    origin = vertices[a]
    x, y, z = (vertices[b] - origin).T
    u, v, w = (vertices[c] - origin).T
    nx, ny, nz = y*w - z*v, z*u - x*w, x*v - y*u
    sx, sy, sz = abs(y*w) + abs(z*v), abs(z*u) + abs(x*w), abs(x*v) + abs(y*u)
    pos = np.zeros(len(i), dtype=bool)
    neg = pos.copy()
    for k in faces[j].T:
        other = (k != a) & (k != b) & (k != c)
        dx, dy, dz = (vertices[k] - origin).T
        side = dx*nx + dy*ny + dz*nz
        tol = 64 * np.finfo(float).eps * (abs(dx)*sx + abs(dy)*sy + abs(dz)*sz)
        pos |= other & (side >= -tol)
        neg |= other & (side <= tol)
    return pos & neg


def _pairs(vertices, faces, progress=None):
    check_cancelled()
    if abs(vertices).max() > 1e90:
        raise ValueError("Coordinates too large to screen atlas crossings")
    # Use exact decisions for unusually small coordinates (including any
    # nonzero difference between distinct normal binary64 numbers near 1e-70).
    exact_only = np.any((vertices != 0) & (abs(vertices) < 1e-70))
    found = set()
    exact_count = 0
    for i, j in _candidate_pairs(vertices[faces], progress):
        if not len(i):
            continue
        if not exact_only:
            keep = _may_straddle(vertices, faces, i, j)
            i, j = i[keep], j[keep]
            keep = _may_straddle(vertices, faces, j, i)
            i, j = i[keep], j[keep]
        exact_count += len(i)
        if exact_count > _EXACT_LIMIT:
            raise ValueError("Too many ambiguous triangle pairs to verify atlas crossings")
        for index, (a, b) in enumerate(zip(i.tolist(), j.tolist(), strict=True)):
            if index % 1024 == 0:
                check_cancelled()
                if progress is not None:
                    progress()
            if _crosses(vertices[faces[[a, b]]]):
                found.add((min(a, b), max(a, b)))
                if len(found) > _PAIR_LIMIT:
                    raise ValueError("Too many crossings to retain complete atlas evidence")
    return found


def _digest(pairs):
    return hashlib.sha256(np.asarray(sorted(pairs), dtype="<i8").tobytes()).hexdigest()


class CrossingScreen:
    """Compare face-pair identities, even if the total crossing count stays unchanged."""

    def __init__(self, template, sha256, *, progress=None):
        vertices, self.faces = _arrays(template)
        self.n_points = len(vertices)
        self.template_sha256 = sha256
        self.pairs = _pairs(vertices, self.faces, progress)
        self.digest = _digest(self.pairs)

    def measure(self, reconstruction, sha256, *, progress=None):
        vertices, faces = _arrays(reconstruction)
        if len(vertices) != self.n_points or not np.array_equal(faces, self.faces):
            raise ValueError("Crossing comparison requires the estimated template connectivity")
        pairs = _pairs(vertices, faces, progress)
        added = pairs - self.pairs
        return {
            "version": VERSION,
            "estimated_template_sha256": self.template_sha256,
            "reconstruction_sha256": sha256,
            "template_pairs": len(self.pairs),
            "reconstruction_pairs": len(pairs),
            "additional_pairs": len(added),
            "resolved_pairs": len(self.pairs - pairs),
            "additional_faces": len({face for pair in added for face in pair}),
            "template_pairs_sha256": self.digest,
            "reconstruction_pairs_sha256": _digest(pairs),
            "additional_pair_examples_zero_based": [list(pair) for pair in sorted(added)[:8]],
        }
