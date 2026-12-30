"""Check both distribution archives as a pair, including tampered but rehashed wheels."""

import base64
import csv
import hashlib
import importlib.util
import io
import json
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

TOOL = Path(__file__).parents[1] / "tools" / "verify_release.py"
SPEC = importlib.util.spec_from_file_location("verify_release", TOOL)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)

NAME = "diffeoforge-1.0.0"
DIST = NAME + ".dist-info/"
META = b"Name: diffeoforge\nVersion: 1.0.0\nRequires-Python: >=3.11\n"
META += b"Requires-Dist: numpy<3,>=2\nProvides-Extra: desktop\n"
META += b"Requires-Dist: pyside6>=6; extra == 'desktop'\n"
TRACKED = {
    "pyproject.toml": b"""[project]
name = "diffeoforge"
version = "1.0.0"
requires-python = ">=3.11"
dependencies = ["NumPy>=2,<3"]
[project.optional-dependencies]
desktop = ["PySide6>=6"]
[project.scripts]
diffeoforge = "df:cli"
[project.gui-scripts]
diffeoforge-desktop = "df:gui"
""",
    "CITATION.cff": b'version: "1.0.0"\n',
    "LICENSE": b"test license\n",
    "src/df.py": b"pass\n",
    "docs/example.md": b"test\n",
}


def _build(folder, *, source=None, wheel=None, record_error=None):
    files = {**TRACKED, "PKG-INFO": META, **(source or {})}
    with tarfile.open(folder / (NAME + ".tar.gz"), "w:gz") as archive:
        for name, data in files.items():
            entry = tarfile.TarInfo(NAME + "/" + name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    members = {
        "df.py": TRACKED["src/df.py"],
        DIST + "METADATA": META,
        DIST + "WHEEL": b"Root-Is-Purelib: true\nTag: py3-none-any\n",
        DIST + "licenses/LICENSE": TRACKED["LICENSE"],
        DIST + "entry_points.txt": (
            b"[console_scripts]\ndiffeoforge = df:cli\n\n"
            b"[gui_scripts]\ndiffeoforge-desktop = df:gui\n"
        ),
        **(wheel or {}),
    }
    record = io.StringIO()
    writer = csv.writer(record)
    with zipfile.ZipFile(folder / (NAME + "-py3-none-any.whl"), "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
            row = [name, "sha256=" + digest.decode(), str(len(data))]
            if name == "df.py":
                if record_error == "omit":
                    continue
                if record_error == "duplicate":
                    writer.writerow(row)
                if record_error == "hash":
                    row[1] = "sha256=x"
                if record_error == "size":
                    row[2] = "123"
            writer.writerow(row)
        writer.writerow([DIST + "RECORD", "", ""])
        archive.writestr(DIST + "RECORD", record.getvalue())


def test_pair_matches_saved_commit_without_replacing_evidence(tmp_path, monkeypatch):
    _build(tmp_path)
    record = tmp_path / "receipt.json"
    monkeypatch.setattr(release.subprocess, "check_output", lambda *a, **k: b"first")
    monkeypatch.setattr(release, "_tar_files", lambda _, prefix="", **k:
                        {**TRACKED, "PKG-INFO": META} if prefix else TRACKED)
    args = [str(TOOL), str(tmp_path)]
    monkeypatch.setattr(sys, "argv", [*args, "--save", str(record)])
    release.main()
    before = record.read_bytes()
    assert len(json.loads(before)["artifacts"]) == 2
    with pytest.raises(SystemExit) as failure:
        release.main()
    assert failure.value.code == 1
    monkeypatch.setattr(sys, "argv", [*args, "--match", str(record)])
    release.main()
    monkeypatch.setattr(release.subprocess, "check_output", lambda *a, **k: b"second")
    with pytest.raises(SystemExit) as failure:
        release.main()
    assert failure.value.code == 1
    assert record.read_bytes() == before


@pytest.mark.parametrize("error", ["hash", "size", "omit", "duplicate"])
def test_wheel_record_must_cover_every_member_exactly(tmp_path, error):
    _build(tmp_path, record_error=error)
    with pytest.raises(ValueError, match="RECORD"):
        release.verify(tmp_path, "first", TRACKED)


@pytest.mark.parametrize(("changes", "message"), [
    ({"source": {"docs/example.md": b"changed"}}, "differs from source"),
    ({"source": {"extra/file.dat": b"untracked"}}, "inventory"),
    ({"wheel": {"unlisted.py": b"pass"}}, "inventory"),
    ({"wheel": {"df.py": b"wrong module"}}, "differs from source"),
    ({"wheel": {DIST + "METADATA": META + b"Requires-Dist: other"}}, "differs from source"),
    ({"wheel": {DIST + "licenses/LICENSE": b"different"}}, "differs from source"),
    ({"wheel": {DIST + "entry_points.txt": b"extra"}}, "differs from source"),
    ({"wheel": {DIST + "WHEEL": b"Tag: py3-none-win_amd64"}}, "universal"),
    ({"source": {"PKG-INFO": META + b"Version: 0.1.1\n"}}, "PKG-INFO"),
])
def test_changed_rehashed_distributions_fail(tmp_path, changes, message):
    _build(tmp_path, **changes)
    with pytest.raises(ValueError, match=message):
        release.verify(tmp_path, "first", TRACKED)


@pytest.mark.parametrize("meta", [
    META + b"Requires-Dist: other\n",
    META + b"Provides-Extra: other\n",
    META.replace(b"numpy<3,>=2", b"numpy>=1"),
    META.replace(b"; extra == 'desktop'", b""),
    META.replace(b"Provides-Extra: desktop\n", b""),
])
def test_coordinated_metadata_edits_fail(tmp_path, meta):
    _build(tmp_path, source={"PKG-INFO": meta}, wheel={DIST + "METADATA": meta})
    with pytest.raises(ValueError, match="pyproject.toml"):
        release.verify(tmp_path, "first", TRACKED)


def test_archive_ambiguity_and_missing_tracked_file_fail(tmp_path):
    _build(tmp_path)
    tracked = {**TRACKED, "tools/exercise.py": b"data"}
    with pytest.raises(ValueError, match="missing"):
        release.verify(tmp_path, "first", tracked)
    (tmp_path / "older.whl").touch()
    with pytest.raises(ValueError, match="exactly one"):
        release.verify(tmp_path, "first", TRACKED)
