"""Qualify the isolated desktop mesh filters with small, public synthetic inputs."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np

from diffeoforge.mesh_filter_worker import MeshFilterTimeout, run_mesh_filter


def _check_filters() -> dict:
    # Allow for a slow cold start without extending the five checks' combined
    # budget. The external package verification process allows 180 seconds.
    deadline = time.monotonic() + 150

    def check(operation, **arrays):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MeshFilterTimeout("Mesh filter checks timed out")
        return run_mesh_filter(operation, timeout=min(60, remaining), **arrays)

    version = importlib.metadata.version("pymeshlab")
    triangle = {
        "vertices": np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float),
        "faces": np.array([[0, 1, 2]], dtype=np.int32),
        "points": np.array([[.25, .25, 0], [.25, .25, 1]]),
    }
    # Two distinct child lifetimes catch plugin teardown/restart failures.
    for _ in range(2):
        distances = check("distances", **triangle)["distances"]
        if distances.shape != (2,) or not np.allclose(distances, [0, 1], rtol=0, atol=1e-6):
            raise ValueError("Unexpected point-to-triangle distances")

    closed = {
        "vertices": np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0],
                              [0, -1, 0], [0, 0, 1], [0, 0, -1]], dtype=float),
        "faces": np.array([[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4],
                           [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]], dtype=np.int32),
    }
    if check("intersections", **closed)["faces"].size:
        raise ValueError("Unexpected intersection in a closed octahedron")
    crossing = check(
        "intersections",
        vertices=np.array([[0, 0, 0], [3, 0, 0], [0, 3, 0],
                           [1, 0, -1], [1, 0, 1], [1, 3, 0]], dtype=float),
        faces=np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int32),
    )
    if not np.array_equal(crossing["faces"], [0, 1]):
        raise ValueError("Two crossing triangles were not identified")

    result = check("decimate", budget=np.array(6), **closed)
    vertices, faces = result["vertices"], result["faces"]
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not np.isfinite(vertices).all()
            or faces.ndim != 2 or faces.shape[1] != 3 or not 4 <= len(faces) <= 6
            or faces.dtype.kind not in "iu" or faces.min() < 0 or faces.max() >= len(vertices)):
        raise ValueError("Invalid simplified mesh")
    a, b, c = vertices[faces].transpose(1, 0, 2)
    if not np.all(np.linalg.norm(np.cross(b - a, c - a), axis=1) > 0):
        raise ValueError("Degenerate triangles after simplification")
    return {
        "schema_version": "0.1",
        "status": "passed",
        "pymeshlab_version": version,
        "distances": distances.tolist(),
        "closed_intersections": 0,
        "crossing_detected": True,
        "simplified": True,
        "repeated": True,
    }


def verify_mesh_filters(*, include_architecture: bool = True) -> dict:
    """Fail before committing a fit if any required native operation is unavailable."""
    try:
        result = _check_filters()
        if include_architecture:
            result["architecture"] = platform.machine()
        return result
    except InterruptedError:
        raise
    except MeshFilterTimeout as error:
        raise RuntimeError("The PyMeshLab mesh check timed out. Retry the check.") from error
    except (ImportError, OSError, RuntimeError, KeyError, ValueError, TypeError) as error:
        raise RuntimeError(
            "PyMeshLab mesh checks failed. Reinstall DiffeoForge or install the desktop "
            f"extra with its native plugins (diffeoforge[desktop]). Details: {error}"
        ) from error


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?")
    args = parser.parse_args(argv)
    try:
        payload = json.dumps(verify_mesh_filters(), allow_nan=False, sort_keys=True)
        if args.report is None:
            print(payload)
        else:
            with args.report.open("x", encoding="utf-8") as handle:
                handle.write(payload + "\n")
    except (OSError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
