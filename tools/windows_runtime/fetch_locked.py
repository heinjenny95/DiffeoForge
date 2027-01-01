"""Fetch the pinned WSL CPU inputs. Usage: python3 fetch_locked.py STAGING.

Run as an ordinary user in a separate build directory. This only populates
the cache. No installation, image extraction or package setup is performed.
"""

import argparse
import io
import json
import os
import re
import shutil
import tempfile
import urllib.request
from functools import cache
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from prepare_inputs import BASE, HERE, LICENSE, LOCKS, verified

REGISTRY = "https://registry-1.docker.io/v2/library/python/"
INDEX = "d411270700143fa2683cc8264d9fa5d3279fd3b6afff62ae81ea2f9d070e390c"
ACCEPT = ", ".join(
    (
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.docker.distribution.manifest.v2+json",
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.oci.image.manifest.v1+json",
    )
)


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise ValueError("Non-HTTPS redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(HTTPSRedirect)


@cache
def registry_token():
    url = "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/python:pull"
    with OPENER.open(url, timeout=30) as response:
        return json.load(response)["token"]


def download(url):
    request = urllib.request.Request(url)
    if url.startswith(REGISTRY):
        request.add_header("Accept", ACCEPT)
        # Registry blobs may redirect to a CDN. Never forward the bearer token.
        request.add_unredirected_header("Authorization", "Bearer " + registry_token())
    return OPENER.open(request, timeout=120)


def obtain(target, expected, url=None, *, content=None):
    """Check cache hits too. Never publish partial bytes or overwrite existing files."""
    if not re.fullmatch("[a-f0-9]{64}", expected):
        raise ValueError("Invalid input digest")
    if target.exists() or target.is_symlink():
        return verified(target, expected)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        partial = Path(temp) / "download"
        stream = io.BytesIO(content) if content is not None else download(url)
        with stream as source, partial.open("xb") as out:
            shutil.copyfileobj(source, out, length=1024 * 1024)
        verified(partial, expected)
        os.link(partial, target)
    return target


def fetch_base(folder):
    def get(digest, kind):
        if not re.fullmatch("sha256:[a-f0-9]{64}", digest):
            raise ValueError("Invalid OCI descriptor")
        key = digest[7:]
        return obtain(folder / key, key, REGISTRY + kind + "/" + digest)

    index = json.loads(get("sha256:" + INDEX, "manifests").read_bytes())
    selected = [
        item["digest"]
        for item in index["manifests"]
        if item["platform"].get("os") == "linux" and item["platform"].get("architecture") == "amd64"
    ]
    if selected != ["sha256:" + BASE]:
        raise ValueError("Unexpected Linux amd64 base image")
    manifest = json.loads(get(selected[0], "manifests").read_bytes())
    for item in manifest["layers"]:
        get(item["digest"], "blobs")


def fetch_debs(folder):
    for remote, expected in json.loads((HERE / "debian.json").read_bytes()).items():
        if not re.fullmatch(r"pool/main/[\w+-]+/[\w+.-]+/[\w+.-]+\.deb", remote) or (
            ".." in remote.split("/")
        ):
            raise ValueError(f"Invalid Debian package path: {remote}")
        obtain(folder / Path(remote).name, expected, "https://deb.debian.org/debian/" + remote)


def python_locks():
    pins = {}
    for filename in ("requirements-bootstrap.lock", "requirements-deformetrica-4.3.0-cpu.lock"):
        lines = (LOCKS / filename).read_text(encoding="utf-8").replace("\\\n", " ")
        for line in lines.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            spec, expected = line.split("--hash=sha256:")
            spec = spec.strip()
            if pins.setdefault(spec, expected) != expected:
                raise ValueError(f"Conflicting pins for {spec}")
    return pins


def fetch_package(folder, spec, expected):
    direct = re.fullmatch(
        r"(torch|torchvision) @ (https://download\.pytorch\.org/whl/cpu/"
        r"\1-[0-9.]+%2Bcpu-cp38-cp38-linux_x86_64\.whl)",
        spec,
    )
    if direct:
        url = direct[2]
        return obtain(folder / unquote(url.rsplit("/", 1)[1]), expected, url)

    match = re.fullmatch(r"([\w-]+)==([\w.]+)", spec)
    if not match:
        raise ValueError(f"Unsupported package pin: {spec}")
    name, version = match.groups()
    pattern = re.compile(
        re.escape(name.replace("-", "_") + "-" + version)
        + r"(?:\.tar\.gz|-[\w.]+-[\w.]+-[\w.]+\.whl)",
        re.IGNORECASE,
    )
    for path in folder.iterdir():
        if pattern.fullmatch(path.name):
            return verified(path, expected)

    # PyPI only tells us where to fetch the already pinned content.
    with download(f"https://pypi.org/pypi/{name}/{version}/json") as response:
        candidates = [
            row for row in json.load(response)["urls"] if row["digests"]["sha256"] == expected
        ]
    if len(candidates) != 1:
        raise ValueError(f"Could not identify a unique locked file for {spec}")
    filename, url = candidates[0]["filename"], candidates[0]["url"]
    if not pattern.fullmatch(filename) or not url.startswith("https://files.pythonhosted.org/"):
        raise ValueError(f"Unexpected PyPI file for {spec}")
    return obtain(folder / filename, expected, url)


def fetch(staging):
    for path in (staging, staging / "downloads", staging / "base", staging / "deb"):
        if path.is_symlink():
            raise ValueError(f"Linked staging directory: {path}")
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    downloads = staging / "downloads"
    packages = {key: fetch_package(downloads, key, sha) for key, sha in python_locks().items()}
    if set(downloads.iterdir()) != set(packages.values()):
        raise ValueError("Unexpected files in the downloads directory")
    with ZipFile(packages["deformetrica==4.3.0"]) as wheel:
        license_bytes = wheel.read("deformetrica-4.3.0.dist-info/LICENSE.txt")
    obtain(staging / "DEFORMETRICA-LICENSE.txt", LICENSE, content=license_bytes)
    fetch_base(staging / "base")
    fetch_debs(staging / "deb")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("staging", type=Path)
    fetch(parser.parse_args().staging)
