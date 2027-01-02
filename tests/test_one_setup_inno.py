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
    assert "ButtonInstall=&Agree and install" in SCRIPT
    assert "WizardForm.LicenseMemo.Lines.Text" in CODE
    assert "WizardForm.InfoBeforeMemo.Lines.Text" in CODE
    assert "if WizardSilent or not TermsAccepted or not TermsShown then Exit" in CODE
    assert "Result := TermsShown and not WizardSilent" in CODE
    assert CODE.count("TermsAccepted := True") == 2  # Ready click and verified restart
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
    verify = CODE.split("function VerifyOrImportRuntime", 1)[1].split("procedure GPUOutput")[0]
    assert verify.count("ExtractTemporaryFile(") == 2
    assert "if not ExecAndLogOutput(" in verify
    assert r"{sys}\WindowsPowerShell\v1.0\powershell.exe" in verify
    assert "SW_HIDE, ewWaitUntilTerminated, Code, @RuntimeOutput" in verify
    assert "Result := Code" in verify
    assert r"{localappdata}\DiffeoForge\runtimes" in verify
    prepare = CODE.split("function PrepareToInstall", 1)[1]
    assert prepare.index("Code := VerifyOrImportRuntime") < prepare.index("case Code of")
    assert prepare.count("Result := ''") == 1
    assert "0: begin\n        Result := '';\n        TryOptionalGPU;" in prepare
    assert prepare.count("TryOptionalGPU") == 1
    gpu = CODE.split("procedure TryOptionalGPU;", 1)[1].split("procedure KernelOutput")[0]
    assert gpu.index("WizardIsTaskSelected('skipgpu')") < gpu.index("ExecAndLogOutput(")
    assert "except" in gpu and "GPUOutcome := 'check'" in gpu
    for symbol, number in [
        ("WslMissing", 10), ("ExistingRuntimeConflict", 11),
        ("ImportFailed", 12), ("InvalidRuntimeInput", 13), ("PlatformDisabled", 14),
        ("MissingComputeService", 15),
    ]:
        assert f"{symbol} = {number};" in CODE
        assert f"{symbol}: Result := " in prepare
    assert "GetExceptionMessage" in prepare and "{log}" in prepare
    assert "Result := RuntimeDiagnostic" in prepare


def test_automatic_setup_prepares_local_kernels_after_selecting_the_engine():
    files = SCRIPT.split("[Files]", 1)[1].split("[Icons]", 1)[0]
    automatic = files.split("#ifdef CudaLicenseFile", 1)[1].split("#endif", 1)[0]
    assert 'Source: "warm-kernels.py"; Flags: dontcopy noencryption' in automatic
    assert files.index("warm-kernels.py") < files.index("{#ReferenceRuntimeArchive}")
    prepare = CODE.split("function PrepareToInstall", 1)[1]
    assert prepare.count("PrepareKernels;") == 1
    assert prepare.index("TryOptionalGPU;") < prepare.index("PrepareKernels;") < prepare.index(
        "WslMissing:"
    )
    kernel = CODE.split("procedure PrepareKernels;", 1)[1].split("function RequiredBytes", 1)[0]
    assert kernel.index("#ifdef CudaLicenseFile") < kernel.index("ExecAndLogOutput(")
    assert r"{sys}\wsl.exe" in kernel
    assert "SW_HIDE, ewWaitUntilTerminated" in kernel and "@KernelOutput" in kernel
    progress = CODE.split("procedure KernelOutput", 1)[1].split("procedure PrepareKernels;", 1)[0]
    assert "Pos('DF_PROGRESS=', Line) = 1" in progress and "RuntimeProgress.SetText" in progress


def test_only_confirmed_windows_prerequisites_can_elevate_after_explicit_opt_in():
    offer = CODE.split("function OfferWindowsStep", 1)[1].split("function VerifyOrImportRuntime")[0]
    assert "WslMissing: Result := OfferWindowsStep(1)" in CODE
    assert "PlatformDisabled: Result := OfferWindowsStep(2)" in CODE
    assert r"Tool := ExpandConstant('{sys}\wsl.exe')" in offer
    assert r"Tool := ExpandConstant('{sys}\dism.exe')" in offer
    assert "Args := '--install --no-distribution';" in offer
    dism = "/Online /Enable-Feature /FeatureName:VirtualMachinePlatform /All /NoRestart"
    assert f"Args := '{dism}';" in offer
    assert "WslUpdateNeeded = 16;" in CODE
    assert "if Code = WslUpdateNeeded then begin" in CODE
    assert "Args := '--update';" in offer
    assert "if Result = '' then Code := VerifyOrImportRuntime;" in CODE
    assert CODE.count("ShellExec(") == 2
    assert CODE.count("'runas'") == offer.count("ShellExec(") == 1
    assert "ShellExec('open', 'ms-settings:windowsupdate'," in CODE
    assert "SW_HIDE, ewWaitUntilTerminated" in offer
    assert "wsl --" not in CODE.lower()
    assert offer.index("(StepsDone and Step)") < offer.index("if WizardSilent")
    assert offer.index("if WizardSilent") < offer.index("MB_DEFBUTTON2") < offer.index(
        "<> IDYES then Exit"
    ) < offer.index("ShellExec('runas', Tool, Args,")
    assert "(Code <> 0) and (Code <> 3010)" in offer
    assert offer.index("(Code <> 0)") < offer.index("PendingRestart := True")
    assert "if PendingRestart then begin\n      NeedsRestart := True;" in CODE
    for forbidden in ("shutdown", "Restart-Computer", "ExitWindowsEx", "--unregister", "HKLM"):
        assert forbidden.casefold() not in CODE.casefold()


def test_resume_is_one_use_and_limited_to_the_previous_interactive_setup():
    assert "WizardForm.PreparingErrorBitmapImage.Visible := False" in CODE
    assert "WizardForm.PreparingNoRadio.Checked := True" in CODE
    assert "ManualRestart := HasSwitch('/NORESTART')" in CODE
    assert "Saved and WizardForm.PreparingYesRadio.Checked and CanReopen" in CODE
    assert CODE.count("RegWriteStringValue(HKCU, OnceKey") == 1
    assert "not RegValueExists(HKCU, OnceKey, OnceName)" in CODE
    assert "Length(ResumeCommand) <= 260" in CODE
    assert "if HasSwitch('/DFResume') and not Resuming then Result := False" in CODE
    read = CODE.split("function LoadChoices", 1)[1].split("function InitializeSetup")[0]
    assert read.index("GetSHA256OfFile") < read.index("RegDeleteValue(") < read.index(
        "Resuming := True"
    )
    save = CODE.split("function SaveChoices", 1)[1].split("function LoadChoices")[0]
    assert "not TermsAccepted" in save
    assert "WizardDirValue" in save and "WizardGroupValue" in save
    assert "WizardNoIcons" in save and "WizardIsTaskSelected('desktopicon')" in save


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
    automatic = [*runtime, f"/DReferenceRuntimeSha256={digest}",
                 f"/DCudaLicenseFile={ROOT / 'LICENSE'}", f"/DRuntimeTermsFile={ROOT / 'LICENSE'}"]
    for defines, success in [
        ([], True),
        ([*runtime, f"/DReferenceRuntimeSha256={digest}"], True),
        ([*automatic, "/DSetupRevision=r6", "/DDesktopPayloadBytes=698000000"], True),
        ([*automatic, "/DSetupRevision=r6"], False),
        ([*automatic, "/DDesktopPayloadBytes=698000000"], False),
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
