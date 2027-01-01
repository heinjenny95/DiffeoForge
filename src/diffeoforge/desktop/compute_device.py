"""Report a fit's verified execution mode without probing hardware from the GUI."""

from __future__ import annotations

import json
from pathlib import Path


def clean_text(value, size=96):
    """Bound host-provided device names and diagnostics for plain-text labels."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return "".join(c for c in text if c.isprintable())[:size]


def launch_evidence(run: Path, device: str) -> dict:
    """Read the launcher's own completed check once, in the executing worker.

    Resource samples can include unrelated GPU users. Never infer the engine
    from their values. Old runs without a verified launch record stay unconfirmed.
    """
    try:
        log = run / "events.jsonl"
        if log.is_symlink() or not log.is_file():
            return {}
        with log.open("rb") as stream:
            for _ in range(8):
                line = stream.readline(131073)
                if not line or len(line) > 131072:
                    return {}
                event = json.loads(line)
                if event.get("event") == "started":
                    break
            else:
                return {}
        environment = event["backend_environment"]
        if environment.get("probe_status") != "verified":
            return {}
        check = environment["acceleration"]
        if check.get("mode") != device:
            return {}
        if device == "cpu" and check.get("gpu_mode") == "none":
            return {"mode": "cpu"}
        if (device == "cuda" and check.get("gpu_mode") == "kernel"
                and check.get("available") is True
                and check.get("kernel_smoke_verified") is True):
            return {"mode": "cuda", "name": clean_text(check.get("device_name"))}
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        pass
    return {}
