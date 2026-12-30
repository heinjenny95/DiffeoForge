"""Isolate native MeshLab filters from the desktop heap and Qt event loop."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import numpy as np

from diffeoforge._mesh_filter_location import mesh_filter_location
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

_CANCELLATION = ContextVar("mesh_filter_cancellation", default=None)
_MAX_FILTERS = 8
_BATCH_BYTES = 64 * 1024 * 1024
_MEASUREMENT_KEYS = {"distances": "distances", "intersections": "faces"}


class MeshFilterTimeout(RuntimeError):
    """The supervised child did not finish in time."""


def current_cancellation():
    """Share one operation's cooperative stop with nested fixed-field checks."""
    return _CANCELLATION.get()


@contextmanager
def mesh_filter_cancellation(cancelled):
    """Bind cancellation to one operation/thread, including nested surface checks."""
    if not callable(cancelled):
        raise TypeError("Mesh cancellation must be callable")
    token = _CANCELLATION.set(cancelled)
    try:
        yield
    finally:
        _CANCELLATION.reset(token)


def _worker_command():
    return list(mesh_filter_location().command)


def _worker_environment(command):
    if command[1:] == ["-m", "diffeoforge.mesh_filter_worker"]:
        # A source run may have selected this checkout via sys.path while
        # the same interpreter defaults to a different editable installation.
        # Bind only the child's module lookup to the source used by the parent.
        root = Path(__file__).resolve().parents[1]
        if root.name == "src":
            previous = os.environ.get("PYTHONPATH")
            return {
                **os.environ,
                "PYTHONSAFEPATH": "1",
                "PYTHONPATH": str(root) + (os.pathsep + previous if previous else ""),
            }
    return None


def run_mesh_filter(operation: str, *, timeout: float = 300, cancelled=None, **arrays) -> dict:
    """Run one filter in a fresh hidden process; native faults become Python errors."""
    cancelled = cancelled if cancelled is not None else _CANCELLATION.get()

    def check_cancelled():
        if cancelled is not None and cancelled():
            raise InterruptedError("Surface checks cancelled; saved fit retained")

    check_cancelled()
    command = _worker_command()
    with tempfile.TemporaryDirectory(prefix="diffeoforge-mesh-filter-") as temporary:
        root = Path(temporary)
        source, output = root / "input.npz", root / "output.npz"
        np.savez(source, **arrays)
        job = process = None
        try:
            if os.name == "nt":
                from diffeoforge.desktop.windows_job import WindowsKillOnCloseJob

                job = WindowsKillOnCloseJob()
            # A Windows launcher can retain stderr after its parent exits.
            # Delete on last handle close, independently of the array directory.
            with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as error:
                check_cancelled()
                process = subprocess.Popen(
                    [*command, operation, str(source), str(output)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=error,
                    text=True,
                    env=_worker_environment(command),
                    **hidden_windows_process_kwargs(),
                )
                if job is not None:
                    job.assign(process)
                # The child waits before importing native plugins: supervision first.
                try:
                    if cancelled is None:
                        process.communicate("start\n", timeout=timeout)
                    else:
                        deadline = time.monotonic() + timeout
                        pending = "start\n"
                        while True:
                            check_cancelled()
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                raise subprocess.TimeoutExpired(process.args, timeout)
                            try:
                                process.communicate(pending, timeout=min(.1, remaining))
                                break
                            except subprocess.TimeoutExpired:
                                pending = None
                    check_cancelled()
                except subprocess.TimeoutExpired as exception:
                    raise MeshFilterTimeout(
                        "Mesh preparation timed out; the saved pilot is retained"
                    ) from exception
                if process.returncode != 0 or not output.is_file():
                    error.seek(0)
                    detail = error.read()[-2000:].strip()
                    code = f"0x{process.returncode & 0xFFFFFFFF:08x}"
                    raise RuntimeError(
                        f"Mesh filter stopped ({code}); the saved pilot is retained. {detail}"
                    )
            with np.load(output, allow_pickle=False) as result:
                return {key: result[key].copy() for key in result.files}
        finally:
            if job is not None:
                job.close()
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()


def independent_measurements(operation, requests):
    """Amortize native plugin startup without combining surfaces or query bounds.

    Limit both the number of filters and the serialized input per dispatch.
    Oversize requests retain the ordinary single-filter path. The parent still
    supervises each child and cancels the entire operation on a failed filter.
    """
    key = _MEASUREMENT_KEYS[operation]
    pending = []
    size = 0
    results = []
    cancelled = current_cancellation()

    def flush():
        if len(pending) == 1:
            results.append(run_mesh_filter(operation, **pending[0])[key])
        elif pending:
            arrays = {f"{name}_{i}": value for i, request in enumerate(pending)
                      for name, value in request.items()}
            output = run_mesh_filter(operation, batch_size=len(pending), **arrays)
            keys = [f"{key}_{i}" for i in range(len(pending))]
            if set(output) != set(keys):
                raise RuntimeError("Incomplete mesh measurement batch")
            results.extend(output[k] for k in keys)
        pending.clear()

    for request in requests:
        if cancelled is not None and cancelled():
            raise InterruptedError("Surface checks cancelled; saved fit retained")
        nbytes = sum(value.nbytes for value in request.values())
        if pending and size + nbytes > _BATCH_BYTES:
            flush()
            size = 0
        pending.append(request)
        size += nbytes
        # Release a full batch or one oversized surface before requesting
        # another potentially large query from the caller.
        if len(pending) == _MAX_FILTERS or size >= _BATCH_BYTES:
            flush()
            size = 0
    flush()
    return results


def _apply_filter(pm, operation, data, suffix=""):
    # Each call owns a fresh MeshSet and its spatial index. Always copy results
    # out of native memory before releasing the corresponding set.
    vertices, faces = data["vertices" + suffix], data["faces" + suffix]
    if operation == "distances" and "legacy_distance" + suffix not in data:
        from diffeoforge._surface_distance import distances

        return dict(distances=distances(data["points" + suffix], vertices, faces))
    # Historical atlas screens retain their original MeshLab scalar field.
    ms = pm.MeshSet()
    ms.add_mesh(pm.Mesh(vertex_matrix=vertices, face_matrix=faces))
    if operation == "decimate":
        budget = int(data["budget"])
        if ms.current_mesh().face_number() > budget:
            ms.apply_filter(
                "meshing_decimation_quadric_edge_collapse",
                targetfacenum=budget, preservetopology=True,
                preservenormal=True, preserveboundary=True, autoclean=False,
            )
            # MeshLab's post-clean can weld coincident but topologically
            # distinct vertices across anatomical seams. Only pack live rows.
            ms.current_mesh().compact()
        mesh = ms.current_mesh()
        return dict(vertices=mesh.vertex_matrix().copy(), faces=mesh.face_matrix().copy())
    if operation == "intersections":
        ms.apply_filter("compute_selection_by_self_intersections_per_face")
        return dict(faces=np.flatnonzero(ms.current_mesh().face_selection_array()))
    points = data["points" + suffix]
    ms.add_mesh(pm.Mesh(vertex_matrix=points))
    combined = np.concatenate((points, vertices))
    limit = float(np.linalg.norm(np.ptp(combined, axis=0))) * 2 + 1e-12
    ms.apply_filter(
        "compute_scalar_by_distance_from_another_mesh_per_vertex",
        measuremesh=1, refmesh=0, signeddist=False,
        maxdist=pm.PureValue(limit),
    )
    return dict(distances=ms.mesh(1).vertex_scalar_array().copy())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("decimate", "distances", "intersections"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    if sys.stdin.readline().strip() != "start":
        return 2
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
    try:
        import faulthandler

        faulthandler.enable(file=sys.stderr)
        # A frozen Qt parent exports its own plugin paths to its children.
        # MeshLab must resolve plugins against its private Qt version.
        for key in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML2_IMPORT_PATH"):
            os.environ.pop(key, None)
        with np.load(args.source, allow_pickle=False) as data:
            pm = None
            if (args.operation != "distances"
                    or any(key.startswith("legacy_distance") for key in data.files)):
                import pymeshlab as pm

            if "batch_size" in data:
                count = int(data["batch_size"])
                if args.operation not in _MEASUREMENT_KEYS or not 2 <= count <= _MAX_FILTERS:
                    raise ValueError("Invalid mesh measurement batch")
                key = _MEASUREMENT_KEYS[args.operation]
                result = {f"{key}_{i}": _apply_filter(pm, args.operation, data, f"_{i}")[key]
                          for i in range(count)}
            else:
                result = _apply_filter(pm, args.operation, data)
            np.savez(args.output, **result)
    except Exception as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
