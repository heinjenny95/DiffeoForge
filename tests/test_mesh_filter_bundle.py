"""Runtime inventory contracts for the dedicated PyInstaller mesh worker."""

import ast
import importlib.metadata
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "distribution"


@pytest.fixture
def bundle():
    return runpy.run_path(str(DIST / "mesh_filter_bundle.py"))


def _files(root, names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")


def test_only_mesh_worker_gets_the_bindings_without_pyside_runtime():
    shared = (DIST / "windows/DiffeoForge.spec").read_text(encoding="utf-8")
    assignments = {
        node.targets[0].id: node.value for node in ast.parse(shared).body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
    }
    options = {kw.arg: kw.value for kw in assignments["worker_analysis"].keywords}
    assert ast.unparse(options["binaries"]) == "mesh_binaries"
    assert "mesh_metadata" in ast.unparse(options["datas"])
    assert "PySide6" in ast.unparse(options["excludes"])
    assert ast.literal_eval(options["hiddenimports"]) == []
    assert "pymeshlab" in ast.unparse(assignments["excluded_modules"])
    assert "mesh_modules" in ast.unparse(assignments["worker_pyz"])
    assert "mesh_modules" not in ast.unparse(assignments["desktop_pyz"])
    assert 'copy_metadata("pymeshlab")' in shared
    mac = (DIST / "macos/DiffeoForge.spec").read_text(encoding="utf-8")
    assert mac.index("BUNDLE(") < mac.index('mesh_bundle["install_mac_filters"]')


def test_windows_native_plugins_keep_the_wheel_layout(bundle, tmp_path, monkeypatch):
    root = tmp_path / "pymeshlab"
    _files(root, [
        "pmeshlab.cp312-win_amd64.pyd", "Qt5Gui.dll", "Qt5Core.dll", "Qt5OpenGL.dll",
        "Qt5Widgets.dll", "Qt5Xml.dll", "meshlab-common.dll", "external-glew.dll",
        "lib/plugins/filter_meshing.dll", "lib/plugins/filter_sampling.dll",
        "lib/plugins/filter_select.dll", "lib/plugins/filter_unrelated.dll",
    ])
    runtime = tmp_path / "vcomp140.dll"
    runtime.touch()
    monkeypatch.setattr(importlib.metadata, "files", lambda name: [
        SimpleNamespace(name=runtime.name, locate=lambda: runtime)
    ])
    paths = {Path(folder).as_posix() + "/" + Path(src).name
             for src, folder in bundle["windows_binaries"](root)}
    assert "pymeshlab/vcomp140.dll" in paths
    assert "pymeshlab/Qt5Core.dll" in paths
    assert {p for p in paths if "/plugins/" in p} == {
        "pymeshlab/lib/plugins/filter_meshing.dll",
        "pymeshlab/lib/plugins/filter_sampling.dll",
        "pymeshlab/lib/plugins/filter_select.dll",
    }
    (root / "lib/plugins/filter_select.dll").unlink()
    with pytest.raises(FileNotFoundError, match="filter_select"):
        bundle["windows_binaries"](root)


@pytest.mark.parametrize("machine", ["arm64", "x86_64"])
def test_mac_filters_keep_loader_relative_qt5_and_native_architecture(
    bundle, tmp_path, machine,
):
    root = tmp_path / "PyMeshLab Käfer"
    files = [
        "pmeshlab.cpython-312-darwin.so", "PlugIns/libfilter_meshing.so",
        "PlugIns/libfilter_sampling.so", "PlugIns/libfilter_select.so",
        "Frameworks/libmeshlab-common.dylib", "Frameworks/libexternal-glew.dylib",
        "Frameworks/libomp.dylib",
    ]
    for qt in ("QtCore", "QtGui", "QtNetwork", "QtOpenGL", "QtWidgets", "QtXml"):
        base = f"Frameworks/{qt}.framework/Versions/5"
        files += [f"{base}/{qt}", f"{base}/Resources/Info.plist"]
    if machine == "arm64":
        files += [f"Frameworks/lib{lib}.dylib" for lib in (
            "glib-2.0.0", "gthread-2.0.0", "intl.8", "md4c.0", "pcre2-16.0",
            "pcre2-8.0", "png16.16", "zstd.1",
        )]
    _files(root, files)
    assert set(bundle["mac_native_files"](root, machine)) == {root / name for name in files}
    (root / "Frameworks/libomp.dylib").unlink()
    with pytest.raises(FileNotFoundError, match="libomp"):
        bundle["mac_native_files"](root, machine)


def test_native_wheel_license_and_version_reach_cyclonedx(bundle):
    from diffeoforge.desktop import dependency_metadata_evidence as dependency
    from diffeoforge.desktop import freeze_evidence, sbom

    root, modules = bundle["mesh_package"]()
    assert root.name == "pymeshlab"
    assert all(Path(path).is_file() for _, path, _ in modules)
    assert "pymeshlab" in freeze_evidence._PACKAGE_DISTRIBUTIONS
    record = dependency._package_record("pymeshlab", "2025.7.post1")
    assert record["license_files"] and not record["unresolved_declared_license_files"]
    component = sbom._package_component(record, is_spdx_expression=lambda _: False)
    assert component["name"] == "pymeshlab" and component["version"] == "2025.7.post1"
    assert any(p["name"].endswith("license-file-record") for p in component["properties"])
    assert (DIST / "third-party/PyMeshLab-NOTICE.txt").is_file()
