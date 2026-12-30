"""Bind a DiffeoForge source distribution and a universal wheel to one Git commit.

Run on the trusted build checkout before extracting or installing the artifacts.
Only distribution metadata is generated. All shipped source bytes come from Git.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import stat
import subprocess
import tarfile
import tomllib
import zipfile
from collections import Counter
from email.parser import BytesParser
from pathlib import Path

import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
# Other tracked files, including the public reference fixtures, are required.
REPO_ONLY = {"AGENTS.md", ".github/CODEOWNERS", ".github/dependabot.yml", "website/.gitignore"}


def _tar_files(payload: bytes, prefix: str = "", *, allow_dirs=False) -> dict[str, bytes]:
    files = {}
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as archive:
        for member in archive:
            if allow_dirs and member.isdir():
                continue
            if not member.isfile() or not member.name.startswith(prefix):
                raise ValueError(f"Unexpected source archive entry: {member.name}")
            name = member.name[len(prefix):]
            if name in files:
                raise ValueError(f"Duplicate source file: {name}")
            files[name] = archive.extractfile(member).read()
    return files


def _wheel_files(payload: bytes) -> dict[str, bytes]:
    files = {}
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        for entry in archive.infolist():
            if entry.filename in files or entry.orig_filename != entry.filename:
                raise ValueError(f"Ambiguous wheel entry: {entry.filename}")
            if stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG) or entry.is_dir():
                raise ValueError(f"Non-file wheel entry: {entry.filename}")
            files[entry.filename] = archive.read(entry)
    return files


def _verify_record(files: dict[str, bytes], name: str) -> None:
    remaining = set(files)
    for path, digest, size in csv.reader(io.StringIO(files[name].decode("utf-8")), strict=True):
        if path not in remaining:
            raise ValueError(f"Unexpected or repeated RECORD entry: {path}")
        remaining.remove(path)
        if path == name:
            if digest or size:
                raise ValueError("The RECORD row must omit its own hash and size")
            continue
        data = files[path]
        encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
        if digest != "sha256=" + encoded.decode("ascii") or size != str(len(data)):
            raise ValueError(f"Wheel RECORD hash or size mismatch: {path}")
    if remaining:
        raise ValueError(f"Missing wheel RECORD entry: {min(remaining)}")


def _compare(label: str, expected: dict[str, bytes], actual: dict[str, bytes]) -> None:
    missing = expected.keys() - actual.keys()
    extra = actual.keys() - expected.keys()
    if missing or extra:
        raise ValueError(f"{label} inventory mismatch: missing {sorted(missing)}, "
                         f"extra {sorted(extra)}")
    if len({n.casefold() for n in actual}) != len(actual):
        raise ValueError(f"Case-insensitive path collision in {label}")
    for name in sorted(expected):
        if actual[name] != expected[name]:
            raise ValueError(f"{label} differs from source: {name}")


def verify(directory: Path, commit: str, tracked: dict[str, bytes]) -> dict:
    project = tomllib.loads(tracked["pyproject.toml"].decode())["project"]
    version = project["version"]
    citation = yaml.safe_load(tracked["CITATION.cff"])
    if project["name"] != "diffeoforge" or citation["version"] != version:
        raise ValueError("Project and citation identities disagree")
    stem = f"diffeoforge-{version}"
    source_name = stem + ".tar.gz"
    wheel_name = stem + "-py3-none-any.whl"
    evidence = {"commit": commit, "version": version, "artifacts": {}}

    def read(name: str, pattern: str) -> bytes:
        path = directory / name
        if list(directory.glob(pattern)) != [path] or path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected exactly one regular {pattern} named {name}")
        data = path.read_bytes()
        evidence["artifacts"][name] = {
            "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
        }
        return data

    source = _tar_files(read(source_name, "*.tar.gz"), stem + "/")
    metadata = source.pop("PKG-INFO")
    _compare("Source archive", {k: v for k, v in tracked.items() if k not in REPO_ONLY}, source)
    info = BytesParser().parsebytes(metadata, headersonly=True)
    for field, expected in (("Name", project["name"]), ("Version", version),
                            ("Requires-Python", project["requires-python"])):
        if info.get_all(field) != [expected]:
            raise ValueError(f"Invalid PKG-INFO field: {field}")
    extras = project.get("optional-dependencies", {})
    if sorted(info.get_all("Provides-Extra", [])) != sorted(map(canonicalize_name, extras)):
        raise ValueError("PKG-INFO extras differ from pyproject.toml")
    expected_deps = Counter(map(Requirement, project.get("dependencies", [])))
    for extra, requirements in extras.items():
        for value in requirements:
            dep = Requirement(value)
            marker = f"extra == '{canonicalize_name(extra)}'"
            if dep.marker:
                marker = f"({dep.marker}) and {marker}"
                dep.marker = None
            expected_deps[Requirement(f"{dep} ; {marker}")] += 1
    if Counter(map(Requirement, info.get_all("Requires-Dist", []))) != expected_deps:
        raise ValueError("PKG-INFO dependencies differ from pyproject.toml")

    wheel = _wheel_files(read(wheel_name, "*.whl"))
    dist = stem + ".dist-info/"
    _verify_record(wheel, dist + "RECORD")
    wheel.pop(dist + "RECORD")
    tags = BytesParser().parsebytes(wheel.pop(dist + "WHEEL"), headersonly=True)
    if tags.get_all("Tag") != ["py3-none-any"] or tags.get_all("Root-Is-Purelib") != ["true"]:
        raise ValueError("Expected a pure Python universal wheel")
    entry_points = (
        f'[console_scripts]\ndiffeoforge = {project["scripts"]["diffeoforge"]}\n\n'
        f'[gui_scripts]\ndiffeoforge-desktop = {project["gui-scripts"]["diffeoforge-desktop"]}\n'
    )
    packaged = {k[4:]: v for k, v in source.items() if k.startswith("src/")}
    packaged[dist + "METADATA"] = metadata
    packaged[dist + "licenses/LICENSE"] = source["LICENSE"]
    packaged[dist + "entry_points.txt"] = entry_points.encode()
    _compare("Wheel", packaged, wheel)
    return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory with one sdist and one wheel")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--save", type=Path, help="write a new evidence record")
    group.add_argument("--match", type=Path, help="compare against a separately retained record")
    args = parser.parse_args()
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
        tracked = _tar_files(subprocess.check_output(
            ["git", "-c", "core.autocrlf=false", "archive", "--format=tar", commit], cwd=ROOT,
        ), allow_dirs=True)
        result = verify(args.directory, commit, tracked)
        if args.match and json.loads(args.match.read_bytes()) != result:
            raise ValueError("Commit or artifacts differ from the saved evidence")
        record = json.dumps(result, indent=2, sort_keys=True)
        if args.save:
            with args.save.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(record + "\n")
        print(record)
    except (OSError, KeyError, ValueError, csv.Error, subprocess.CalledProcessError,
            tarfile.TarError, zipfile.BadZipFile, yaml.YAMLError) as exc:
        parser.exit(1, f"Release verification failed: {exc}\n")


if __name__ == "__main__":
    main()
