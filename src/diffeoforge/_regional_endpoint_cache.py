"""Reopen sealed fixed Shooting evidence only inside this qualification tree."""

import hashlib
import json
import re

_ENDPOINT = "endpoints/Shooting__endpoint.vtk"
_GRID = "output/Shooting__grid.json"
_SOURCES = {
    "source/estimated-template.vtk": "template",
    "source/control-points.txt": "control_points",
    "source/endpoint-momenta.txt": "momenta",
}
_INPUTS = {*_SOURCES, "engine/model.xml", "engine/optimization_parameters.xml"}
_REQUIRED = {*_INPUTS, _ENDPOINT, _GRID, "output/Shooting__endpoint.vtk"}
_ALLOWED = {*_REQUIRED, "engine/sitecustomize.py", "source/ordered-grid.vtk",
            "stdout.log", "stderr.log"}


def _index_key(key):
    from diffeoforge._fixed_replay import session_adapter
    from diffeoforge.reference_fixed_shooting import _GEODESIC, ADAPTER

    adapters = [ADAPTER, session_adapter(_GEODESIC)]
    return hashlib.sha256(json.dumps([*key, *adapters]).encode()).hexdigest()


def _tree(destination):
    destination = destination.absolute()
    root = next((p for p in destination.parents if p.name == "regional-evaluations"), None)
    if root is None:
        return None
    canonical = root.parent.resolve() / root.name
    if destination.resolve() != canonical / destination.relative_to(root):
        return None
    return canonical


def _entry(root, key, seed, row):
    """Reconstruct file names from the singleton protocol and check the sealed inventory."""
    if not isinstance(row, dict) or row.get("identity") != list(key):
        return None
    name = row["directory"]
    if (not isinstance(name, str) or not re.fullmatch(r"[\w.-]+(?:/[\w.-]+){0,3}", name)
            or any(part in (".", "..") or part.endswith(".") for part in name.split("/"))):
        return None
    directory = root / name
    if directory.resolve(strict=True) != directory or not directory.is_dir():
        return None
    files, protected = row["files"], row["protected"]
    if (not isinstance(files, dict) or not isinstance(protected, dict)
            or not _REQUIRED <= files.keys() <= _ALLOWED
            or any(not isinstance(d, str) or not re.fullmatch("[0-9a-f]{64}", d)
                   for d in files.values())):
        return None
    # Keep the original host spelling in the fresh receipt. Never use a path
    # from that mapping for copying.
    inputs = {path.replace("\\", "/"): digest for path, digest in protected.items()}
    if (len(inputs) != len(protected) or not _INPUTS <= inputs.keys() <= files.keys()
            or any(files[path] != digest for path, digest in inputs.items())
            or any(files[path] != seed["files"][role]["sha256"]
                   for path, role in _SOURCES.items())):
        return None
    return dict(directory=directory, files=files, protected=protected,
                endpoints={seed["subject_labels"][0]: _ENDPOINT})


def restore(destination, key, seed):
    """Only sealed, completed shots qualify. A legacy directory alone proves nothing."""
    from diffeoforge._qualification_cache import current_cache

    cache = current_cache()
    if cache is None:
        return None
    try:
        root = _tree(destination)
        if root is not None:
            data = cache.load("shoot", _index_key(key))
            if data is not None and len(data) <= 16_384:
                return _entry(root, key, seed, json.loads(data))
    except InterruptedError:
        raise
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        pass
    return None


def record(destination, key, seed, entry):
    """Index the verified artifacts in place, excluding temporary files and later review data."""
    from diffeoforge._qualification_cache import current_cache

    cache = current_cache()
    if cache is None:
        return
    try:
        root = _tree(destination)
        if root is None:
            return
        row = dict(identity=list(key), directory=entry["directory"].relative_to(root).as_posix(),
                   files={p: d for p, d in entry["files"].items() if p in _ALLOWED},
                   protected=entry["protected"])
        checked = _entry(root, key, seed, row)
        if checked and checked["endpoints"] == entry["endpoints"]:
            cache.save("shoot", _index_key(key), json.dumps(row, sort_keys=True).encode())
    except InterruptedError:
        raise
    except (OSError, ValueError):
        pass  # An optional index cannot invalidate a successful native evaluation.
