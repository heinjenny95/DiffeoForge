"""Publish verified, same-directory media exports at the chosen destination."""

import os
from pathlib import Path


def publish_export(stage: Path, target: Path, *, replace_existing: bool) -> None:
    """Never overwrite a name inferred by adding a suffix after the save dialog."""
    if replace_existing:
        os.replace(stage, target)
        return
    try:
        # Windows rename is exclusive. On POSIX, the caller unlinks the staged
        # name in its cleanup block after this same-directory exclusive link.
        if os.name == "nt":
            os.rename(stage, target)
        else:
            os.link(stage, target)
    except FileExistsError as error:
        raise ValueError(f"{target.name} already exists. Choose another name.") from error
