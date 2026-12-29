"""Run one synthetic point-to-surface workload in a fresh CLI process."""

import argparse
import json
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", choices=("v1", "v2"))
    parser.add_argument("refinements", type=int, choices=(3, 5))
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    from synthetic_truth_v1 import octahedron

    from diffeoforge.mesh_filter_worker import _apply_filter

    vertices, faces = octahedron(args.refinements)
    points = np.random.default_rng(42).normal(size=(8192, 3))
    points /= np.abs(points).sum(axis=1, keepdims=True)
    offsets = np.linspace(0.00001, 0.03, len(points))
    # Offset each point along the normal of its own octahedron face.
    points += np.sign(points) * offsets[:, None] / np.sqrt(3)
    data = dict(vertices=vertices, faces=faces.astype(np.int32), points=points)
    pm = None
    if args.method == "v1":
        import pymeshlab as pm

        data["legacy_distance"] = np.array(True)
    _apply_filter(pm, "distances", data)
    times = []
    tracemalloc.start()
    for _ in range(3):
        start = time.perf_counter()
        values = _apply_filter(pm, "distances", data)["distances"]
        times.append(time.perf_counter() - start)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    if sys.platform == "win32":
        import psutil

        peak_resident = psutil.Process().memory_info().peak_wset
    else:
        import resource

        scale = 1 if sys.platform == "darwin" else 1024
        peak_resident = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale
    print(json.dumps({
        "method": args.method, "faces": len(faces), "samples": len(points),
        "seconds": times, "median_seconds": float(np.median(times)),
        "traced_bytes": peak, "process_peak_bytes": peak_resident,
        "max_error": float(np.abs(values - offsets).max()),
    }, allow_nan=False))


if __name__ == "__main__":
    main()
