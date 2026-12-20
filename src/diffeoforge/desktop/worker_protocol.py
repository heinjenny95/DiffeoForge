"""Strict Qt-independent JSON-lines protocol for desktop compute workers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


class DesktopWorkerProtocolError(ValueError):
    """Raised when worker transport data is malformed or no longer matches its inputs."""


def sha256_file(path: Path | str) -> str:
    """Hash a file in chunks using only the standard library."""

    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_json_object(line: str, label: str) -> dict[str, Any]:
    """Parse exactly one JSON object from one transport line."""

    try:
        value = json.loads(line)
    except json.JSONDecodeError as error:
        raise DesktopWorkerProtocolError(f"{label} is not valid JSON: {error.msg}") from error
    if not isinstance(value, dict):
        raise DesktopWorkerProtocolError(f"{label} must be a JSON object")
    return value
