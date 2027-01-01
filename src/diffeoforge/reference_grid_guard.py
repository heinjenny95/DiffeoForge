"""Domain check for isolated full-resolution Varifold grid qualification.

The packaged solver evaluates direct products. This run-local module lets a
separately qualified grid engine use that same product outside its domain.
The decision must depend on the input geometry, not optimizer call history.
Keep this file compatible with the Python 3.8 scientific runtime.
"""

import math

import numpy as np

MAX_FACES = 20_000_000
MAX_SITES = 16_000_000
SCALED_LIMIT = 2 ** 24


def bounds(points):
    """Use all vertices before allocating any grid or triangle descriptors."""
    points = np.asarray(points)
    if points.ndim != 2 or points.shape[1] != 3 or not points.size:
        raise ValueError("Invalid surface coordinates")
    lo, hi = points.min(axis=0), points.max(axis=0)
    if not (np.isfinite(lo).all() and np.isfinite(hi).all()):
        raise ValueError("Nonfinite surface coordinates")
    return lo, hi


def direct_reason(left, right, counts, width):
    """Conservative support for all centres and the entire residual grid."""
    if len(counts) != 2 or min(counts) < 1:
        raise ValueError("Missing surface triangles")
    if not math.isfinite(width) or width <= 0:
        raise ValueError("Invalid attachment kernel width")
    if max(counts) > MAX_FACES:
        return "triangle count exceeds the grid limit"
    factor = 4.0 / width
    if not math.isfinite(factor):
        return "grid scale is out of range"
    with np.errstate(over="ignore"):
        lo = np.minimum(left[0], right[0]).astype(np.float64) * factor
        hi = np.maximum(left[1], right[1]).astype(np.float64) * factor
    if np.any(lo <= -SCALED_LIMIT) or np.any(hi >= SCALED_LIMIT):
        return "scaled coordinates exceed the grid limit"
    # Allow for rounding when the centroid of three vertices sits on a
    # cell boundary. Use unbounded integer multiplication even for a
    # pathological box. Each occupied cell covers 40 sites in each axis.
    size = math.prod(
        40 + 4 * (math.floor(b / 4) - math.floor(a / 4) + 2)
        for a, b in zip(lo, hi)  # noqa: B905 - native Python 3.8
    )
    if size > MAX_SITES:
        return "combined surface extent exceeds the grid limit"
    return None


def guarded_varifold(direct, grid, notify):
    """Route complete pairs, with separate fixed-target terms for each method.

    Only geometric capacity is recoverable here. Programming errors, CUDA
    failures, invalid geometry and out-of-memory errors must remain visible.
    """
    entries = {}

    def distance(points, source, target, kernel):
        width = float(kernel.kernel_width)
        left = bounds(points.detach().numpy())
        slot = entries.get(id(target))
        if slot is None:
            slot = {"object": target, "bounds": bounds(target.points), "width": width}
        elif width != slot["width"]:
            raise ValueError("Attachment width changed during grid qualification")
        elif (target is not slot["object"]
              or slot["points"].dtype != target.points.dtype
              or slot["cells"].dtype != target.connectivity.dtype
              or not np.array_equal(slot["points"], target.points)
              or not np.array_equal(slot["cells"], target.connectivity)):
            raise ValueError("Fixed surface changed during grid qualification")
        reason = direct_reason(
            left, slot["bounds"], (len(source.connectivity), len(target.connectivity)), width,
        )

        def invoke(key, metric):
            previous = getattr(target, "_df_target", None)
            target._df_target = slot.get(key)
            try:
                result = metric(points, source, target, kernel)
                if not math.isfinite(float(result.detach())) or float(result.detach()) < 0:
                    raise FloatingPointError("Invalid Varifold result")
                entry = target._df_target
                # Both kernels already save immutable geometry in this record.
                # Reuse it instead of retaining a third full geometry copy.
                if entry is None or not math.isfinite(float(entry[-1])) or float(entry[-1]) <= 0:
                    raise FloatingPointError("Invalid fixed target norm")
                slot.update(points=entry[1], cells=entry[2])
                slot[key] = entry
                entries[id(target)] = slot
                return result
            except BaseException:
                target._df_target = previous
                raise

        if reason is None:
            result = invoke("grid", grid)
            if float(result.detach()) > 1.e-9 * float(target._df_target[-1]):
                notify(target, "grid", None)
                return result
            reason = "near-zero grid discrepancy"
        notify(target, "direct", reason)
        return invoke("direct", direct)

    return distance
