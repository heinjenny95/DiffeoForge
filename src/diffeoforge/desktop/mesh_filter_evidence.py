"""Functional checks for the packaged mesh worker, independent of the builder's plugins."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator

from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

PYMESHLAB_VERSION = "2025.7.post1"


def validate_mesh_filter_probe(
    observation: object, *, worker_sha256: str, architecture: str
) -> None:
    """Bind the complete synthetic result to the inventoried executable and target."""
    expected = {
        "worker_sha256": worker_sha256,
        "schema_version": "0.1",
        "architecture": architecture,
        "pymeshlab_version": PYMESHLAB_VERSION,
        "status": "passed",
        "distances": [0.0, 1.0],
        "closed_intersections": 0,
        "crossing_detected": True,
        "simplified": True,
        "repeated": True,
    }
    # JSON equality distinguishes false from zero and true from one.
    if not Draft202012Validator({"const": expected}).is_valid(observation):
        raise ValueError("Packaged mesh filter probe result or worker identity differs")


def run_mesh_filter_probe(worker: Path, *, env: Mapping[str, str] | None = None) -> dict:
    """Require a new report from the actual executable outside the source and app trees."""
    worker = worker.absolute()
    if worker.is_symlink() or not worker.is_file():
        raise ValueError(f"Missing or symbolic packaged mesh worker: {worker}")
    with worker.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    environment = dict(os.environ if env is None else env)
    for name in ("PYTHONHOME", "PYTHONPATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
        environment.pop(name, None)
    with TemporaryDirectory(prefix="DiffeoForge mesh ") as scratch:
        report = Path(scratch).resolve() / "probe.json"
        subprocess.run(
            [str(worker), "--mesh-filter-probe", str(report)],
            cwd=scratch,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            timeout=180,
            check=True,
            **hidden_windows_process_kwargs(),
        )
        if report.is_symlink() or not report.is_file():
            raise ValueError("Packaged mesh filter probe did not create a regular report")
        result = json.loads(report.read_text(encoding="utf-8"))
    if not isinstance(result, dict) or "worker_sha256" in result:
        raise ValueError("Invalid packaged mesh filter probe report")
    observation = {"worker_sha256": digest, **result}
    validate_mesh_filter_probe(
        observation, worker_sha256=digest, architecture=platform.machine()
    )
    return observation
