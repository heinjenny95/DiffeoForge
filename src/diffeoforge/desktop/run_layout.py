"""Known desktop atlas locations, shared by discovery and recovery diagnostics."""

from __future__ import annotations

import stat
from collections.abc import Iterator
from pathlib import Path

DESKTOP_ATLAS_PREFIXES = ("desktop-ref-", "export-only-")


def _plain_directory(path: Path) -> bool:
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return stat.S_ISDIR(info.st_mode) and not (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _run_roots(project: Path) -> Iterator[Path]:
    yield project / "runs"
    calibration = project / "calibration"
    if _plain_directory(calibration):
        # Only the selected model hosts the atlas. Trials have their own runs
        # elsewhere in calibration and must never become recovery candidates.
        for pilot in sorted(calibration.iterdir()):
            if pilot.name.startswith("guided-pilot-") and _plain_directory(pilot):
                selected = pilot / "selected"
                if _plain_directory(selected):
                    yield selected / "runs"


def run_candidates(selected: Path) -> Iterator[Path]:
    """Yield the selection and runs at fixed project depths without following links."""
    yield selected
    for project in (selected, selected / "diffeoforge-project"):
        if not _plain_directory(project):
            continue
        for root in _run_roots(project):
            if _plain_directory(root):
                yield from (child for child in sorted(root.iterdir()) if _plain_directory(child))
