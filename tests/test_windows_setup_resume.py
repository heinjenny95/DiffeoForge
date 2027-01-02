"""Exercise the actual Pascal wizard logic with an in-memory registry and no payload.

The test executable contains no installation or restart steps. It exits from
the Ready page before installing anything. It cannot elevate or change WSL.
"""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = (ROOT / "distribution/windows/DiffeoForge.iss").read_text(encoding="utf-8")
SETUP = (
    r"""
[Setup]
AppName=DF resume test
AppVersion=1
DefaultDirName={tmp}\DiffeoForge
DefaultGroupName=DiffeoForge
UsePreviousAppDir=no
UsePreviousGroup=no
UsePreviousTasks=no
PrivilegesRequired=lowest
Uninstallable=no
SetupArchitecture=x64
OutputBaseFilename=probe
OutputDir=.
LicenseFile=desktop.txt
InfoBeforeFile=engine.txt
DisableDirPage=no
WizardSizePercent=115
"""
    + "[Messages]"
    + SCRIPT.split("[Messages]", 1)[1].split("#endif", 1)[0]
    + r"""
[Tasks]
Name: "desktopicon"; Description: "Test shortcut"; Flags: unchecked
Name: "skipgpu"; Description: "Skip GPU"; Flags: unchecked
[Code]
var
  Receipt, QueuedCommand: String;
  SimulatedUptime: Int64;
  SimulatedTime: Int64;
  SimulatedSilent: Boolean;
  Posted: Integer;
  CheckCount, FirstCode, NextCode, LastOffer, OfferCount: Integer;
  KernelCalls, KernelExit: Integer;
  ProbeMode, ProbeArgs, ProbeFile: String;
  OmitKernelMarker: Boolean;

function FakeQuery(Root: Integer; Key, Name: String; var Value: String): Boolean;
begin
  Value := Receipt;
  Result := Value <> '';
end;

function FakeExists(Root: Integer; Key, Name: String): Boolean;
begin
  Result := QueuedCommand <> '';
end;

function FakeWrite(Root: Integer; Key, Name, Value: String): Boolean;
begin
  if Name = 'WindowsCPU' then Receipt := Value
  else QueuedCommand := Value;
  Result := True;
end;

function FakeDelete(Root: Integer; Key, Name: String): Boolean;
begin
  Receipt := '';
  Result := True;
end;

function FakeMessage(Text: String; Kind: TMsgBoxType; Buttons: Integer): Integer;
begin
  Result := IDNO;
end;

procedure Check(Condition: Boolean; Reason: String);
begin
  if not Condition then begin
    SaveStringToFile(ExpandConstant('{src}\test.txt'), Reason, False);
    Abort;
  end;
end;
"""
)

CHECKS = r"""
procedure InitializeWizard;
begin
  ConfigureWizard;
end;

function NextButtonClick(PageID: Integer): Boolean;
var
  Good, InitialDir: String;
begin
  Result := PageID <> wpReady;
  if Result then Exit;
  SimulatedTime := NowSeconds;
  Check(SimulatedTime > 0, 'clock');
  Check(not SaveChoices, 'no pending restart');
  PendingRestart := True;
  StepsDone := 1;
  Check(not SaveChoices, 'missing consent');
  Check(TestNext(wpReady) and TermsAccepted, 'both agreements');
  InitialDir := ExpandConstant('{tmp}\My custom path');
  WizardForm.DirEdit.Text := InitialDir;
  WizardForm.GroupEdit.Text := 'My group';
  WizardSelectTasks('desktopicon,skipgpu');
  Check(WizardIsTaskSelected('desktopicon'), 'select shortcut');
  SimulatedSilent := True;
  Check(not SaveChoices, 'silent');
  SimulatedSilent := False;
  SetTestPage(wpPreparing);
  Check(not WizardForm.PreparingYesRadio.Checked, 'reboot default');
  Check(WizardForm.PreparingNoRadio.Checked, 'later default');
  Check(not WizardForm.PreparingErrorBitmapImage.Visible, 'expected restart icon');
  Check(RememberRestart and (Receipt <> '') and (QueuedCommand = ''), 'manual restart');
  Good := Receipt;
  Check(Pos(InitialDir, Good) > 0, 'directory');
  Receipt := Good + 'X';
  Check(LoadChoices and not Resuming, 'tampered receipt');
  Receipt := Good;
  SimulatedTime := SimulatedTime + 259201;
  Check(LoadChoices and not Resuming, 'expired receipt');
  SimulatedTime := SimulatedTime - 259201;
  SimulatedUptime := 100000;
  Check(not LoadChoices and not Resuming and (Receipt = Good), 'same boot');
  WizardForm.PreparingYesRadio.Checked := True;
  ManualRestart := True;
  Check(not CanReopen, 'no-restart switch');
  ManualRestart := False;
  Check(RememberRestart and (QueuedCommand = ResumeCommand), 'opted in');
  Check(not CanReopen, 'conflicting command');
  SimulatedUptime := 5000;
  SimulatedTime := SimulatedTime + 100;
  WizardForm.DirEdit.Text := ExpandConstant('{tmp}\other');
  WizardForm.GroupEdit.Text := 'other';
  WizardSelectTasks('!desktopicon,!skipgpu');
  TermsAccepted := False;
  Check(LoadChoices and Resuming and (Receipt = ''), 'resume and consume');
  RestoreChoices;
  Check(SkipTestPage(wpSelectTasks), 'skip restored tasks');
  Check(TermsAccepted, 'restore licenses');
  Check((WizardDirValue = InitialDir) and (WizardGroupValue = 'My group'), 'restore path');
  Check(WizardIsTaskSelected('desktopicon'), 'restore shortcut');
  Check(WizardIsTaskSelected('skipgpu'), 'restore optional download choice');
  Check(SkipTestPage(wpLicense) and not SkipTestPage(wpReady) and
    SkipTestPage(wpInfoBefore) and not SkipTestPage(wpPreparing), 'restore pages');
  SetTestPage(wpReady);
  SetTestPage(wpReady);
  SetTestPage(wpPreparing);
  Check(Posted = 1, 'advance just once');
  Resuming := False;
  Check(LoadChoices and not Resuming, 'cannot use twice');
  SaveStringToFile(ExpandConstant('{src}\test.txt'), 'OK', False);
  Abort;
end;
"""


RESUMED_WIZARD = r"""
procedure InitializeWizard;
begin
  Resuming := True;
  SetArrayLength(SavedChoices, 8);
  SavedChoices[2] := ExpandConstant('{tmp}\restored');
  SavedChoices[3] := 'Restored group';
  SavedChoices[4] := '0';
  SavedChoices[5] := '1';
  ConfigureWizard;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := SkipTestPage(PageID);
end;

procedure CurPageChanged(PageID: Integer);
begin
  SetTestPage(PageID);
end;

function NextButtonClick(PageID: Integer): Boolean;
begin
  Result := PageID <> wpReady;
  Check((PageID = wpWelcome) or (PageID = wpReady), 'unexpected page');
  if Result then Exit;
  Check(Posted = 1, 'ready event');
  Check(WizardIsTaskSelected('desktopicon'), 'task was not restored by Inno');
  Check(TermsShown and TermsAccepted, 'licenses');
  Check(WizardDirValue = ExpandConstant('{tmp}\restored'), 'destination');
  Check(WizardGroupValue = 'Restored group', 'group');
  SaveStringToFile(ExpandConstant('{src}\test.txt'), 'OK', False);
  Abort;
end;
"""


FAKE_RUNTIME = r"""
procedure TryOptionalGPU;
begin
#ifdef CudaLicenseFile
  GPUOutcome := ProbeMode;
#endif
end;

function StorageIssue: String;
begin
  Result := '';
end;

function VerifyOrImportRuntime: Integer;
begin
  CheckCount := CheckCount + 1;
  if CheckCount = 1 then Result := FirstCode else Result := NextCode;
  RuntimeDiagnostic := '';
  if Result = MissingComputeService then
    RuntimeDiagnostic := 'Windows service vmcompute missing (1060)';
end;

function OfferWindowsStep(Step: Integer): String;
begin
  LastOffer := Step;
  OfferCount := OfferCount + 1;
  Result := '';
end;
"""

FAKE_KERNEL_EXEC = r"""
procedure ProbeExtract(Name: String);
begin
  ProbeFile := Name;
end;

function ProbeRun(Tool, Params, Directory: String; var ExitCode: Integer): Boolean;
begin
  KernelCalls := KernelCalls + 1;
  ProbeArgs := Params;
  ExitCode := KernelExit;
  KernelOutput('DF_PROGRESS=Preparing test kernels', False, True);
  if OmitKernelMarker then begin
    KernelOutput('DF_KERNELS=ready', True, False);
    KernelOutput('DF_KERNELS=ready?', False, False);
  end else KernelOutput('DF_KERNELS=ready', False, False);
  Result := True;
end;
"""

FIRST_INSTALL = r"""
procedure InitializeWizard;
begin
  ConfigureWizard;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := SkipTestPage(PageID);
end;

procedure CurPageChanged(PageID: Integer);
begin
  SetTestPage(PageID);
end;

function NextButtonClick(PageID: Integer): Boolean;
var
  RestartFlag: Boolean;
begin
  Result := PageID <> wpReady;
  Check((PageID = wpWelcome) or (PageID = wpReady), 'extra obligatory page');
  if Result then Exit;
  Check(not TermsAccepted and TermsShown and (Posted = 0), 'no automatic agreement');
  Check((TestPrepare(RestartFlag) <> '') and (CheckCount = 0), 'no engine before agreement');
  Check(Pos('engine terms fixture', WizardForm.ReadyMemo.Lines.Text) > 0, 'engine license');
  Check(Pos('desktop terms fixture', WizardForm.ReadyMemo.Lines.Text) > 0, 'desktop license');
  Check(WizardForm.ReadyMemo.WordWrap and WizardForm.ReadyMemo.TabStop, 'keyboard license access');
  Check(WizardForm.BackButton.Visible and not SkipTestPage(wpSelectDir), 'options available');
  Check(Pos('Agree and install', WizardForm.NextButton.Caption) > 0, 'install action');
  TermsShown := False;
  Check(not TestNext(wpReady) and not TermsAccepted, 'absent licenses');
  TermsShown := True;
  SimulatedSilent := True;
  Check(not TestNext(wpReady) and not TermsAccepted, 'unattended install');
  SimulatedSilent := False;
  Check(TestNext(wpReady) and TermsAccepted, 'one action');
#ifdef CudaLicenseFile
  Check(RequiredBytes('C:', 'C:', 'C:', 'C:', True, True, True) = 4371880306,
#else
  Check(RequiredBytes('C:', 'C:', 'C:', 'C:', True, True, True) = 4371123489,
#endif
    'full install footprint');
  Check(RequiredBytes('D:', 'C:', 'D:', 'C:', True, True, False) = 962341062,
    'split volume');
  Check(RequiredBytes('C:', 'C:', 'C:', 'C:', False, False, False) = 0,
    'existing installation and extracted archive');
  FirstCode := MissingComputeService;
  NextCode := 0;
  ProbeMode := 'device';
  Check((TestPrepare(RestartFlag) <> '') and not RestartFlag and
    (OfferCount = 0) and (IssueCode = MissingComputeService), 'service failure');
  Check(KernelCalls = 0, 'no warmup before runtime verification');
  SetTestPage(wpPreparing);
  Check(Pos('1060', SupportDetails.Text) > 0, 'specific Windows error');
#ifdef CudaLicenseFile
  Check(Pos('setup r6', SupportDetails.Text) > 0, 'support revision');
#endif
  Check(SupportDetails.Visible and CopyButton.Visible and SettingsButton.Visible, 'IT actions');
  Check((SupportDetails.Height > ScaleY(35)) and
    (SettingsButton.Top + SettingsButton.Height <= WizardForm.PreparingPage.ClientHeight),
    'diagnostic layout');
  Check(BackButtonClick(wpPreparing) and RetryRequested, 'retry without starting over');
  Check(not SupportDetails.Visible and not CopyButton.Visible, 'clear old diagnostic');
  SetTestPage(wpReady);
  SetTestPage(wpReady);
  Check((Posted = 1) and not RetryRequested, 'no retry loop');
  Check((TestPrepare(RestartFlag) = '') and (CheckCount = 2) and
    (IssueCode = 0) and (OfferCount = 0), 'retry after repair');
#ifdef CudaLicenseFile
  Check((KernelCalls = 1) and (ProbeFile = 'warm-kernels.py') and KernelsReady,
    'CPU warmup after repair');
  Check(ProbeArgs = '-d DiffeoForge-Reference-4.3 --exec /opt/diffeoforge/reference/bin/python ' +
    '-I -B ./warm-kernels.py cpu', 'automatic CPU warmup arguments');
  SetTestPage(wpFinished);
  Check(Pos('CPU kernels are ready', WizardForm.FinishedLabel.Caption) > 0, 'CPU warmup status');
  ProbeMode := 'ready';
  Check((TestPrepare(RestartFlag) = '') and (KernelCalls = 2) and KernelsReady,
    'GPU warmup');
  Check(Pos('./warm-kernels.py gpu', ProbeArgs) > 0, 'GPU warmup arguments');
  SetTestPage(wpFinished);
  Check(Pos('GPU kernels are ready', WizardForm.FinishedLabel.Caption) > 0, 'GPU warmup status');
  KernelExit := 1;
  Check((TestPrepare(RestartFlag) = '') and not KernelsReady, 'nonzero exit overrides marker');
  SetTestPage(wpFinished);
  Check((Pos('first fit', WizardForm.FinishedLabel.Caption) > 0) and
    (Pos('kernels are ready', WizardForm.FinishedLabel.Caption) = 0), 'warmup deferred');
  KernelExit := 0;
  OmitKernelMarker := True;
  Check((TestPrepare(RestartFlag) = '') and not KernelsReady, 'missing warmup marker');
  OmitKernelMarker := False;
  ProbeMode := 'skip';
  Check((TestPrepare(RestartFlag) = '') and KernelsReady and
    (Pos('./warm-kernels.py cpu', ProbeArgs) > 0), 'skip GPU prepares CPU kernels');
#else
  Check((KernelCalls = 0) and (ProbeFile = ''), 'legacy CPU installer has no warmup payload');
#endif
  CheckCount := 0;
  FirstCode := WslUpdateNeeded;
  Check((TestPrepare(RestartFlag) = '') and not RestartFlag and
    (CheckCount = 2) and (LastOffer = 4) and (OfferCount = 1), 'check after update');
  CheckCount := 0;
  NextCode := WslUpdateNeeded;
  Check((TestPrepare(RestartFlag) <> '') and (CheckCount = 2) and
    (OfferCount = 2), 'no repeated update');
  SaveStringToFile(ExpandConstant('{src}\test.txt'), 'OK', False);
  Abort;
end;
"""


def _fixture(checks):
    code = SCRIPT.split("[Code]", 1)[1].split("function OfferWindowsStep", 1)[0]
    # Keep the real warmup and status logic, but simulate file extraction and WSL.
    kernel = "procedure KernelOutput" + SCRIPT.split("procedure KernelOutput", 1)[1].split(
        "function RequiredBytes", 1
    )[0]
    entry = "procedure PrepareKernels;"
    kernel = kernel.replace(entry, FAKE_KERNEL_EXEC + entry)
    kernel = kernel.replace("ExtractTemporaryFile(", "ProbeExtract(")
    kernel = kernel.replace("ExecAndLogOutput(", "ProbeRun(")
    kernel = kernel.replace("SW_HIDE, ewWaitUntilTerminated, Code, @KernelOutput", "Code")
    code += kernel
    code += (
        "function RequiredBytes"
        + SCRIPT.split("function RequiredBytes", 1)[1].split("function StorageIssue", 1)[0]
    )
    prepare = SCRIPT.split("function PrepareToInstall", 1)[1].split("#endif", 1)[0]
    code += FAKE_RUNTIME + "function TestPrepare" + prepare.replace("NeedsRestart", "TestRestart")
    code = code.replace(r"{autopf}\DiffeoForge", r"{tmp}\DiffeoForge")
    # Do not even include the production startup routine or any setup actions.
    start, body = code.split("function InitializeSetup", 1)
    code = start + "procedure RestoreChoices" + body.split("procedure RestoreChoices", 1)[1]
    code = code.replace("procedure InitializeWizard;", "procedure ConfigureWizard;")
    code = code.replace("function ShouldSkipPage(", "function SkipTestPage(")
    code = code.replace("procedure CurPageChanged(", "procedure SetTestPage(")
    code = code.replace("function NextButtonClick(", "function TestNext(")
    # Keep controls and page transitions, drop all clipboard and Settings calls.
    code = (
        code.split("procedure CopyDetails", 1)[0]
        + "procedure CopyDetails(Sender: TObject); begin end;\n"
        + "procedure OpenWindowsUpdate(Sender: TObject); begin end;\n"
        + "procedure ConfigureWizard;"
        + code.split("procedure ConfigureWizard;", 1)[1]
    )
    code = code.replace("WizardSilent", "SimulatedSilent")
    code = code.replace("RegQueryStringValue(", "FakeQuery(").replace(
        "RegValueExists(", "FakeExists("
    )
    code = code.replace("RegWriteStringValue(", "FakeWrite(").replace(
        "RegDeleteValue(", "FakeDelete("
    )
    code = code.replace("MsgBox(", "FakeMessage(")
    code = code.replace(
        "PostMessage(WizardForm.NextButton.Handle, $00F5, 0, 0);", "Posted := Posted + 1;"
    )
    assert "PostMessage" not in code
    code = code.replace("UptimeMillis div", "SimulatedUptime div")
    code = code.replace("IntToStr(NowSeconds)", "IntToStr(SimulatedTime)")
    code = code.replace("CurrentTime := NowSeconds;", "CurrentTime := SimulatedTime;")
    # Keep the actual local drive check, without assuming the test runner's profile location.
    code = code.replace("ExpandConstant('{%USERPROFILE}')", "ExpandConstant('{src}')")
    for forbidden in (
        "RegWrite",
        "RegDelete",
        "ShellExec(",
        "Exec(",
        "NeedsRestart",
        "PrepareToInstall(",
        "ExtractTemporaryFile(",
        "ExecAndLogOutput(",
        "ExitWindows",
        "SendMessage(",
    ):
        assert forbidden.casefold() not in code.casefold()
    return SETUP + code + checks


@pytest.mark.skipif(os.name != "nt", reason="Inno Setup only runs on Windows")
@pytest.mark.parametrize(
    ("checks", "automatic"),
    [(FIRST_INSTALL, False), (FIRST_INSTALL, True), (CHECKS, True), (RESUMED_WIZARD, True)],
    ids=["cpu", "auto", "restart", "reopen"],
)
def test_compiled_resume_logic(tmp_path, checks, automatic):
    compiler = os.environ.get("DIFFEOFORGE_TEST_ISCC")
    if not compiler:
        pytest.skip("Set DIFFEOFORGE_TEST_ISCC to the verified Inno compiler")
    for package in ("desktop", "engine"):
        (tmp_path / f"{package}.txt").write_text(f"{package} terms fixture", encoding="utf-8")
    probe = _fixture(checks)
    if automatic:
        probe = (
            '#define CudaLicenseFile "fixture"\n#define SetupRevision "r6"\n'
            '#define DesktopPayloadBytes 698000000\n' + probe
        )
    (tmp_path / "probe.iss").write_text(probe, encoding="utf-8-sig")
    opts = dict(
        cwd=tmp_path, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW
    )
    built = subprocess.run([compiler, "/Q", "probe.iss"], **opts)
    assert built.returncode == 0, built.stdout + built.stderr
    subprocess.run(
        [
            str(tmp_path / "probe.exe"),
            "/VERYSILENT",
            "/NORESTART",
            "/SUPPRESSMSGBOXES",
            "/LOG=probe.log",
        ],
        **opts,
    )
    status = tmp_path / "test.txt"
    assert status.exists(), (tmp_path / "probe.log").read_text(encoding="utf-8-sig")[-1200:]
    assert status.read_text() == "OK"
