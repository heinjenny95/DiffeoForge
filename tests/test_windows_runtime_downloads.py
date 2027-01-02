"""Offline checks for the WSL reference-runtime input fetcher."""

import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools/windows_runtime"))
    import fetch_locked

    return fetch_locked


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value).encode()


def test_offline_locks_keep_all_hashes_and_reject_other_origins(tool):
    import prepare_inputs

    text = (tool.LOCKS / "requirements-deformetrica-4.3.0-cpu.lock").read_text(
        encoding="utf-8"
    )
    local = prepare_inputs.local_lock(text)
    assert "torch==1.6.0+cpu" in local
    assert "torchvision==0.7.0+cpu" in local
    assert "://" not in local
    assert [s for s in local.split() if s.startswith("--hash=")] == [
        s for s in text.split() if s.startswith("--hash=")
    ]
    with pytest.raises(ValueError, match="network dependency"):
        prepare_inputs.local_lock(text.replace("download.pytorch.org", "example.invalid"))


def test_installer_rejects_modified_freeze_and_untracked_files(tool, tmp_path):
    import compile_setup

    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "main.exe").write_bytes(b"main")
    evidence = {"directory": str(tmp_path)}
    source = {"commit_sha": "1" * 40, "application_version": "1.0.0rc1"}
    freeze = {
        "source": source,
        "runtime_packages": {"diffeoforge": source["application_version"]},
        "bundle": {"files": [{"path": "main.exe", "sha256": sha(b"main")}]},
    }
    for name, field, contents in (
        ("freeze-evidence", "freeze_evidence_sha256", encoded(freeze)),
        ("freeze-dependency-metadata", "dependency_evidence_sha256", b"{}"),
        ("freeze-sbom.cdx", "sbom_sha256", b"{}"),
    ):
        evidence[field] = sha(contents)
        for folder in ([tmp_path, bundle] if name == "freeze-evidence" else [tmp_path]):
            (folder / f"{name}.json").write_bytes(contents)
            (folder / f"{name}.sha256").write_text(sha(contents))
    inputs = {
        "directory": str(bundle),
        "freeze_evidence_sha256": evidence["freeze_evidence_sha256"],
    }
    plan = {"source": source, "inputs": {"evidence": evidence, "bundle": inputs}}
    assert compile_setup.check_freeze(plan) == sum(
        p.stat().st_size for p in tmp_path.rglob("*") if p.is_file()
    )
    (bundle / "extra").write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="Untracked desktop file"):
        compile_setup.check_freeze(plan)
    (bundle / "extra").unlink()
    (bundle / "main.exe").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Integrity"):
        compile_setup.check_freeze(plan)


def test_automatic_installer_revision_and_disk_check(tool, tmp_path, monkeypatch):
    from types import SimpleNamespace

    import compile_setup

    output = tmp_path / "output"
    name = "DiffeoForge-1.0.0rc1-Windows-x64-Auto-with-Deformetrica-Setup-r7.exe"
    fixture = tmp_path / "fixture"
    fixture.write_bytes(b"fixture")
    digest = sha(fixture.read_bytes())
    plan = tmp_path / "plan.json"
    plan.write_bytes(encoded({
        "source": {"commit_sha": "1" * 40, "application_version": "1.0.0rc1"},
        "inputs": {
            "bundle": {"directory": str(tmp_path)}, "evidence": {"directory": str(tmp_path)},
            "license": {"path": str(fixture), "sha256": digest},
        },
    }))
    monkeypatch.setattr(compile_setup, "LICENSE", digest)
    monkeypatch.setattr(compile_setup, "CUDA_LICENSE", digest)
    monkeypatch.setattr(compile_setup, "check_freeze", lambda _: 1234)
    helper = compile_setup.SETUP.with_name("install-reference-runtime.ps1")
    footprint = 1234 + helper.stat().st_size + 3 * fixture.stat().st_size

    def fake_compiler(command, **kwargs):
        assert "/DSetupRevision=r7" in command
        assert f"/DOutputBaseFilename={name[:-4]}" in command
        assert f"/DDesktopPayloadBytes={footprint}" in command
        (output / name).write_bytes(b"fixture")

    monkeypatch.setattr(compile_setup.subprocess, "run", fake_compiler)
    compile_setup.compile_setup(SimpleNamespace(
        plan=plan, plan_sha256=sha(plan.read_bytes()), compiler=fixture, compiler_sha256=digest,
        archive=fixture, runtime_sha256=digest, license=fixture, cuda_license=fixture,
        output=output,
    ))
    result = json.loads((output / "build.json").read_bytes())
    assert result["setup_revision"] == "r7" and result["filename"] == name
    assert result["desktop_payload_bytes"] == footprint
    for script in ("install-gpu.py", "warm-kernels.py"):
        payload = compile_setup.SETUP.with_name(script).read_bytes()
        assert result["packaging"][script] == sha(payload)


def test_source_pins_include_literal_cpu_wheel_names(tool, tmp_path, monkeypatch):
    dockerfile = (tool.LOCKS / "Dockerfile").read_text(encoding="utf-8")
    assert f"FROM python:3.8.20@sha256:{tool.INDEX}" in dockerfile.splitlines()
    pins = tool.python_locks()
    assert len(pins) == 33  # NumPy is shared between the two install steps.
    seen = []

    def request(url):
        seen.append(url)
        return io.BytesIO(b"cpu")

    monkeypatch.setattr(tool, "download", request)
    direct = [spec for spec in pins if " @ " in spec]
    names = {tool.fetch_package(tmp_path, spec, sha(b"cpu")).name for spec in direct}
    assert names == {
        "torch-1.6.0+cpu-cp38-cp38-linux_x86_64.whl",
        "torchvision-0.7.0+cpu-cp38-cp38-linux_x86_64.whl",
    }
    assert len(seen) == 2 and all("%2Bcpu" in url for url in seen)


def test_locked_inputs_can_be_rechecked_fully_offline(tool, tmp_path, monkeypatch):
    data = io.BytesIO()
    license_text = b"Original license\r\n"
    with ZipFile(data, "w") as archive:
        archive.writestr("deformetrica-4.3.0.dist-info/LICENSE.txt", license_text)
    wheel = data.getvalue()
    name = "deformetrica-4.3.0-py3-none-any.whl"
    url = "https://files.pythonhosted.org/" + name
    row = {"filename": name, "url": url, "digests": {"sha256": sha(wheel)}}
    blob = b"layer"
    manifest = encoded({"layers": [{"digest": "sha256:" + sha(blob)}]})
    item = {
        "digest": "sha256:" + sha(manifest),
        "platform": {"os": "linux", "architecture": "amd64"},
    }
    index = encoded({"manifests": [item]})
    deb = "pool/main/a/abc/abc_1_amd64.deb"
    (tmp_path / "debian.json").write_bytes(encoded({deb: sha(b"abc")}))
    monkeypatch.setattr(tool, "HERE", tmp_path)
    monkeypatch.setattr(tool, "BASE", sha(manifest))
    monkeypatch.setattr(tool, "INDEX", sha(index))
    monkeypatch.setattr(tool, "LICENSE", sha(license_text))
    monkeypatch.setattr(tool, "python_locks", lambda: {"deformetrica==4.3.0": sha(wheel)})
    files = {
        "https://pypi.org/pypi/deformetrica/4.3.0/json": encoded({"urls": [row]}),
        url: wheel,
        "https://deb.debian.org/debian/" + deb: b"abc",
        tool.REGISTRY + "manifests/sha256:" + sha(index): index,
        tool.REGISTRY + "manifests/sha256:" + sha(manifest): manifest,
        tool.REGISTRY + "blobs/sha256:" + sha(blob): blob,
    }
    monkeypatch.setattr(tool, "download", lambda url: io.BytesIO(files.pop(url)))
    work = tmp_path / "cache"
    tool.fetch(work)
    assert not files
    assert (work / "DEFORMETRICA-LICENSE.txt").read_bytes() == license_text
    tool.fetch(work)  # No token exchange or package-index request.

    checked = [p for p in work.rglob("*") if p.is_file()]
    assert len(checked) == 6
    for target in checked:
        original = target.read_bytes()
        target.write_bytes(b"corrupt")
        with pytest.raises(ValueError, match="Integrity"):
            tool.fetch(work)
        assert target.read_bytes() == b"corrupt"
        target.write_bytes(original)


@pytest.mark.parametrize(
    "filename,url",
    [
        ("../escape.tar.gz", "https://files.pythonhosted.org/escape.tar.gz"),
        ("GPUtil-1.4.0.tar.gz", "https://files.pythonhosted.org.invalid/f.tar.gz"),
    ],
)
def test_untrusted_index_cannot_redirect_or_name_an_output(
    tool, tmp_path, monkeypatch, filename, url
):
    row = {"filename": filename, "url": url, "digests": {"sha256": sha(b"data")}}
    monkeypatch.setattr(tool, "download", lambda _: io.BytesIO(encoded({"urls": [row]})))
    with pytest.raises(ValueError, match="Unexpected PyPI"):
        tool.fetch_package(tmp_path, "GPUtil==1.4.0", sha(b"data"))
    assert not list(tmp_path.iterdir())


def test_bad_download_never_becomes_a_cached_file(tool, tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "download", lambda _: io.BytesIO(b"partial"))
    with pytest.raises(ValueError, match="Integrity"):
        tool.obtain(tmp_path / "a.deb", sha(b"complete"), "https://example.org/a.deb")
    assert not list(tmp_path.iterdir())


def test_registry_authorization_is_not_forwarded(tool, monkeypatch):
    monkeypatch.setattr(tool, "registry_token", lambda: "test-token")
    monkeypatch.setattr(tool.OPENER, "open", lambda req, timeout: req)
    request = tool.download(tool.REGISTRY + "blobs/sha256:" + "1" * 64)
    assert request.get_header("Authorization") == "Bearer test-token"
    redirect = tool.HTTPSRedirect().redirect_request
    cdn = redirect(request, None, 307, "", {}, "https://cdn.example.org/file")
    assert not cdn.has_header("Authorization")
    with pytest.raises(ValueError, match="Non-HTTPS"):
        redirect(request, None, 307, "", {}, "http://cdn.example.org/file")
