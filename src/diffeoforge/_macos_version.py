"""Use the same identity when creating and verifying the macOS test bundle."""

import re
from typing import NamedTuple


class MacVersion(NamedTuple):
    label: str
    short: str
    build: str


def mac_version(version: str) -> MacVersion:
    if private := re.fullmatch(r"0\.0\.0\.dev([1-9][0-9]*)", version):
        number = private.group(1)
        return MacVersion(f"v{number}", f"0.0.{number}", number)
    # Keep the application label intact. Apple's final-candidate suffix is
    # limited to fc1 through fc255 and belongs only in CFBundleVersion.
    candidate = re.fullmatch(
        r"([1-9][0-9]{0,3}(?:\.(?:0|[1-9][0-9]?)){2})rc([1-9][0-9]{0,2})", version
    )
    if candidate and int(candidate[2]) <= 255:
        return MacVersion(f"v{version}", candidate[1], f"{candidate[1]}fc{candidate[2]}")
    if re.fullmatch(r"[1-9][0-9]*\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version):
        return MacVersion(f"v{version}", version, version)
    raise ValueError(f"Unsupported macOS package version: {version!r}")
