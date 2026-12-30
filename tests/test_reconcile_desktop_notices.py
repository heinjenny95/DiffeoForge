from __future__ import annotations

import base64
import hashlib
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location(
    "notice_review", Path(__file__).parents[1] / "tools/reconcile_desktop_notices.py"
)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def wheel(root, name, text=True):
    info = root / f"{name}-1.dist-info"
    info.mkdir()
    source = root / f"{name}.py"
    source.write_bytes(b"pass\n")
    meta = info / "METADATA"
    meta.write_text(f"Name: {name}\nVersion: 1\n", encoding="utf-8")
    files = [source, meta]
    if text:
        license_file = info / "LICENSE"
        license_file.write_bytes(f"Example {name}".encode())
        files.append(license_file)
    if text == "partial":
        extra = info / "NOTICE"
        extra.write_bytes(b"Example declared")
        files.append(extra)
    with (info / "RECORD").open("w", encoding="utf-8") as stream:
        for path in files:
            sha = base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest())
            stream.write(f"{path.relative_to(root).as_posix()},sha256={sha.decode().rstrip('=')},\n")
    return dict(name=name, version="1", metadata={"sha256": audit.digest(meta)})


def check(root, declarations, modules=("extra",)):
    file = "_internal/license.txt"
    source = root / "declared-1.dist-info" / "LICENSE"
    freeze = dict(bundle=dict(files=[dict(path=file, sha256=audit.digest(source))]),
                  builder={"python": "3"}, source={"commit_sha": "abc"}, entry_points={})
    table = {mod: (str(root / f"{mod}.py"), "PYMODULE") for mod in modules}
    table["namespace"] = ("-", "PYMODULE")
    return audit.reconcile(freeze, dict(packages=declarations), {file: source},
                           {"app": ("abc", table)}, [root])


def test_reconcile_module_only_extra_and_declared_build_dependency(tmp_path):
    dep = wheel(tmp_path, "declared")
    wheel(tmp_path, "extra", text=False)
    build = wheel(tmp_path, "build")
    report = check(tmp_path, [dep, build])
    assert report["outside_sbom"] == ["extra"]
    assert report["declared_without_direct_match"] == ["build"]
    assert report["without_source_text"] == report["observed_without_exact_text"] == ["extra"]
    assert report["unassigned"] == {"files": [], "modules": ["namespace"]}
    assert report["release_authorized"] is False
    assert str(tmp_path) not in str(report)


def test_bundled_font_notice_cannot_hide_missing_package_text(tmp_path):
    dep = wheel(tmp_path, "declared")
    wheel(tmp_path, "extra", text="partial")
    report = check(tmp_path, [dep])
    assert report["observed_without_exact_text"] == []
    assert report["partially_matched_texts"] == {"extra": ["extra-1.dist-info/LICENSE"]}


@pytest.mark.parametrize("file", ["extra.py", "extra-1.dist-info/LICENSE"])
@pytest.mark.parametrize("change", ["delete", "edit"])
def test_missing_or_changed_sources(tmp_path, file, change):
    dep = wheel(tmp_path, "declared")
    wheel(tmp_path, "extra")
    path = tmp_path / file
    if change == "delete":
        path.unlink()
    else:
        path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Missing|mismatch"):
        check(tmp_path, [dep])


def test_metadata_and_duplicate_declaration(tmp_path):
    dep = wheel(tmp_path, "declared")
    with pytest.raises(ValueError, match="Duplicate"):
        check(tmp_path, [dep, dep], ())
    with pytest.raises(ValueError, match="metadata mismatch"):
        check(tmp_path, [dict(dep, version="2")], ())


def test_collected_bytes_and_coverage(tmp_path):
    src = tmp_path / "input.txt"
    src.write_bytes(b"notice")
    table = tmp_path / "COLLECT-00.toc"
    table.write_text(repr(([("output.txt", str(src), "DATA")],)), encoding="utf-8")
    files = {"_internal/output.txt": audit.digest(src)}
    assert audit.file_map(tmp_path, files) == {"_internal/output.txt": src}
    with pytest.raises(ValueError, match="Incomplete"):
        audit.file_map(tmp_path, dict(files, unexpected="123"))
    src.write_bytes(b"other")
    with pytest.raises(ValueError, match="disagree"):
        audit.file_map(tmp_path, files)


def test_archive_must_match_by_digest_and_module_names(tmp_path):
    pyz = tmp_path / "PYZ-00.pyz"
    pyz.write_bytes(b"archive")
    toc = pyz.with_suffix(".toc")
    toc.write_text(repr((None, [("mod", "module.py", "PYMODULE")])), encoding="utf-8")
    embedded = SimpleNamespace(toc={"mod": None})
    archive = SimpleNamespace(toc={"app.pyz": None}, extract=lambda _: b"archive",
                              open_embedded_archive=lambda _: embedded)
    assert audit.module_map(archive, tmp_path)[0] == audit.digest(pyz)
    embedded.toc.clear()
    with pytest.raises(ValueError, match="inventory"):
        audit.module_map(archive, tmp_path)
    pyz.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Missing"):
        audit.module_map(archive, tmp_path)


def test_existing_report_preserved(tmp_path, monkeypatch):
    output = tmp_path / "out.json"
    output.write_bytes(b"existing")
    monkeypatch.setattr(audit, "run", lambda _: {})
    assert audit.main(["a", "b", "c", "--output", str(output), "--freeze-sha256", "a",
                       "--dependency-sha256", "b", "--sbom-sha256", "c"]) == 1
    assert output.read_bytes() == b"existing"

def test_shared_record_matches_each_owner(tmp_path):
    dep = wheel(tmp_path, "declared")
    wheel(tmp_path, "extra")
    record = tmp_path / "declared-1.dist-info" / "RECORD"
    shared = (tmp_path / "extra-1.dist-info" / "RECORD").read_text().splitlines()[0]
    with record.open("a", encoding="utf-8") as stream:
        stream.write(shared + "\n")
    report = check(tmp_path, [dep])
    assert report["shared_records"] == {"extra": ["declared", "extra"]}


def test_script_path_is_normalized(tmp_path):
    packages = tmp_path / "packages"
    packages.mkdir()
    wheel(packages, "extra")
    path = tmp_path / "lib.dll"
    path.write_bytes(b"sample")
    with (packages / "extra-1.dist-info" / "RECORD").open("a", encoding="utf-8") as stream:
        stream.write("../lib.dll,,\n")
    _, owners = audit.packages([packages])
    assert owners[path] == {"extra": None}
