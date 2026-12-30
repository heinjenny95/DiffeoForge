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
    if re.fullmatch(r"[1-9][0-9]*\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version):
        return MacVersion(f"v{version}", version, version)
    raise ValueError(f"Unsupported macOS package version: {version!r}")
