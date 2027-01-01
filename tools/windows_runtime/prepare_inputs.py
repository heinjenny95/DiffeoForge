"""Materialize only locked packages and the verified Bookworm Python base."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCKS = HERE.parents[1] / "container"
BASE = "7aa279fb41dad2962d3c915aa6f6615134baa412ab5aafa9d4384dcaaa0af15d"
LICENSE = "1f5feae769411dee522b7830c3fb307947455d1ca327dde544931b92d6cc8c7c"


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected regular file {path}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified(path, expected):
    if digest(path) != expected:
        raise ValueError(f"Integrity check failed on {path.name}")
    return path


def local_lock(text):
    # pip follows direct HTTPS references even with --no-index.
    for name, version in (("torch", "1.6.0"), ("torchvision", "0.7.0")):
        text = re.sub(
            rf"^{name} @ https://download\.pytorch\.org/whl/cpu/\S+",
            f"{name}=={version}+cpu",
            text,
            flags=re.MULTILINE,
        )
    if "://" in text:
        raise ValueError("Unexpected network dependency")
    return text


def stage_packages(cache, inputs):
    inputs.mkdir(mode=0o755)
    deb = inputs / "deb"
    deb.mkdir()
    for path, expected in json.loads((HERE / "debian.json").read_text()).items():
        name = Path(path).name
        shutil.copyfile(verified(cache / "deb" / name, expected), deb / name)
        verified(deb / name, expected)
    hashes = set()
    for name, source in (
        ("bootstrap", "requirements-bootstrap.lock"),
        ("cpu", "requirements-deformetrica-4.3.0-cpu.lock"),
    ):
        text = (LOCKS / source).read_text(encoding="utf-8")
        hashes.update(re.findall(r"--hash=sha256:([a-f0-9]{64})", text))
        (inputs / f"{name}.lock").write_text(local_lock(text), encoding="utf-8")
    downloads = inputs / "downloads"
    downloads.mkdir()
    for path in (cache / "downloads").iterdir():
        value = digest(path)
        if value not in hashes or not path.name.endswith((".whl", ".tar.gz")):
            raise ValueError(f"Unexpected input {path.name}")
        hashes.remove(value)
        shutil.copyfile(path, downloads / path.name)
        verified(downloads / path.name, value)
    if hashes:
        raise ValueError(f"{len(hashes)} locked packages missing")
    license_file = "DEFORMETRICA-LICENSE.txt"
    shutil.copyfile(verified(cache / license_file, LICENSE), inputs / license_file)
    verified(inputs / license_file, LICENSE)
    for name in ("df-check", "provision.sh"):
        (inputs / name).write_text((HERE / name).read_text(encoding="utf-8"), encoding="utf-8")


def unpack(cache, root):
    root.mkdir(mode=0o755)
    base = cache / "base"
    manifest = json.loads(verified(base / BASE, BASE).read_bytes())
    for item in manifest["layers"]:
        key = item["digest"].removeprefix("sha256:")
        layer = verified(base / key, key)
        # This specific locked image has only opaque markers for new directories.
        # Fail on other layer semantics instead of misapplying a whiteout.
        names = subprocess.check_output(["tar", "-tf", layer], text=True)
        for name in names.splitlines():
            if ".wh." in name and (
                not name.endswith("/.wh..wh..opq") or (root / name).parent.exists()
            ):
                raise ValueError(f"Unsupported image layer change {name}")
        subprocess.run(["tar", "--exclude=*/.wh.*", "-xf", layer, "-C", root], check=True)
    for name in ("hostname", "resolv.conf"):
        (root / "etc" / name).unlink(missing_ok=True)
    (root / "build-input").mkdir()


if __name__ == "__main__":
    cache, work = map(Path, sys.argv[1:])
    stage_packages(cache, work / "inputs")
    unpack(cache, work / "root")
