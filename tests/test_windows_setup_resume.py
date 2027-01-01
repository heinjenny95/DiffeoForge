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
SETUP = r"""
[Setup]
AppName=DF resume test
AppVersion=1
DefaultDirName={tmp}\DF
DefaultGroupName=DF
UsePreviousAppDir=no
UsePreviousGroup=no
UsePreviousTasks=no
PrivilegesRequired=lowest
Uninstallable=no
SetupArchitecture=x64
OutputBaseFilename=probe
OutputDir=.
LicenseFile=dummy.txt
InfoBeforeFile=dummy.txt
[Tasks]
Name: "desktopicon"; Description: "Test shortcut"; Flags: unchecked
[Code]
var
  Receipt, QueuedCommand: String;
  SimulatedUptime: Int64;
  SimulatedTime: Int64;
  SimulatedSilent: Boolean;
  Posted: Integer;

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
  WizardForm.LicenseAcceptedRadio.Checked := True;
  Check(not SaveChoices, 'missing second consent');
  RuntimeConsent.Values[0] := True;
  InitialDir := ExpandConstant('{tmp}\My custom path');
  WizardForm.DirEdit.Text := InitialDir;
  WizardForm.GroupEdit.Text := 'My group';
  WizardSelectTasks('desktopicon');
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
  WizardSelectTasks('!desktopicon');
  WizardForm.LicenseAcceptedRadio.Checked := False;
  RuntimeConsent.Values[0] := False;
  Check(LoadChoices and Resuming and (Receipt = ''), 'resume and consume');
  RestoreChoices;
  Check(SkipTestPage(wpSelectTasks), 'skip restored tasks');
  Check(WizardForm.LicenseAcceptedRadio.Checked and RuntimeConsent.Values[0], 'restore licenses');
  Check((WizardDirValue = InitialDir) and (WizardGroupValue = 'My group'), 'restore path');
  Check(WizardIsTaskSelected('desktopicon'), 'restore shortcut');
  Check(SkipTestPage(wpLicense) and not SkipTestPage(wpReady) and
    SkipTestPage(RuntimeConsent.ID) and not SkipTestPage(wpPreparing), 'restore pages');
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
  Check(WizardForm.LicenseAcceptedRadio.Checked and RuntimeConsent.Values[0], 'licenses');
  Check(WizardDirValue = ExpandConstant('{tmp}\restored'), 'destination');
  Check(WizardGroupValue = 'Restored group', 'group');
  SaveStringToFile(ExpandConstant('{src}\test.txt'), 'OK', False);
  Abort;
end;
"""


def _fixture(checks):
    code = SCRIPT.split("[Code]", 1)[1].split("function OfferWindowsStep", 1)[0]
    # Do not even include the production startup routine or any setup actions.
    start, body = code.split("function InitializeSetup", 1)
    code = start + "procedure RestoreChoices" + body.split("procedure RestoreChoices", 1)[1]
    code = code.replace("procedure InitializeWizard;", "procedure ConfigureWizard;")
    code = code.replace("function ShouldSkipPage(", "function SkipTestPage(")
    code = code.replace("procedure CurPageChanged(", "procedure SetTestPage(")
    code = code.replace("function NextButtonClick(", "function TestNext(")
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
        "ExitWindows",
    ):
        assert forbidden.casefold() not in code.casefold()
    return SETUP + code + checks


@pytest.mark.skipif(os.name != "nt", reason="Inno Setup only runs on Windows")
@pytest.mark.parametrize("checks", [CHECKS, RESUMED_WIZARD], ids=["restart", "reopen"])
def test_compiled_resume_logic(tmp_path, checks):
    compiler = os.environ.get("DIFFEOFORGE_TEST_ISCC")
    if not compiler:
        pytest.skip("Set DIFFEOFORGE_TEST_ISCC to the verified Inno compiler")
    (tmp_path / "dummy.txt").write_text("Installer test fixture", encoding="utf-8")
    (tmp_path / "probe.iss").write_text(_fixture(checks), encoding="utf-8-sig")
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
