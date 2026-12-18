"""Vectorized connectivity with the original face/edge/child order and winding."""
import numpy as np


def _indices(values, columns, vertex_count):
    """Check original integer bounds before converting or computing scalar keys."""
    if (values.ndim != 2 or values.shape[1] != columns or values.dtype.kind not in "iu"
            or (values.size and (int(values.min()) < 0 or int(values.max()) >= vertex_count))):
        raise ValueError("Invalid original-source connectivity")
    return np.asarray(values, dtype=np.int64)


def children(faces, edges, vertex_count):
    # Unique sorted (lo, hi) edges have the same order as these integer keys.
    # The declared material budget is much smaller than this overflow bound.
    if isinstance(vertex_count, bool) or not isinstance(vertex_count, (int, np.integer)):
        raise ValueError("Invalid original-source vertex count")
    vertex_count = int(vertex_count)
    if vertex_count <= 0:
        raise ValueError("Invalid original-source vertex count")
    if vertex_count**2 > np.iinfo(np.int64).max:
        raise ValueError("Original-source edge indices exceed the integer range")
    faces = _indices(faces, 3, vertex_count)
    edges = _indices(edges, 2, vertex_count)
    keys = edges[:, 0] * vertex_count + edges[:, 1]
    if np.any(edges[:, 0] >= edges[:, 1]) or np.any(keys[1:] <= keys[:-1]):
        raise ValueError("Invalid or incomplete reconstruction material ancestry")
    ends = np.roll(faces, -1, axis=1)
    all_keys = np.minimum(faces, ends) * vertex_count + np.maximum(faces, ends)
    positions = np.searchsorted(keys, all_keys)
    found = positions < len(keys)
    found[found] &= keys[positions[found]] == all_keys[found]
    # Each declared split must match a real parent edge. Reuse the exact
    # matches for child connectivity, including edges shared by several faces.
    used = np.zeros(len(keys), dtype=bool)
    used[positions[found]] = True
    if not used.all():
        raise ValueError("A reconstruction material split edge is not in its parent grid")
    del ends, all_keys, keys, used
    mids = np.where(found, positions + vertex_count, -1)
    counts = found.sum(axis=1)
    sizes = counts + 1
    offsets = np.cumsum(sizes) - sizes
    output = np.empty((int(sizes.sum()), 3), dtype=np.int64)
    parents = np.repeat(np.arange(len(faces), dtype=np.int64), sizes)
    untouched = counts == 0
    output[offsets[untouched]] = faces[untouched]
    for count in (1, 2, 3):
        chosen = counts == count
        if not chosen.any():
            continue
        f, m, good = faces[chosen], mids[chosen], found[chosen]
        if count != 3:
            starts = good if count == 1 else good & np.roll(good, -1, axis=1)
            rotations = starts.argmax(axis=1)
            order = (np.arange(3) + rotations[:, None]) % 3
            f = np.take_along_axis(f, order, axis=1)
            m = np.take_along_axis(m, order, axis=1)
        a, b, c = f.T
        ab, bc, ca = m.T
        if count == 1:
            parts = ((a, ab, c), (ab, b, c))
        elif count == 2:
            parts = ((b, bc, ab), (a, ab, c), (ab, bc, c))
        else:
            parts = ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))
        for slot, part in enumerate(parts):
            output[offsets[chosen] + slot] = np.column_stack(part)
    return output, parents
