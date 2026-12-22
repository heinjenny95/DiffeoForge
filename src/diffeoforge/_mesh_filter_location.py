"""Resolve the isolated mesh filter and the exact file that identifies its code."""

import importlib.util
import os
import sys
from pathlib import Path
from typing import NamedTuple


class MeshFilterLocation(NamedTuple):
    command: tuple[str, ...]
    artifact: Path


def native_filter_stamp() -> tuple:
    """Detect an in-place plugin repair or removal during a preflight cache interval."""
    if getattr(sys, "frozen", False):
        root = Path(sys._MEIPASS) / "pymeshlab"
    else:
        spec = importlib.util.find_spec("pymeshlab")
        if spec is None or not spec.origin:
            raise ImportError("Cannot locate PyMeshLab")
        root = Path(spec.origin).parent
    directory = root / ("PlugIns" if sys.platform == "darwin" else "lib/plugins")
    pattern = "filter_{}.dll" if sys.platform == "win32" else "libfilter_{}.so"
    stamps = []
    for name in ("sampling", "select", "meshing"):
        path = directory / pattern.format(name)
        try:
            info = path.stat()
        except FileNotFoundError:
            stamps.append(None)
        else:
            stamps.append((info.st_ino, info.st_size, info.st_mtime_ns))
    return directory, tuple(stamps)


def mesh_filter_location() -> MeshFilterLocation:
    """Use the source module or the console worker beside the frozen executable."""
    if not getattr(sys, "frozen", False):
        return MeshFilterLocation(
            (sys.executable, "-m", "diffeoforge.mesh_filter_worker"),
            Path(__file__).with_name("mesh_filter_worker.py"),
        )

    # Both Intel and Apple Silicon bundles put the executables in Contents/MacOS.
    # Never search PATH, a reference runtime or an alternative platform's filename.
    if sys.platform == "win32":
        name = "DiffeoForgeWorker.exe"
    elif sys.platform == "darwin":
        name = "DiffeoForgeWorker"
    else:
        raise RuntimeError(f"No bundled mesh worker for {sys.platform}")

    executable = Path(sys.executable)
    if not executable.is_absolute():
        raise RuntimeError("Cannot locate the installed mesh worker without an absolute app path")
    worker = executable.resolve().with_name(name)
    if worker.is_symlink() or not worker.is_file() or not os.access(worker, os.X_OK):
        raise RuntimeError(
            f"The installed mesh worker {name} is missing or not executable. "
            "Reinstall DiffeoForge."
        )
    return MeshFilterLocation((str(worker), "--mesh-filter-worker"), worker)
