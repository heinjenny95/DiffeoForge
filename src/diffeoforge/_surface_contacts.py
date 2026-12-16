"""Full-resolution MeshLab contact checks on ordered material grids."""

import hashlib
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import numpy as np

from diffeoforge import mesh_filter_worker as worker
from diffeoforge._qualification_cache import current_cache

_LARGE = 100_000


def _timeout(row):
    # Independent watchdog, not the pilot budget. Reserve 300 seconds per
    # 500k faces and never wait more than ten minutes for one native filter.
    return min(600, max(300, (len(row["faces"]) * 300 + 499_999) // 500_000))


def _one(row, cancelled):
    try:
        return worker.run_mesh_filter("intersections", timeout=_timeout(row),
                                      cancelled=cancelled, **row)["faces"]
    except RuntimeError as error:
        from subprocess import TimeoutExpired

        if isinstance(error.__cause__, TimeoutExpired):
            raise RuntimeError(
                f"Self-intersection check timed out after {_timeout(row)} s on "
                f"{len(row['faces']):,} faces. Saved fit retained."
            ) from error
        raise


def _key(vertices, faces):
    digest = hashlib.sha256(b"pymeshlab-self-intersections-v1")
    for array in (vertices, faces):
        digest.update(repr((array.dtype.str, array.shape)).encode("ascii"))
        digest.update(memoryview(array).cast("B"))
    return digest.hexdigest()


def _checked(flags, count):
    flags = np.asarray(flags)
    if (flags.ndim != 1 or flags.dtype.kind not in "iu" or len(flags) > count
            or (len(flags) and (flags[0] < 0 or flags[-1] >= count
                               or np.any(flags[1:] <= flags[:-1])))):
        raise ValueError("Invalid intersection face indices")
    return flags.astype("<i8", copy=False)


def _parallel(requests, check, accept):
    # Only the owning thread polls the GUI. A failed sibling stops the other
    # supervised child and the executor waits for both workers to be reaped.
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            tasks = {pool.submit(_one, row, stop.is_set): i for i, row in requests}
            while tasks:
                check()
                done, _ = wait(tasks, timeout=.1, return_when=FIRST_COMPLETED)
                for future in done:
                    check()
                    accept(tasks.pop(future), future.result())
        finally:
            stop.set()


def contact_faces(*surfaces):
    """Return one independent face-index set per input, preserving caller order."""
    cache = current_cache()
    cancelled = worker.current_cancellation()

    def check():
        if cancelled is not None and cancelled():
            raise InterruptedError("Surface checks cancelled; saved fit retained")

    check()
    rows = [dict(vertices=np.ascontiguousarray(v, dtype=float),
                 faces=np.ascontiguousarray(f, dtype=np.int64)) for v, f in surfaces]
    results = [None] * len(rows)
    keys, pending = {}, []
    for i, row in enumerate(rows):
        if cache is not None:
            keys[i] = _key(**row)
            data = cache.load("contacts", keys[i])
            if data is not None:
                try:
                    results[i] = _checked(np.frombuffer(data, dtype="<i8"), len(row["faces"]))
                except ValueError:
                    pass
                else:
                    cache.hits["contacts"] += 1
                    continue
        pending.append((i, row))

    def accept(i, flags):
        results[i] = _checked(flags, len(rows[i]["faces"]))
        if cache is not None:
            cache.save("contacts", keys[i], results[i].tobytes())

    check()
    large = any(len(row["faces"]) >= _LARGE for _, row in pending)
    if cache is not None and cache.progress and pending:
        sizes = " and ".join(f'{len(row["faces"]):,}' for _, row in pending)
        limit = max(_timeout(row) for _, row in pending)
        cache.progress(dict(event="qualification_phase",
                            message=f"Checking self-intersections on {sizes} faces "
                                    f"(up to {limit} s per worker)."))
    elif cache is not None and cache.progress and rows:
        cache.progress(dict(event="qualification_phase",
                            message="Reusing verified self-intersection checks for this grid."))
    if large and len(pending) == 2 and sum(
            a.nbytes for _, row in pending for a in row.values()) <= worker._BATCH_BYTES:
        _parallel(pending, check, accept)
    elif large:
        for i, row in pending:
            check()
            accept(i, _one(row, cancelled))
    elif pending:
        values = worker.independent_measurements("intersections", [row for _, row in pending])
        for (i, _), flags in zip(pending, values, strict=True):
            accept(i, flags)
    check()
    return results
