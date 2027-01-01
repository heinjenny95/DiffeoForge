; DiffeoForge evidence-only Windows CPU installer script.
; All variable paths and identities are supplied by a verified build plan.

#ifndef AppVersion
  #error AppVersion compiler define is required
#endif
#ifndef SourceCommit
  #error SourceCommit compiler define is required
#endif
#ifndef BundleDir
  #error BundleDir compiler define is required
#endif
#ifndef EvidenceDir
  #error EvidenceDir compiler define is required
#endif
#ifndef LicenseFile
  #error LicenseFile compiler define is required
#endif
#ifndef OutputDir
  #error OutputDir compiler define is required
#endif
#ifndef OutputBaseFilename
  #error OutputBaseFilename compiler define is required
#endif
#ifndef AppDisplayVersion
  #define AppDisplayVersion AppVersion
#endif
#ifdef ReferenceRuntimeArchive
  #ifndef ReferenceRuntimeSha256
    #error ReferenceRuntimeSha256 is required when ReferenceRuntimeArchive is supplied
  #endif
  #ifndef ReferenceRuntimeLicenseFile
    #error ReferenceRuntimeLicenseFile is required when ReferenceRuntimeArchive is supplied
  #endif
  #if LowerCase(GetSHA256OfFile(ReferenceRuntimeArchive)) != LowerCase(ReferenceRuntimeSha256)
    #error Reference runtime archive does not match ReferenceRuntimeSha256
  #endif
#endif

#define DesktopExecutable BundleDir + "\DiffeoForge.exe"
#if GetFileProductVersionString(DesktopExecutable) != AppVersion
  #error Desktop executable version differs from AppVersion
#endif

[Setup]
AppId=DiffeoForge.WindowsCPU.x86_64
AppName=DiffeoForge
AppVersion={#AppVersion}
VersionInfoVersion={#GetVersionNumbersString(DesktopExecutable)}
VersionInfoProductVersion={#GetVersionNumbersString(DesktopExecutable)}
VersionInfoTextVersion={#AppVersion}
VersionInfoProductTextVersion={#AppVersion}
AppVerName=DiffeoForge {#AppDisplayVersion} (Windows CPU x86-64)
AppPublisher=DiffeoForge contributors
AppPublisherURL=https://github.com/heinjenny95/DiffeoForge
AppSupportURL=https://github.com/heinjenny95/DiffeoForge/issues
AppComments=Evidence build from source commit {#SourceCommit}
SetupArchitecture=x64
#ifdef ReferenceRuntimeArchive
; The Linux image contains native amd64 binaries. Windows x64 emulation
; on ARM cannot provide an x86-64 kernel to WSL 2.
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.19041
#else
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
#endif
PrivilegesRequired=lowest
#ifndef ReferenceRuntimeArchive
PrivilegesRequiredOverridesAllowed=dialog commandline
#endif
DefaultDirName={autopf}\DiffeoForge
DefaultGroupName=DiffeoForge
DisableProgramGroupPage=auto
AllowNoIcons=yes
LicenseFile={#LicenseFile}
#ifdef ReferenceRuntimeArchive
InfoBeforeFile={#ReferenceRuntimeLicenseFile}
#endif
Uninstallable=yes
UninstallDisplayName=DiffeoForge {#AppDisplayVersion} (Windows CPU x86-64)
UninstallDisplayIcon={app}\DiffeoForge.exe
SetupIconFile={#BundleDir}\_internal\diffeoforge\desktop\assets\app-icon.ico
SetupLogging=yes
UninstallLogging=yes
ChangesAssociations=no
ChangesEnvironment=no
#ifdef ReferenceRuntimeArchive
CloseApplications=no
SetupMutex=DiffeoForge.WindowsCPU.Setup
#else
CloseApplications=yes
#endif
RestartApplications=no
RestartIfNeededByRun=no
WizardStyle=modern
Compression=lzma2/normal
SolidCompression=yes
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseFilename}

#ifdef ReferenceRuntimeArchive
[Messages]
WizardInfoBefore=Deformetrica 4.3.0 license
InfoBeforeLabel=The CPU engine included with DiffeoForge has its own license. Please read it before continuing.
InfoBeforeClickLabel=Click Next to review the runtime setup and accept or decline these terms.
#endif

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
#ifdef ReferenceRuntimeArchive
; Put prerequisites first so solid compression does not require scanning the desktop.
Source: "install-reference-runtime.ps1"; DestDir: "{app}\runtime"; Flags: ignoreversion
Source: "{#ReferenceRuntimeArchive}"; DestName: "diffeoforge-reference-runtime.tar.gz"; Flags: dontcopy noencryption nocompression
#endif
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#EvidenceDir}\freeze-evidence.json"; DestDir: "{app}\evidence"; Flags: ignoreversion
Source: "{#EvidenceDir}\freeze-evidence.sha256"; DestDir: "{app}\evidence"; Flags: ignoreversion
Source: "{#EvidenceDir}\freeze-dependency-metadata.json"; DestDir: "{app}\evidence"; Flags: ignoreversion
Source: "{#EvidenceDir}\freeze-dependency-metadata.sha256"; DestDir: "{app}\evidence"; Flags: ignoreversion
Source: "{#EvidenceDir}\freeze-sbom.cdx.json"; DestDir: "{app}\evidence"; Flags: ignoreversion
Source: "{#EvidenceDir}\freeze-sbom.cdx.sha256"; DestDir: "{app}\evidence"; Flags: ignoreversion
Source: "{#LicenseFile}"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
#ifdef ReferenceRuntimeArchive
Source: "{#ReferenceRuntimeLicenseFile}"; DestDir: "{app}\licenses"; DestName: "DEFORMETRICA-LICENSE.txt"; Flags: ignoreversion
#endif

[Icons]
Name: "{group}\DiffeoForge"; Filename: "{app}\DiffeoForge.exe"; WorkingDir: "{app}"; IconFilename: "{app}\DiffeoForge.exe"
Name: "{autodesktop}\DiffeoForge"; Filename: "{app}\DiffeoForge.exe"; WorkingDir: "{app}"; IconFilename: "{app}\DiffeoForge.exe"; Tasks: desktopicon

[InstallDelete]
Type: files; Name: "{group}\DiffeoForge Demo.lnk"

#ifdef ReferenceRuntimeArchive
[Code]
const
  WslMissing = 10;
  ExistingRuntimeConflict = 11;
  ImportFailed = 12;
  InvalidRuntimeInput = 13;
  PlatformDisabled = 14;
  ResumeKey = 'Software\DiffeoForge\Setup';
  ResumeName = 'WindowsCPU';
  OnceKey = 'Software\Microsoft\Windows\CurrentVersion\RunOnce';
  OnceName = 'DiffeoForge CPU setup';
  RestartInstructions = 'Restart Windows to finish enabling the CPU engine.';
  ManualInstructions = 'After restarting, open this same installer from your usual account.';

var
  RuntimeConsent: TInputOptionWizardPage;
  RuntimeProgress: TOutputProgressWizardPage;
  RuntimeDiagnostic: String;
  PendingRestart, Resuming, ManualRestart, ResumePosted: Boolean;
  StepsDone: Integer;
  SavedChoices: TArrayOfString;

procedure GetSystemTimeAsFileTime(var Value: Int64);
  external 'GetSystemTimeAsFileTime@kernel32.dll stdcall';
function UptimeMillis: Int64;
  external 'GetTickCount64@kernel32.dll stdcall';
function DriveType(Root: String): Integer;
  external 'GetDriveTypeW@kernel32.dll stdcall';

function NowSeconds: Int64;
begin
  GetSystemTimeAsFileTime(Result);
  Result := Result div 10000000;
end;

function HasSwitch(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := True;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then Exit;
  Result := False;
end;

function ResumeCommand: String;
begin
  Result := '"' + ExpandConstant('{srcexe}') + '" /DFResume';
end;

function CanReopen: Boolean;
var
  Path, Profile: String;
begin
  Path := ExpandConstant('{srcexe}');
  Profile := AddBackslash(ExpandConstant('{%USERPROFILE}'));
  Result := not ManualRestart and (Length(Profile) > 3) and
    (CompareText(Copy(Path, 1, Length(Profile)), Profile) = 0) and
    (DriveType(AddBackslash(ExtractFileDrive(Path))) = 3) and
    (Pos('"', Path) = 0) and (Length(ResumeCommand) <= 260) and
    not RegValueExists(HKCU, OnceKey, OnceName);
end;

// Only an interactive install that reached this checkpoint after accepting
// both licenses can resume. Bind the selections to this exact installer.
function SaveChoices: Boolean;
var
  Data: String;
begin
  Result := False;
  if WizardSilent or not PendingRestart or not RuntimeConsent.Values[0] or
     not WizardForm.LicenseAcceptedRadio.Checked then Exit;
  Data := IntToStr(NowSeconds) + '|' + IntToStr(StepsDone) + '|' +
    WizardDirValue + '|' + WizardGroupValue + '|' + IntToStr(Ord(WizardNoIcons)) + '|' +
    IntToStr(Ord(WizardIsTaskSelected('desktopicon'))) + '|' + ExpandConstant('{srcexe}');
  Result := RegWriteStringValue(HKCU, ResumeKey, ResumeName, Data + '|' +
    GetSHA256OfUnicodeString(Data + '|' + GetSHA256OfFile(ExpandConstant('{srcexe}'))));
end;

function LoadChoices: Boolean;
var
  RecordText, Prefix: String;
  SavedAt, CurrentTime: Int64;
  Steps: Integer;
begin
  Result := True;
  if not RegQueryStringValue(HKCU, ResumeKey, ResumeName, RecordText) then Exit;
  SavedChoices := StringSplit(RecordText, ['|'], stAll);
  if GetArrayLength(SavedChoices) <> 8 then Exit;
  if (SavedChoices[6] <> ExpandConstant('{srcexe}')) or (Length(SavedChoices[7]) <> 64) then Exit;
  SavedAt := StrToInt64Def(SavedChoices[0], 0);
  CurrentTime := NowSeconds;
  Steps := StrToIntDef(SavedChoices[1], 0);
  if (SavedAt > CurrentTime) or (SavedAt < CurrentTime - 259200) or
     (Steps < 1) or (Steps > 3) or (SavedChoices[2] = '') or
     ((SavedChoices[4] <> '0') and (SavedChoices[4] <> '1')) or
     ((SavedChoices[5] <> '0') and (SavedChoices[5] <> '1')) then Exit;
  Prefix := Copy(RecordText, 1, Length(RecordText) - 64);
  if SavedChoices[7] <> GetSHA256OfUnicodeString(Prefix + GetSHA256OfFile(SavedChoices[6])) then Exit;
  if CurrentTime - (UptimeMillis div 1000) <= SavedAt then begin
    MsgBox('Windows still needs to restart. Save your work and choose Restart from the Start menu.', mbInformation, MB_OK);
    Result := False;
    Exit;
  end;
  // Consume the receipt once, before any further prerequisite checks.
  if not RegDeleteValue(HKCU, ResumeKey, ResumeName) then Exit;
  StepsDone := Steps;
  Resuming := True;
end;

function InitializeSetup: Boolean;
begin
  Result := False;
  if WizardSilent then begin
    Log('Bundled CPU setup requires interactive license acceptance.');
    Exit;
  end;
  if IsAdmin then begin
    MsgBox('Open Setup normally from the Windows account that will use DiffeoForge. Do not select Run as administrator.', mbError, MB_OK);
    Exit;
  end;
  ManualRestart := HasSwitch('/NORESTART');
  try
    Result := LoadChoices;
  except
    Log('Could not verify the saved installation choices.');
    Result := True;
  end;
  if HasSwitch('/DFResume') and not Resuming then Result := False;
end;

procedure RestoreChoices;
begin
  WizardForm.DirEdit.Text := SavedChoices[2];
  WizardForm.GroupEdit.Text := SavedChoices[3];
  WizardForm.NoIconsCheck.Checked := SavedChoices[4] = '1';
  WizardForm.LicenseAcceptedRadio.Checked := True;
  RuntimeConsent.Values[0] := True;
  Log('Resuming the verified installer after a Windows restart.');
end;

procedure InitializeWizard;
begin
  RuntimeConsent := CreateInputOptionPage(wpInfoBefore,
    'Set up the CPU engine', 'Deformetrica runs in Windows Subsystem for Linux 2 (WSL 2).',
    'Setup will verify or import the included DiffeoForge-Reference-4.3 environment for your Windows account. ' +
    'Removing the desktop leaves this environment in place. Setup will ask separately before enabling WSL.'#13#10#13#10 +
    'Click Back to reread the license or Cancel to leave Setup.', False, False);
  RuntimeConsent.Add('I accept the Deformetrica 4.3.0 license agreement.');
  RuntimeConsent.Values[0] := False;
  RuntimeProgress := CreateOutputProgressPage('Setting up the CPU engine',
    'Keep Setup open while it checks the included runtime.');
  if Resuming then RestoreChoices;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  // Inno creates task controls only when visiting the page, after InitializeWizard.
  if Resuming and (PageID = wpSelectTasks) then begin
    if SavedChoices[5] = '1' then WizardSelectTasks('desktopicon')
    else WizardSelectTasks('!desktopicon');
  end;
  Result := Resuming and ((PageID = wpWelcome) or (PageID = wpLicense) or
    (PageID = wpInfoBefore) or (PageID = RuntimeConsent.ID) or
    (PageID = wpSelectDir) or (PageID = wpSelectProgramGroup) or
    (PageID = wpSelectTasks));
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Details: String;
begin
  // Inno always stops on wpReady before showing the window. Resume once
  // after it becomes visible. Never advance the restart or error page.
  if Resuming and (CurPageID = wpReady) and not ResumePosted then begin
    ResumePosted := True;
    PostMessage(WizardForm.NextButton.Handle, $00F5, 0, 0);
    Exit;
  end;
  if (CurPageID <> wpPreparing) or not PendingRestart then Exit;
  WizardForm.PreparingErrorBitmapImage.Visible := False;
  WizardForm.BackButton.Visible := False;
  WizardForm.BackButton.Enabled := False;
  WizardForm.PageNameLabel.Caption := 'Restart Windows to continue';
  WizardForm.PageDescriptionLabel.Caption := 'Save your work before restarting.';
  WizardForm.PreparingYesRadio.Checked := False;
  WizardForm.PreparingNoRadio.Checked := True;
  WizardForm.PreparingYesRadio.Visible := not ManualRestart;
  if CanReopen then
    Details := 'Choose Restart now and click Finish to restart Windows. Setup will reopen once when you sign back in to this account. If you restart later, reopen this EXE yourself.'
  else Details := ManualInstructions;
  WizardForm.PreparingLabel.Caption := Details + #13#10#13#10 +
    'Keep this file in place. Setup will remember your choices for three days.';
  WizardForm.AdjustLabelHeight(WizardForm.PreparingLabel);
  WizardForm.PreparingYesRadio.Top := WizardForm.PreparingLabel.Top +
    WizardForm.PreparingLabel.Height + ScaleY(12);
  WizardForm.PreparingNoRadio.Top := WizardForm.PreparingYesRadio.Top + ScaleY(24);
  WizardForm.PreparingYesRadio.Caption := 'Restart now';
  WizardForm.PreparingNoRadio.Caption := 'I will restart later';
end;

function RememberRestart: Boolean;
var
  Saved, Queued: Boolean;
begin
  Result := True;
  Saved := False;
  Queued := False;
  try
    Saved := SaveChoices;
    if Saved and WizardForm.PreparingYesRadio.Checked and CanReopen then
      Queued := RegWriteStringValue(HKCU, OnceKey, OnceName, ResumeCommand);
  except
    Log('Windows could not save the requested restart settings.');
  end;
  if not Saved then
    Result := MsgBox('Setup could not save your choices. ' + ManualInstructions +
      ' You will need to review the settings again. Continue?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES
  else if WizardForm.PreparingYesRadio.Checked and not Queued then
    Result := MsgBox('Windows cannot reopen Setup automatically. ' + ManualInstructions +
      ' Restart now?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  if not Result and Saved then RegDeleteValue(HKCU, ResumeKey, ResumeName);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpPreparing) and PendingRestart then begin
    Result := RememberRestart;
    Exit;
  end;
  if CurPageID = RuntimeConsent.ID then begin
    Result := RuntimeConsent.Values[0];
    if not Result then
      MsgBox('Accept the Deformetrica license to continue or cancel Setup.', mbInformation, MB_OK);
  end;
end;

function OfferWindowsStep(Step: Integer): String;
var
  Tool, Args, Prompt, Component: String;
  Code: Integer;
begin
  if Step = 1 then begin
    Component := 'WSL 2';
    Tool := ExpandConstant('{sys}\wsl.exe');
    Args := '--install --no-distribution';
    Prompt := 'DiffeoForge needs WSL 2. Enable it now? This step does not install Ubuntu.';
  end else begin
    Component := 'Virtual Machine Platform';
    Tool := ExpandConstant('{sys}\dism.exe');
    Args := '/Online /Enable-Feature /FeatureName:VirtualMachinePlatform /All /NoRestart';
    Prompt := 'Windows reports that Virtual Machine Platform is turned off. Enable this Windows feature for WSL 2?';
  end;
  Result := Component + ' is required. Ask your Windows administrator to enable it, then reopen this installer.';
  if (StepsDone and Step) <> 0 then begin
    Result := Component + ' is still unavailable after restart. Check wsl --status or contact IT. Setup will not repeat this step.';
    Exit;
  end;
  if WizardSilent or not FileExists(Tool) then Exit;
  if MsgBox(Prompt + #13#10#13#10 +
    'Windows will ask for administrator permission and may download components from Microsoft. You can choose when to restart.'#13#10#13#10 +
    'Choose No to leave Windows unchanged.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then Exit;
  if not ShellExec('runas', Tool, Args, ExpandConstant('{sys}'),
      SW_SHOWNORMAL, ewWaitUntilTerminated, Code) then begin
    Result := Format('Windows could not start %s setup (%d). %s', [Component, Code, SysErrorMessage(Code)]);
    Exit;
  end;
  Log(Format('Windows %s setup returned %d.', [Component, Code]));
  if (Code <> 0) and (Code <> 3010) then begin
    Result := Format('Windows could not enable %s (exit %d). Check Windows Update and administrator access.', [Component, Code]);
    Exit;
  end;
  StepsDone := StepsDone or Step;
  PendingRestart := True;
  Result := RestartInstructions;
end;

procedure RuntimeOutput(const Line: String; const Error, FirstLine: Boolean);
begin
  Log(Line);
  if Pos('DiffeoForge runtime (', Line) = 1 then
    RuntimeDiagnostic := Copy(Line, 1, 350);
end;

function VerifyOrImportRuntime: Integer;
var
  Params: String;
  Code: Integer;
begin
  RuntimeDiagnostic := '';
  RuntimeProgress.SetText('Extracting the bundled CPU engine...', 'This may take several minutes.');
  RuntimeProgress.SetProgress(0, 0);
  RuntimeProgress.Show;
  try
    ExtractTemporaryFile('install-reference-runtime.ps1');
    ExtractTemporaryFile('diffeoforge-reference-runtime.tar.gz');
    RuntimeProgress.SetText('Verifying Deformetrica 4.3.0 and preparing WSL 2...', 'Please wait for the runtime check to finish.');
    Params := '-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
      ExpandConstant('{tmp}\install-reference-runtime.ps1') + '" -Archive "' +
      ExpandConstant('{tmp}\diffeoforge-reference-runtime.tar.gz') + '" -ExpectedSha256 "{#ReferenceRuntimeSha256}" -InstallRoot "' +
      ExpandConstant('{localappdata}\DiffeoForge\runtimes') + '"';
    if not ExecAndLogOutput(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
        Params, ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code, @RuntimeOutput) then
      RaiseException(Format('Could not start Windows PowerShell (%d). %s', [Code, SysErrorMessage(Code)]));
    Result := Code;
  finally
    RuntimeProgress.Hide;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  NeedsRestart := False;
  Result := 'The CPU engine requires interactive license acceptance.';
  if WizardSilent or not RuntimeConsent.Values[0] then Exit;
  if PendingRestart then begin
    NeedsRestart := True;
    Result := RestartInstructions;
    Exit;
  end;
  try
    Code := VerifyOrImportRuntime;
    Log(Format('Deformetrica runtime check returned %d.', [Code]));
    case Code of
      0: Result := '';
      WslMissing: Result := OfferWindowsStep(1);
      PlatformDisabled: Result := OfferWindowsStep(2);
      ExistingRuntimeConflict: Result := 'An existing DiffeoForge-Reference-4.3 environment or folder conflicts with this build. Keep it intact and ask for help with the existing runtime.';
      ImportFailed: Result := 'The CPU engine could not be imported or verified. Check WSL 2, virtualization and free disk space before retrying.';
      InvalidRuntimeInput: Result := 'The runtime archive or destination failed verification. Check the installer checksum and the permissions on your local application data folder.';
    else
      Result := 'The CPU engine check failed. Check that Windows PowerShell and WSL 2 are available.';
    end;
    if PendingRestart then begin
      NeedsRestart := True;
      Exit;
    end;
    if (Code <> 0) and (Code <> WslMissing) and (Code <> PlatformDisabled) then begin
      if RuntimeDiagnostic <> '' then
        Result := RuntimeDiagnostic
      else
        Result := Result + Format(' (exit %d)', [Code]);
    end;
  except
    Result := 'The CPU engine could not be prepared. ' + GetExceptionMessage;
  end;
  if Result <> '' then begin
    Log(Result);
    Result := Result + #13#10#13#10 + 'See the setup log at ' + ExpandConstant('{log}');
  end;
end;
#endif
