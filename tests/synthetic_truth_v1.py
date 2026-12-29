"""Constructed Float64 data for docs/SYNTHETIC_GROUND_TRUTH.md. No package imports."""

import math

import numpy as np

GRIDS = (17, 33, 65, 129)
WIDTH = 1.0
ROTATION = np.array([[0.6, -0.8, 0.0], [0.8, 0.6, 0.0], [0.0, 0.0, 1.0]])
OFFSET = np.array([0.75, -0.375, 0.125])


def octahedron(refinements=0):
    """Subdivide coplanarly, sharing each new edge midpoint between adjacent faces."""
    vertices = [*np.eye(3), *-np.eye(3)]
    rim = [0, 1, 3, 4]
    faces = [(a, b, 2) for a, b in zip(rim, rim[1:] + rim[:1], strict=True)]
    faces += [(b, a, 5) for a, b, _ in faces]
    for _ in range(refinements):
        midpoint = {}
        refined = []
        for i, j, k in faces:
            for a, b in [(i, j), (j, k), (k, i)]:
                if (a, b) not in midpoint:
                    midpoint[a, b] = midpoint[b, a] = len(vertices)
                    vertices.append((vertices[a] + vertices[b]) / 2)
            u, v, w = midpoint[i, j], midpoint[j, k], midpoint[k, i]
            refined.extend([(i, u, w), (u, j, v), (w, v, k), (u, v, w)])
        faces = refined
    return np.array(vertices), np.array(faces, dtype=np.int64)


def surface_pairs():
    points, faces = base = octahedron()
    tip = points.copy()
    tip[2] += [0.25, 0.0, 0.5]
    fine, triangles = octahedron(2)
    square = np.array([[0., 0, 1], [1., 0, 1], [1., 1, 1], [0., 1, 1]])
    split = np.array([[0, 1, 2], [0, 2, 3]])
    return {
        "identical": (base, base),
        "remeshed": (base, (fine, triangles)),
        "translated": (base, (points + OFFSET, faces)),
        "rotated": (base, (points @ ROTATION, faces)),
        "scaled": (base, (1.25 * points, faces)),
        "local_tip": (base, (tip, faces)),
        "anisotropic": (base, (points * [4, 0.25, 0.5], faces)),
        "tiny_shift": ((square, split), (square + [0., 0., 2**-30], split)),
    }


def fields(*, tied=False):
    """Two controls and three exact metric modes with known centered scores."""
    controls = np.array([[-0.5, 0., 0.], [0.5, 0., 0.]])
    rho = math.exp(-1)
    modes = np.zeros((3, 2, 3))
    modes[0, :, 0] = 1 / math.sqrt(2 * (1 + rho))
    modes[1, :, 0] = np.array([1., -1.]) / math.sqrt(2 * (1 - rho))
    modes[2, 0, 1] = 1
    contrasts = np.array([
        [-7, -5, -3, -1, 1, 3, 5, 7],
        [7, 1, -3, -5, -5, -3, 1, 7],
        [-7, 5, 7, 3, -3, -7, -5, 7],
    ])
    scale = np.array([3, 3 if tied else 1.5, 0.5]) / 64
    scores = contrasts.T * scale
    eigenvalues = np.array([168, 168, 264]) * scale**2 / 7
    mean = np.array([[0.125, -0.25, 0.5], [-0.125, 0.0, -0.25]])
    momenta = mean + np.einsum("ni,ijk->njk", scores, modes)
    return controls, momenta, scores, eigenvalues, modes


def trajectories():
    """Tuples of initial controls, momenta and vertices for endpoint comparisons."""
    q = np.zeros((1, 3))
    ring = np.array([[0., 0., 0.], [0.5, 0.5, 0.], [0.5, 0., 0.5], [0.5, -0.5, 0.]])
    x, _ = surface_pairs()["local_tip"][1]
    return {
        "stationary": (q, np.zeros_like(q), ring),
        "ring": (q, np.array([[0.5, 0., 0.]]), ring),
        "coupled": (
            np.array([[-0.5, 0., 0.], [0.5, 0.25, 0.]]),
            np.array([[0.31, 0.25, 0.1], [0.02, -0.1, -0.27]]),
            x,
        ),
    }
