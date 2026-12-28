"""Verify recorded study outputs and publish report pairs under the study writer lock."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

from diffeoforge.atomic_io import write_text_safely
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.runs import publish_directory_exclusive


class StudyEvidenceError(ConfigurationError):
    """Expected execution outputs failed verification, even before a new run started."""


def read_study_reports(
    root: Path,
    completion: Mapping[str, object],
    *,
    resolve: Callable[[Path, object], Path],
    label: str,
    error_type: type[StudyEvidenceError],
) -> tuple[Path, Path, dict]:
    """Verify a recorded report pair before interpreting its scientific assessment."""
    try:
        report_json = resolve(root, completion["report_json"])
        report_html = resolve(root, completion["report_html"])
        data = report_json.read_bytes()
        if (
            hashlib.sha256(data).hexdigest() != completion["report_json_sha256"]
            or sha256_file(report_html) != completion["report_html_sha256"]
        ):
            raise ValueError("report bytes changed")
        report = json.loads(data)
        if not isinstance(report, dict) or not isinstance(report.get("assessment"), dict):
            raise ValueError("report assessment is missing or malformed")
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        raise error_type(f"{label} report verification failed: {error}") from error
    return report_json, report_html, report


def _publish_exclusive(source: Path, destination: Path) -> None:
    # The Windows and Linux no-replace renames also work for regular files.
    # On other POSIX systems plain rename can overwrite an appearing file.
    if os.name == "nt" or sys.platform.startswith("linux"):
        publish_directory_exclusive(source, destination)
    else:
        os.link(source, destination)


def publish_study_reports(
    root: Path,
    *,
    json_name: str,
    json_text: str,
    html_name: str,
    html_text: str,
    error_type: type[ValueError],
) -> dict[str, str]:
    """Return completion fields only once both files match the recomputed bytes."""
    root = root.resolve()
    directory = root / "report"
    contents = {root / json_name: json_text, root / html_name: html_text}
    if directory.resolve() != directory or any(path.parent != directory for path in contents):
        raise error_type("Report path conflicts with the expected study directory")
    digests = {
        path: hashlib.sha256(text.encode("utf-8")).hexdigest() for path, text in contents.items()
    }

    def verify(path: Path, expected: str) -> None:
        if not stat.S_ISREG(path.lstat().st_mode) or sha256_file(path) != expected:
            raise error_type(f"Report conflict with frozen study evidence at {path}")

    # Check every existing component before publishing even one missing peer.
    missing = []
    for path, digest in digests.items():
        try:
            verify(path, digest)
        except FileNotFoundError:
            missing.append(path)

    if missing:
        directory.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=directory, prefix=".pending-") as staging:
            for path in missing:
                staged = Path(staging) / path.name
                write_text_safely(staged, contents[path], overwrite=False)
                verify(staged, digests[path])
            for path in missing:
                try:
                    _publish_exclusive(Path(staging) / path.name, path)
                except (ConfigurationError, FileExistsError):
                    # A file appeared after preflight. It too must match exactly.
                    if not path.exists():
                        raise
                    verify(path, digests[path])
        for path, digest in digests.items():
            verify(path, digest)

    return {
        "report_json": json_name,
        "report_json_sha256": digests[root / json_name],
        "report_html": html_name,
        "report_html_sha256": digests[root / html_name],
    }
