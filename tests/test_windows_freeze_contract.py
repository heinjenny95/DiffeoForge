from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
WINDOWS = ROOT / "distribution" / "windows"
WORKFLOW = ROOT / ".github" / "workflows" / "windows-freeze-evidence.yml"


def test_setup_uses_the_desktop_executable_version() -> None:
    config = (WINDOWS / "DiffeoForge.iss").read_text(encoding="utf-8")
    assert "GetFileProductVersionString(DesktopExecutable) != AppVersion" in config
    assert "VersionInfoVersion={#GetVersionNumbersString(DesktopExecutable)}" in config
    assert "VersionInfoProductVersion={#GetVersionNumbersString(DesktopExecutable)}" in config
    spec = (WINDOWS / "DiffeoForge.spec").read_text(encoding="utf-8")
    assert spec.count("_executable = executable(") == 5
    assert 'runpy.run_path(str(source / "diffeoforge" / "__init__.py"))' in spec
    assert 'name, metadata["__version__"], metadata["display_version"]()' in spec


def test_windows_version_fields_reject_ambiguous_or_truncated_numbers() -> None:
    numbers = runpy.run_path(str(WINDOWS / "version_info.py"))["version_numbers"]
    assert numbers("0.0.0.dev300") == (0, 0, 0, 300)
    assert numbers("1.0.0") == (1, 0, 0, 0)
    for version in ("1.0.0+local", "1.0", "0.0.0.dev65536", "65536.0.0"):
        with pytest.raises(ValueError):
            numbers(version)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PE version resource")
@pytest.mark.parametrize("version,private", [("1.0.0", False), ("0.0.0.dev300", True)])
def test_frozen_executable_version_resource(version: str, private: bool) -> None:
    win = pytest.importorskip("PyInstaller.utils.win32.versioninfo")
    build = runpy.run_path(str(WINDOWS / "version_info.py"))["executable_version"]
    metadata = runpy.run_path(str(ROOT / "src/diffeoforge/__init__.py"))
    for name in ("DiffeoForge", "DiffeoForgeWorker"):
        info = win.VSVersionInfo()
        info.fromRaw(build(name, version, metadata["display_version"](version)).toRaw())
        fields = {item.name: item.val for item in info.kids[0].kids[0].kids}
        assert fields["FileVersion"] == fields["ProductVersion"] == version
        assert fields["OriginalFilename"] == name + ".exe"
        assert ("Private Alpha" in fields["FileDescription"]) == private
        assert bool(info.ffi.fileFlags & 2) == private
        assert info.ffi.fileVersionMS == info.ffi.productVersionMS == (0 if private else 65536)
        assert info.ffi.fileVersionLS == info.ffi.productVersionLS == (300 if private else 0)


def test_windows_builder_scripts_have_checkout_stable_line_endings() -> None:
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")

    assert "*.ps1 text eol=lf" in attributes
    assert "*.iss text eol=lf" in attributes


def test_windows_evidence_builder_is_explicitly_pinned_and_onedir() -> None:
    requirements = (WINDOWS / "freeze-requirements.txt").read_text(encoding="utf-8")
    spec = (WINDOWS / "DiffeoForge.spec").read_text(encoding="utf-8")

    meaningful_requirements = [
        line for line in requirements.splitlines() if line and not line.startswith("#")
    ]
    assert meaningful_requirements == ["PyInstaller==6.21.0", "pymeshlab==2025.7.post1"]
    assert 'name="DiffeoForge"' in spec
    assert 'name="DiffeoForgeWorker"' in spec
    assert 'name="DiffeoForgeReferenceWorker"' in spec
    assert 'name="DiffeoForgeReferencePreparationWorker"' in spec
    assert 'name="DiffeoForgeReferenceExecutionWorker"' in spec
    assert "console=False" in spec
    assert "console=True" in spec
    assert "bundle = COLLECT(" in spec
    assert "onefile" not in spec.lower()


def test_windows_freeze_excludes_and_audits_builder_only_sbom_modules() -> None:
    spec = (WINDOWS / "DiffeoForge.spec").read_text(encoding="utf-8")

    expected_prefixes = (
        "boolean",
        "cyclonedx",
        "defusedxml",
        "diffeoforge.desktop.inno_portable_toolchain_evidence",
        "diffeoforge.desktop.inno_signature_evidence",
        "diffeoforge.desktop.inno_toolchain_evidence",
        "diffeoforge.desktop.installer_build_evidence",
        "diffeoforge.desktop.installer_installation_evidence",
        "diffeoforge.desktop.installer_plan",
        "diffeoforge.desktop.sbom",
        "license_expression",
        "packageurl",
        "py_serializable",
        "sortedcontainers",
    )
    for prefix in expected_prefixes:
        assert f'    "{prefix}",' in spec

    assert "if not is_builder_only_module(module_name)" in spec
    assert "*builder_only_module_prefixes" in spec
    assert "for module_name, *_ in analysis.pure" in spec
    assert "contains builder-only modules" in spec
    assert spec.count("assert_builder_only_modules_absent(") == 6
    compile(spec, str(WINDOWS / "DiffeoForge.spec"), "exec")


def test_windows_freeze_has_separate_desktop_and_pipe_worker_entry_points() -> None:
    desktop = (WINDOWS / "diffeoforge_desktop.py").read_text(encoding="utf-8")
    worker = (WINDOWS / "diffeoforge_worker.py").read_text(encoding="utf-8")
    reference_worker = (WINDOWS / "diffeoforge_reference_worker.py").read_text(
        encoding="utf-8"
    )
    preparation_worker = (
        WINDOWS / "diffeoforge_reference_preparation_worker.py"
    ).read_text(encoding="utf-8")
    execution_worker = (
        WINDOWS / "diffeoforge_reference_execution_worker.py"
    ).read_text(encoding="utf-8")
    build = (WINDOWS / "build-evidence.ps1").read_text(encoding="utf-8")

    assert "diffeoforge.desktop.app import main" in desktop
    assert "diffeoforge.mesh_filter_worker import main" in worker
    assert "diffeoforge.desktop.reference_worker_harness import main" in reference_worker
    assert (
        "diffeoforge.desktop.reference_preparation_worker_harness import ("
        in preparation_worker
    )
    assert "main," in preparation_worker
    assert "diffeoforge.desktop.reference_execution_worker import _process_main" in (
        execution_worker
    )
    assert "$gitExecutable status --porcelain=v1 --untracked-files=all" in build
    assert build.count("Select-Object -First 1") >= 2
    assert "$originalPath = $env:PATH" in build
    assert "$env:PATH = $controlledPath" in build
    assert "$env:PATH = $originalPath" in build
    assert "[Environment]::SystemDirectory" in build
    assert "$pythonExecutable -m PyInstaller" in build
    assert "--mesh-filter-worker --help" not in build
    assert "--source-commit $commit --mesh-filter-probe" in build
    assert "desktop_bundle_evidence.py verify $bundle --require-mesh-filter-probe" in build
    assert "DiffeoForgeReferenceWorker.exe" in build
    assert "DiffeoForgeReferencePreparationWorker.exe" in build
    assert "DiffeoForgeReferenceExecutionWorker.exe" in build
    assert "smoke_frozen_reference_worker.py" in build
    assert "audit_frozen_reference_parent_death.py" in build
    assert "audit_frozen_reference_preparation_parent_death.py" in build
    assert "smoke_frozen_reference_preparation_worker.py" in build
    assert "smoke_frozen_reference_execution_worker.py" in build
    assert "--execution" in build
    assert "PreparationApprovalSha256" in build
    assert "reference-plan-approval-verify" in build
    assert "Preparation approval does not match" in build
    assert "hard-parent-death audit failed" in build
    assert build.index("audit_frozen_reference_preparation_parent_death.py") < (
        build.index("smoke_frozen_reference_preparation_worker.py")
    )
    assert "desktop_bundle_evidence.py create" in build
    assert "desktop_bundle_evidence.py verify" in build


def test_windows_freeze_workflow_is_manual_pinned_and_evidence_only() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)

    assert set(workflow["on"]) == {"workflow_dispatch"}
    target = workflow["on"]["workflow_dispatch"]["inputs"]["target"]
    assert target["type"] == "choice"
    assert target["default"] == "windows"
    assert target["options"] == ["windows", "macos-probe", "macos", "macos-verify"]
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["freeze-evidence"]
    assert job["if"] == "${{ inputs.target == 'windows' || inputs.target == '' }}"
    assert job["runs-on"] == "windows-latest"
    assert job["timeout-minutes"] == "60"
    assert job["env"] == {"PYTHONUTF8": "1", "QT_QPA_PLATFORM": "offscreen"}

    steps = job["steps"]
    assert [step.get("uses") for step in steps if "uses" in step] == [
        "actions/checkout@9c091bb21b7c1c1d1991bb908d89e4e9dddfe3e0",
        "actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1",
        "actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a",
    ]
    install = next(step["run"] for step in steps if step["name"].startswith("Install"))
    assert (
        'python -m pip install -e ".[dev,desktop,sbom-builder]"'
        in install
    )
    assert "distribution/windows/freeze-requirements.txt" in install
    assert "PyInstaller.__version__ == '6.21.0'" in install
    assert "modern-engine" not in install

    build = next(step["run"] for step in steps if step["name"].startswith("Build"))
    assert '$env:RUNNER_TEMP "DiffeoForge Freeze K\u00e4fer"' in build
    assert "clean-runner-preparation" in build
    assert "PreparationApprovalSha256 = $approvalSha256" in build
    assert "minimal-modern-atlas" not in build
    assert "distribution/windows/build-evidence.ps1" in build
    assert "tools/desktop_bundle_evidence.py verify $bundle --require-mesh-filter-probe" in build
    assert build.count("Copy-Item -LiteralPath (Join-Path $bundle") == 2
    assert '"freeze-evidence.json"' in build
    assert '"freeze-evidence.sha256"' in build
    assert "tools/desktop_dependency_metadata_evidence.py create" in build
    assert "tools/desktop_dependency_metadata_evidence.py verify" in build
    assert '"freeze-dependency-metadata.json"' in build
    assert '"freeze-dependency-metadata.sha256"' in build
    assert "--expect-freeze-evidence-sha256 $observed" in build
    assert "tools/desktop_sbom.py create" in build
    assert "tools/desktop_sbom.py verify" in build
    assert '"freeze-sbom.cdx.json"' in build
    assert '"freeze-sbom.cdx.sha256"' in build
    assert "--expect-dependency-evidence-sha256 $dependencyObserved" in build
    assert "--expect-sbom-sha256 $sbomObserved" in build
    assert "uploadedEntries.Count -ne 6" in build
    assert "uploadedFiles.Count -ne 6" in build
    assert "unsafeUploadEntries.Count -ne 0" in build
    assert "[IO.FileAttributes]::ReparsePoint" in build
    assert "Compare-Object $expectedUploadNames $observedUploadNames" in build
    assert "exactly the six approved files" in build
    assert "Copied freeze evidence does not match its SHA-256 sidecar" in build
    assert "Independent CycloneDX SBOM verification failed" in build
    assert '"- SBOM composition: $($sbom.compositions[0].aggregate)"' in build
    assert "License/redistribution review: not reviewed" in build
    assert "three evidence files and three sidecars only" in build

    upload = next(step for step in steps if step["name"] == "Upload exact evidence only")
    assert upload["with"] == {
        "name": "windows-freeze-evidence-${{ github.sha }}",
        "path": "${{ env.FREEZE_EVIDENCE_UPLOAD }}",
        "if-no-files-found": "error",
        "retention-days": "14",
        "compression-level": "0",
    }
    assert "windows-freeze-dist" not in upload["with"]["path"]
