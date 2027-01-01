"""Check both installer modes without launching Setup, PowerShell or WSL."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
INSTALLER = ROOT / "distribution/windows/DiffeoForge.iss"
SCRIPT = INSTALLER.read_text(encoding="utf-8")
CODE = SCRIPT.split("[Code]", 1)[1]


def test_linux_amd64_runtime_requires_native_windows_x64_and_wsl_install_support():
    platform = SCRIPT.split("SetupArchitecture=x64", 1)[1].split("PrivilegesRequired=", 1)[0]
    bundled, desktop = platform.split("#else")
    assert "#ifdef ReferenceRuntimeArchive" in bundled
    assert "ArchitecturesAllowed=x64os" in bundled and "MinVersion=10.0.19041" in bundled
    assert "ArchitecturesAllowed=x64compatible" in desktop and "MinVersion=10.0.17763" in desktop


def test_bundled_setup_requires_both_licenses_and_a_regular_interactive_user():
    assert "LicenseFile={#LicenseFile}" in SCRIPT
    assert "InfoBeforeFile={#ReferenceRuntimeLicenseFile}" in SCRIPT
    assert "CreateInputOptionPage(wpInfoBefore" in CODE
    assert "RuntimeConsent.Values[0] := False" in CODE
    assert "Result := RuntimeConsent.Values[0]" in CODE
    assert "if WizardSilent or not RuntimeConsent.Values[0] then Exit" in CODE
    assert "PrivilegesRequired=lowest" in SCRIPT
    assert "#ifndef ReferenceRuntimeArchive\nPrivilegesRequiredOverridesAllowed=" in SCRIPT
    assert "#ifdef ReferenceRuntimeArchive\nCloseApplications=no" in SCRIPT
    startup = CODE.split("function InitializeSetup", 1)[1].split("procedure InitializeWizard")[0]
    assert startup.index("if WizardSilent") < startup.index("if IsAdmin") < startup.index(
        "Result := True"
    )


def test_runtime_is_checked_before_copying_the_desktop():
    files = SCRIPT.split("[Files]", 1)[1].split("[Icons]")[0]
    assert files.index("install-reference-runtime.ps1") < files.index("{#BundleDir}")
    assert files.index("dontcopy noencryption nocompression") < files.index("{#BundleDir}")
    assert "GetSHA256OfFile(ReferenceRuntimeArchive)" in SCRIPT
    verify = CODE.split("function VerifyOrImportRuntime", 1)[1].split("PrepareToInstall")[0]
    assert verify.count("ExtractTemporaryFile(") == 2
    assert "if not ExecAndLogOutput(" in verify
    assert r"{sys}\WindowsPowerShell\v1.0\powershell.exe" in verify
    assert "SW_HIDE, ewWaitUntilTerminated, Code, @RuntimeOutput" in verify
    assert "Result := Code" in verify
    assert r"{localappdata}\DiffeoForge\runtimes" in verify
    prepare = CODE.split("function PrepareToInstall", 1)[1]
    assert prepare.index("Code := VerifyOrImportRuntime") < prepare.index("case Code of")
    assert prepare.count("Result := ''") == 1
    assert "0: Result := ''" in prepare
    for symbol, number in [
        ("WslMissing", 10), ("ExistingRuntimeConflict", 11),
        ("ImportFailed", 12), ("InvalidRuntimeInput", 13),
    ]:
        assert f"{symbol} = {number};" in CODE
        assert f"{symbol}: Result := " in prepare
    assert "GetExceptionMessage" in prepare and "{log}" in prepare
    assert "Result := RuntimeDiagnostic" in prepare


def test_only_windows_wsl_can_elevate_after_explicit_opt_in():
    offer = CODE.split("function OfferWsl", 1)[1].split("function VerifyOrImportRuntime")[0]
    assert "WslMissing: Result := OfferWsl" in CODE
    assert r"Wsl := ExpandConstant('{sys}\wsl.exe')" in offer
    assert CODE.count("ShellExec(") == CODE.count("'runas'") == 1
    assert offer.index("if WizardSilent") < offer.index("MB_DEFBUTTON2") < offer.index(
        "<> IDYES then Exit"
    ) < offer.index("ShellExec('runas', Wsl, '--install --no-distribution'")
    assert "(Code <> 0) and (Code <> 3010)" in offer
    assert "WslRequested := True" in offer and "Result := RestartInstructions" in offer
    assert "NeedsRestart := False" in CODE
    for forbidden in ("NeedsRestart := True", "RunOnce", "shutdown", "--unregister"):
        assert forbidden.casefold() not in CODE.casefold()


def test_optional_iscc_syntax_and_wrong_digest(tmp_path):
    """Opt in with a trusted ISCC.exe and a prepared freeze directory containing the GUI."""
    compiler = os.environ.get("DIFFEOFORGE_TEST_ISCC")
    bundle = os.environ.get("DIFFEOFORGE_TEST_FREEZE_DIR")
    if os.name != "nt" or not compiler or not bundle:
        pytest.skip("Set DIFFEOFORGE_TEST_ISCC and DIFFEOFORGE_TEST_FREEZE_DIR on Windows")
    freeze = json.loads((Path(bundle) / "freeze-evidence.json").read_bytes())
    evidence = tmp_path / "compiler inputs"
    evidence.mkdir()
    for name in ("freeze-evidence", "freeze-dependency-metadata", "freeze-sbom.cdx"):
        for suffix in ("json", "sha256"):
            (evidence / f"{name}.{suffix}").write_bytes(b"syntax check")
    archive = evidence / "inert fixture.tar.gz"
    archive.write_bytes(b"not an executable")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    args = [
        compiler, "/O-", f"/DAppVersion={freeze['runtime_packages']['diffeoforge']}",
        "/DSourceCommit=" + "a" * 40, f"/DBundleDir={bundle}", f"/DEvidenceDir={evidence}",
        f"/DLicenseFile={ROOT / 'LICENSE'}", f"/DOutputDir={tmp_path}",
        "/DOutputBaseFilename=syntax-check",
    ]
    runtime = [
        f"/DReferenceRuntimeArchive={archive}",
        f"/DReferenceRuntimeLicenseFile={ROOT / 'LICENSE'}",
    ]
    for defines, success in [
        ([], True),
        ([*runtime, f"/DReferenceRuntimeSha256={digest}"], True),
        ([*runtime, "/DReferenceRuntimeSha256=" + "0" * 64], False),
        (runtime, False),
        ([runtime[0], f"/DReferenceRuntimeSha256={digest}"], False),
    ]:
        result = subprocess.run(
            [*args, *defines, INSTALLER], cwd=tmp_path, capture_output=True,
            timeout=60, check=False, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert (result.returncode == 0) == success, result.stdout + result.stderr
        assert not list(tmp_path.rglob("*.exe"))
