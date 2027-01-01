"""Conservative, recorded geometry checks for new pilot screening targets.

This is an approximation budget, not a fit/anatomical acceptance threshold or a
continuous Hausdorff certificate. Acceptance requires every vertex and face
centroid in both directions. Originals remain the fallback and final targets.
"""

from __future__ import annotations

import math

import numpy as np

VERSION = "screening-detail-v2"
_LEGACY_VERSION = "screening-detail-v1"
KERNEL_FRACTION = 0.01
_EARLY_CHECK_FACES = 100_000
_PROBES_PER_KIND = 2048
_FACE_BLOCK = 65_536
LIMITS = (
    "Discrete vertex/face-centroid distances and component counts; not a continuous "
    "surface bound, feature correspondence, anatomical approval or fit threshold."
)


def _surface(vertices, faces):
    v, f = np.asarray(vertices, dtype=float), np.asarray(faces)
    if (
        v.ndim != 2 or v.shape[1] != 3 or not len(v) or not np.isfinite(v).all()
        or f.ndim != 2 or f.shape[1] != 3 or not len(f)
        or not np.issubdtype(f.dtype, np.integer) or f.min() < 0 or f.max() >= len(v)
    ):
        raise ValueError("Screening detail needs finite triangular geometry")
    # Validate all faces even on the original-only route. Materialising
    # three gathered vertex tables at once can exceed the mesh itself.
    for start in range(0, len(f), _FACE_BLOCK):
        a, b, c = f[start:start + _FACE_BLOCK].T
        origin = v[a]
        area = np.linalg.norm(np.cross(v[b] - origin, v[c] - origin), axis=1)
        if not np.isfinite(area).all() or (area <= 0).any():
            raise ValueError("Screening detail needs nondegenerate triangles")
    return v, f


def _topology_issue(vertices, faces):
    """Check fit input constraints on reduced arrays before the distance pass."""
    used = np.zeros(len(vertices), dtype=bool)
    used[faces] = True
    if not used.all():
        return "unused_vertices"
    # A consistently oriented manifold uses each directed edge at most once.
    # With three or more faces at an edge, at least two share its direction.
    indices = faces.astype(np.int64, copy=False)
    directed = indices * len(vertices) + indices[:, [1, 2, 0]]
    if np.unique(directed).size != directed.size:
        return "nonmanifold_or_inconsistent_edges"
    # Oppositely wound coincident triangles can still pass the edge test.
    if len(np.unique(np.sort(faces, axis=1), axis=0)) != len(faces):
        return "duplicate_faces"
    return None


def component_count(faces):
    """Count face components connected through shared vertices, ignoring unused vertices."""
    parents = {}

    def find(a):
        parents.setdefault(a, a)
        while parents[a] != a:
            parents[a] = parents[parents[a]]
            a = parents[a]
        return a

    for a, b, c in faces:
        roots = [find(int(i)) for i in (a, b, c)]
        root = min(roots)
        for previous in roots:
            parents[previous] = root
    return len({find(a) for a in parents})


def _excess_distance(original, working, bound):
    """Return one failing member of the full probe set. Never qualify from a subset."""
    from diffeoforge.reference_fit_search import distances_to_surface

    vertices, faces = original
    if len(faces) < _EARLY_CHECK_FACES:
        return None
    vi, fi = (
        np.linspace(0, n - 1, num=min(n, _PROBES_PER_KIND), dtype=np.intp)
        for n in (len(vertices), len(faces))
    )
    probes = np.concatenate((vertices[vi], vertices[faces[fi]].mean(axis=1)))
    distances = distances_to_surface(probes, *working)
    i = int(distances.argmax())
    if distances[i] <= bound:
        return None
    return dict(
        kind="original_vertex" if i < len(vi) else "original_face_centroid",
        index=int(vi[i] if i < len(vi) else fi[i - len(vi)]),
        distance=float(distances[i]),
    )


def measure_detail(original, working):
    from diffeoforge.reference_fit_search import distances_to_surface

    av, af = _surface(*original)
    bv, bf = _surface(*working)
    directions = []
    for v, f, target_v, target_f in ((av, af, bv, bf), (bv, bf, av, af)):
        points = np.concatenate((v, v[f].mean(axis=1)))
        distances = distances_to_surface(points, target_v, target_f)
        directions.append(dict(
            probes=len(points), maximum=float(distances.max()),
            p99=float(np.quantile(distances, 0.99)),
        ))
    return dict(
        maximum=max(row["maximum"] for row in directions),
        directions=directions,
        original_components=component_count(af), working_components=component_count(bf),
    )


def _width(value):
    if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
        raise ValueError("Screening detail requires a positive finite attachment width")
    return float(value)


def prepare_target(
    vertices, faces, *, attachment_width, target_faces=20_000, allow_reduction=True
):
    """Try bounded resolutions from originals; never accept an unmeasured decimation."""
    from diffeoforge.mesh_filter_worker import run_mesh_filter

    original = _surface(vertices, faces)
    width = _width(attachment_width)
    bound = width * KERNEL_FRACTION
    if not bound > 0 or type(target_faces) is not int or target_faces < 1:
        raise ValueError("Invalid screening approximation budget")
    receipt = dict(
        version=VERSION, attachment_width=width, kernel_fraction=KERNEL_FRACTION,
        error_budget=bound, source_faces=len(original[1]), attempts=[], limits=LIMITS,
    )
    if allow_reduction is False:
        receipt.update(status="original", maximum=0.0, faces=len(original[1]))
        return *original, receipt
    if allow_reduction is not True:
        raise ValueError("Invalid screening reduction choice")
    last_faces = 0
    for budget in (target_faces, target_faces * 2, target_faces * 4):
        if len(original[1]) <= budget:
            break
        # A topology-constrained collapse can stop above its target. A budget
        # below that result does not request any more detail than just tested.
        if budget < last_faces:
            receipt.setdefault("skipped_face_budgets", []).append(budget)
            continue
        attempt = dict(requested_faces=budget)
        receipt["attempts"].append(attempt)
        try:
            result = run_mesh_filter(
                "decimate", vertices=original[0], faces=original[1], budget=np.array(budget)
            )
            working = _surface(result["vertices"], result["faces"])
            last_faces = len(working[1])
            if len(working[1]) >= len(original[1]):
                attempt.update(faces=len(working[1]), accepted=False, reason="no_reduction")
                break  # A larger budget cannot improve an already unreduced original.
            issue = _topology_issue(*working)
            if issue:
                attempt.update(faces=len(working[1]), accepted=False, reason=issue)
                continue
            failure = _excess_distance(original, working, bound)
            if failure is not None:
                attempt.update(faces=len(working[1]), accepted=False,
                               reason="distance_over_budget", failing_probe=failure)
                continue
            measured = measure_detail(original, working)
            attempt.update(faces=len(working[1]), **measured)
            accepted = (
                measured["maximum"] <= bound
                and measured["original_components"] == measured["working_components"]
            )
            attempt["accepted"] = accepted
            if accepted:
                receipt.update(status="qualified", maximum=measured["maximum"],
                               faces=len(working[1]))
                return *working, receipt
        except (RuntimeError, ValueError) as error:
            # Native filtering/measurement failure cannot license a lossy approximation.
            attempt.update(accepted=False, error=str(error))
            break
    receipt.update(status="original", maximum=0.0, faces=len(original[1]))
    return *original, receipt


def supports_width(receipt, attachment_width, *, new_search=False):
    """Reuse only a recorded checked approximation at a compatible matching scale."""
    bound = _width(attachment_width) * KERNEL_FRACTION
    if (
        not isinstance(receipt, dict) or receipt.get("version") not in (VERSION, _LEGACY_VERSION)
        or receipt.get("status") not in {"original", "qualified"}
        or receipt.get("kernel_fraction") != KERNEL_FRACTION
    ):
        return False
    # Preserve the declared geometry of existing searches. Rebuild legacy
    # reductions from originals when preparing a separate new search.
    if new_search and receipt["version"] != VERSION and receipt["status"] == "qualified":
        return False
    maximum = receipt.get("maximum")
    return (
        type(maximum) in (float, int) and math.isfinite(maximum) and 0 <= maximum <= bound
    )
