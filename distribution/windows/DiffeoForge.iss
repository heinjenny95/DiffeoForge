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
#ifdef CudaLicenseFile
  #ifndef SetupRevision
    #error SetupRevision is required for the automatic installer
  #endif
  #ifndef DesktopPayloadBytes
    #error DesktopPayloadBytes is required for the automatic installer
  #endif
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
#ifdef CudaLicenseFile
AppVerName=DiffeoForge {#AppDisplayVersion} (Windows x64, Setup {#SetupRevision})
#else
AppVerName=DiffeoForge {#AppDisplayVersion} (Windows CPU x86-64)
#endif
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
#ifdef CudaLicenseFile
InfoBeforeFile={#RuntimeTermsFile}
#else
InfoBeforeFile={#ReferenceRuntimeLicenseFile}
#endif
#endif
Uninstallable=yes
#ifdef CudaLicenseFile
UninstallDisplayName=DiffeoForge {#AppDisplayVersion} (Windows x64, Setup {#SetupRevision})
#else
UninstallDisplayName=DiffeoForge {#AppDisplayVersion} (Windows CPU x86-64)
#endif
UninstallDisplayIcon={app}\DiffeoForge.exe
SetupIconFile={#BundleDir}\_internal\diffeoforge\desktop\assets\app-icon.ico
SetupLogging=yes
UninstallLogging=yes
ChangesAssociations=no
ChangesEnvironment=no
#ifdef ReferenceRuntimeArchive
CloseApplications=no
SetupMutex=DiffeoForge.WindowsCPU.Setup
DisableDirPage=no
WizardSizePercent=115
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
WizardReady=Install DiffeoForge
ReadyLabel1=Includes Deformetrica 4.3.0. Setup checks this PC before installation.
ReadyLabel2a=For education, research or evaluation only. Agree and install accepts the applicable licenses below. Use Options to change setup choices.
ReadyLabel2b=Setup could not display the required licenses. Close Setup and obtain a complete installer.
ButtonInstall=&Agree and install
FinishedHeadingLabel=DiffeoForge is ready
FinishedLabel=The CPU engine passed its checks. Open DiffeoForge from the Start menu.
FinishedLabelNoIcons=The CPU engine passed its checks. Open DiffeoForge in your installation folder.
#endif

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked
#ifdef ReferenceRuntimeArchive
Name: "skipgpu"; Description: "Skip the optional NVIDIA download (keep existing engines)"; GroupDescription: "Calculation engine:"; Flags: unchecked
#endif

[Files]
#ifdef ReferenceRuntimeArchive
; Put prerequisites first so solid compression does not require scanning the desktop.
Source: "install-reference-runtime.ps1"; DestDir: "{app}\runtime"; Flags: ignoreversion
#ifdef CudaLicenseFile
Source: "install-gpu.py"; Flags: dontcopy noencryption
Source: "warm-kernels.py"; Flags: dontcopy noencryption
#endif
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
#ifdef CudaLicenseFile
Source: "{#CudaLicenseFile}"; DestDir: "{app}\licenses"; DestName: "CUDA-LICENSE.txt"; Flags: ignoreversion
#endif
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
  MissingComputeService = 15;
  WslUpdateNeeded = 16;
  ResumeKey = 'Software\DiffeoForge\Setup';
  ResumeName = 'WindowsCPU';
  OnceKey = 'Software\Microsoft\Windows\CurrentVersion\RunOnce';
  OnceName = 'DiffeoForge CPU setup';
  RestartInstructions = 'Restart Windows to finish enabling the CPU engine.';
  ManualInstructions = 'After restarting, open this same installer from your usual account.';

var
  RuntimeProgress: TOutputMarqueeProgressWizardPage;
  RuntimeDiagnostic: String;
  TermsShown, TermsAccepted, Customize, RetryRequested, PayloadExtracted: Boolean;
  IssueCode: Integer;
  SupportDetails: TNewMemo;
  CopyButton, SettingsButton: TNewButton;
  PendingRestart, Resuming, ManualRestart, ResumePosted: Boolean;
  StepsDone: Integer;
  SavedChoices: TArrayOfString;
  GPUOutcome: String;
  KernelsReady: Boolean;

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

function NeedsFolderReview: Boolean;
var
  I: Integer;
  Arg: String;
begin
  Result := True;
  // Only bypass the normal path validation on a new, standard installation.
  if (CompareText(WizardDirValue, ExpandConstant('{autopf}\DiffeoForge')) <> 0) or
     (WizardGroupValue <> 'DiffeoForge') or DirExists(WizardDirValue) or
     FileExists(WizardDirValue) then Exit;
  for I := 1 to ParamCount do begin
    Arg := Uppercase(ParamStr(I));
    if (Pos('/DIR=', Arg) = 1) or (Pos('/GROUP=', Arg) = 1) or
       (Pos('/LOADINF=', Arg) = 1) then Exit;
  end;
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
  if WizardSilent or not PendingRestart or not TermsAccepted then Exit;
  Data := IntToStr(NowSeconds) + '|' + IntToStr(StepsDone) + '|' +
    WizardDirValue + '|' + WizardGroupValue + '|' + IntToStr(Ord(WizardNoIcons)) + '|' +
    IntToStr(Ord(WizardIsTaskSelected('desktopicon')) +
      2 * Ord(WizardIsTaskSelected('skipgpu'))) + '|' + ExpandConstant('{srcexe}');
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
     (Steps < 1) or (Steps > 7) or (SavedChoices[2] = '') or
     ((SavedChoices[4] <> '0') and (SavedChoices[4] <> '1')) or
     ((SavedChoices[5] <> '0') and (SavedChoices[5] <> '1') and
      (SavedChoices[5] <> '2') and (SavedChoices[5] <> '3')) then Exit;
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
  TermsAccepted := True;
  Log('Resuming the verified installer after a Windows restart.');
end;

function UpdateReadyMemo(Space, NewLine, UserInfo, Directory, SetupType,
  Components, Group, Tasks: String): String;
var
  DesktopTerms, EngineTerms: String;
begin
  TermsShown := False;
  Result := '';
  DesktopTerms := Trim(WizardForm.LicenseMemo.Lines.Text);
  EngineTerms := Trim(WizardForm.InfoBeforeMemo.Lines.Text);
  if (DesktopTerms = '') or (EngineTerms = '') then Exit;
  if WizardIsTaskSelected('skipgpu') then
    Result := 'Setup will skip the optional NVIDIA download.'
  else
    Result := 'On supported NVIDIA PCs, Setup downloads about 985 MB from NVIDIA and PyPI under the included terms. If the GPU check fails, you can still use the CPU.';
  Result := Result + NewLine + 'Setup checks Windows Subsystem for Linux 2 (WSL 2) and asks before changing Windows.' +
    NewLine + 'The engine stays on this PC if you remove DiffeoForge.' +
    NewLine + NewLine + Directory;
  if Group <> '' then Result := Result + NewLine + Group;
  if Tasks <> '' then Result := Result + NewLine + Tasks;
  Result := Result + NewLine + NewLine + 'Deformetrica 4.3.0 license' + NewLine +
    EngineTerms + NewLine + NewLine + 'DiffeoForge license' + NewLine + DesktopTerms;
  TermsShown := True;
end;

procedure CopyDetails(Sender: TObject);
begin
  SupportDetails.SelectAll;
  SendMessage(SupportDetails.Handle, $0301, 0, 0);
end;

procedure OpenWindowsUpdate(Sender: TObject);
var
  Code: Integer;
begin
  if not ShellExec('open', 'ms-settings:windowsupdate', '', '', SW_SHOWNORMAL,
    ewNoWait, Code) then
    MsgBox('Open Windows Update in Settings or contact your IT team.', mbInformation, MB_OK);
end;

procedure InitializeWizard;
begin
  WizardForm.ReadyMemo.WordWrap := True;
  WizardForm.ReadyMemo.ScrollBars := ssVertical;
  WizardForm.ReadyMemo.TabStop := True;
  SupportDetails := TNewMemo.Create(WizardForm);
  SupportDetails.Parent := WizardForm.PreparingPage;
  SupportDetails.ReadOnly := True;
  SupportDetails.WordWrap := True;
  SupportDetails.ScrollBars := ssVertical;
  SupportDetails.Visible := False;
  CopyButton := TNewButton.Create(WizardForm);
  CopyButton.Parent := WizardForm.PreparingPage;
  CopyButton.Caption := '&Copy details for IT';
  CopyButton.OnClick := @CopyDetails;
  CopyButton.Visible := False;
  SettingsButton := TNewButton.Create(WizardForm);
  SettingsButton.Parent := WizardForm.PreparingPage;
  SettingsButton.Caption := 'Open &Windows Update';
  SettingsButton.OnClick := @OpenWindowsUpdate;
  SettingsButton.Visible := False;
  RuntimeProgress := CreateOutputMarqueeProgressPage('Setting up Deformetrica',
    'Keep Setup open while it checks the included runtime.');
  if Resuming then RestoreChoices
  else Customize := NeedsFolderReview;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  // Inno creates task controls only when visiting the page, after InitializeWizard.
  if Resuming and (PageID = wpSelectTasks) then begin
    if SavedChoices[5] = '3' then WizardSelectTasks('desktopicon,skipgpu')
    else if SavedChoices[5] = '2' then WizardSelectTasks('!desktopicon,skipgpu')
    else if SavedChoices[5] = '1' then WizardSelectTasks('desktopicon,!skipgpu')
    else WizardSelectTasks('!desktopicon,!skipgpu');
  end;
  // The Ready page presents both full licenses. Options takes the user
  // back to Inno's own validated folder and shortcut pages on request.
  Result := (PageID = wpWelcome) or (PageID = wpLicense) or (PageID = wpInfoBefore);
  if PageID = wpSelectDir then
    Result := Resuming or (not Customize and (WizardForm.CurPageID <> wpReady));
  if (PageID = wpSelectProgramGroup) or (PageID = wpSelectTasks) then
    Result := Resuming or not Customize or (WizardForm.CurPageID = wpReady);
end;

function BackButtonClick(CurPageID: Integer): Boolean;
begin
  Result := not PendingRestart;
  if not Result then Exit;
  if CurPageID = wpReady then Customize := True;
  if CurPageID = wpPreparing then begin
    RetryRequested := TermsAccepted;
    IssueCode := 0;
    SupportDetails.Visible := False;
    CopyButton.Visible := False;
    SettingsButton.Visible := False;
  end;
end;

procedure ShowIssue;
var
  Header, Help: String;
  Y, W, H: Integer;
begin
  Header := 'Setup needs your attention';
  Help := 'Check the details below. After resolving the issue, choose Try again.';
  if IssueCode = MissingComputeService then begin
    Header := 'A Windows service is missing';
    Help := 'Windows needs the Host Compute Service to run the CPU engine. ' +
      'Check Windows Update for pending updates or copy the details for IT. ' +
      'Try again after the service is available.';
  end else if IssueCode = ExistingRuntimeConflict then begin
    Header := 'Check the existing CPU engine';
    Help := 'Setup kept the existing files. Copy the details for support before making changes.';
  end;
  WizardForm.PageNameLabel.Caption := Header;
  WizardForm.PageDescriptionLabel.Caption := 'DiffeoForge has not finished installing.';
  WizardForm.PreparingLabel.Caption := Help;
  WizardForm.AdjustLabelHeight(WizardForm.PreparingLabel);
  WizardForm.BackButton.Caption := '&Try again';
  WizardForm.NextButton.Visible := False;
  Y := WizardForm.PreparingLabel.Top + WizardForm.PreparingLabel.Height + ScaleY(12);
  W := WizardForm.PreparingPage.ClientWidth;
  H := WizardForm.CancelButton.Height;
  SupportDetails.SetBounds(0, Y, W, WizardForm.PreparingPage.ClientHeight - Y - H - ScaleY(12));
#ifdef CudaLicenseFile
  SupportDetails.Text := 'DiffeoForge setup {#SetupRevision} on Windows ' + GetWindowsVersionString + #13#10 +
#else
  SupportDetails.Text := 'DiffeoForge CPU setup on Windows ' + GetWindowsVersionString + #13#10 +
#endif
    RuntimeDiagnostic;
  SupportDetails.Visible := True;
  Y := SupportDetails.Top + SupportDetails.Height + ScaleY(8);
  CopyButton.SetBounds(0, Y, (W - ScaleX(8)) div 2, H);
  CopyButton.Visible := True;
  SettingsButton.SetBounds(W - CopyButton.Width, Y, CopyButton.Width, H);
  SettingsButton.Visible := (IssueCode = MissingComputeService) or
    (IssueCode = WslMissing) or (IssueCode = PlatformDisabled) or (IssueCode = WslUpdateNeeded);
  if WizardForm.BackButton.CanFocus then WizardForm.ActiveControl := WizardForm.BackButton;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Details: String;
begin
  if (CurPageID = wpFinished) and (GPUOutcome <> '') then begin
    if GPUOutcome = 'ready' then Details := 'NVIDIA GPU and CPU checks passed. New projects can use GPU acceleration automatically.'
    else if GPUOutcome = 'skip' then Details := 'CPU ready. You skipped the NVIDIA download.'
    else if GPUOutcome = 'device' then Details := 'CPU ready. No supported NVIDIA GPU was visible to WSL 2.'
    else if GPUOutcome = 'space' then Details := 'CPU ready. Free 7 GB and run Setup again for NVIDIA acceleration.'
    else if GPUOutcome = 'download' then Details := 'CPU ready. The GPU download failed verification or could not finish. Check your connection and retry Setup.'
    else if GPUOutcome = 'conflict' then Details := 'CPU ready. An existing GPU folder could not be verified and was left untouched.'
    else Details := 'CPU ready. The GPU check failed. Check your NVIDIA driver and rerun Setup to retry.';
    if not KernelsReady then
      Details := Details + #13#10 + 'Kernel preparation was incomplete. The first fit may take a few extra minutes.'
    else if GPUOutcome = 'ready' then
      Details := Details + #13#10 + 'GPU kernels are ready for pilot and atlas fits.'
    else
      Details := Details + #13#10 + 'CPU kernels are ready for pilot and atlas fits.';
    WizardForm.FinishedLabel.Caption := Details + #13#10 + 'Open DiffeoForge to get started.';
    WizardForm.FinishedLabel.AdjustHeight;
  end;
  // Inno always stops on wpReady before showing the window. Resume once
  // after it becomes visible. Never advance the restart or error page.
  if CurPageID = wpReady then begin
    WizardForm.BackButton.Caption := '&Options';
    WizardForm.NextButton.Enabled := TermsShown;
    if TermsAccepted and TermsShown and (RetryRequested or (Resuming and not ResumePosted)) then begin
      ResumePosted := True;
      RetryRequested := False;
      PostMessage(WizardForm.NextButton.Handle, $00F5, 0, 0);
    end;
    Exit;
  end;
  if (CurPageID = wpPreparing) and (IssueCode <> 0) and not PendingRestart then begin
    ShowIssue;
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
  if CurPageID = wpReady then begin
    Result := TermsShown and not WizardSilent;
    if Result then TermsAccepted := True;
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
  end else if Step = 4 then begin
    Component := 'WSL 2 update';
    Tool := ExpandConstant('{sys}\wsl.exe');
    Args := '--update';
    Prompt := 'The CPU engine needs a Windows Subsystem for Linux update. Update WSL now?';
  end else begin
    Component := 'Virtual Machine Platform';
    Tool := ExpandConstant('{sys}\dism.exe');
    Args := '/Online /Enable-Feature /FeatureName:VirtualMachinePlatform /All /NoRestart';
    Prompt := 'Windows reports that Virtual Machine Platform is turned off. Enable this Windows feature for WSL 2?';
  end;
  Result := Component + ' is required. Ask your Windows administrator to enable it, then reopen this installer.';
  if (StepsDone and Step) <> 0 then begin
    Result := Component + ' is still unavailable. Contact IT to check this Windows component. Setup will not repeat this step.';
    Exit;
  end;
  if WizardSilent or not FileExists(Tool) then Exit;
  if MsgBox(Prompt + #13#10#13#10 +
    'Windows will ask for administrator permission and may download components from Microsoft. You can choose when to restart.'#13#10#13#10 +
    'Choose No to leave Windows unchanged.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then Exit;
  RuntimeProgress.SetText('Setting up ' + Component + '...', 'Wait for Windows to finish. This may take several minutes.');
  RuntimeProgress.Show;
  try
    RuntimeProgress.Animate;
    if not ShellExec('runas', Tool, Args, ExpandConstant('{sys}'),
        SW_HIDE, ewWaitUntilTerminated, Code) then begin
      Result := Format('Windows could not start %s setup (%d). Check administrator approval.', [Component, Code]);
      Exit;
    end;
  finally
    RuntimeProgress.Hide;
  end;
  Log(Format('Windows %s setup returned %d.', [Component, Code]));
  if (Code <> 0) and (Code <> 3010) then begin
    Result := Format('Windows could not enable %s (exit %d). Check Windows Update and administrator access.', [Component, Code]);
    Exit;
  end;
  StepsDone := StepsDone or Step;
  if (Step = 4) and (Code = 0) then begin
    Result := '';
    Exit;
  end;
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
  RuntimeProgress.SetText('Preparing the included CPU engine...', 'This may take several minutes.');
  RuntimeProgress.Show;
  try
    RuntimeProgress.Animate;
    if not PayloadExtracted then begin
      ExtractTemporaryFile('install-reference-runtime.ps1');
      ExtractTemporaryFile('diffeoforge-reference-runtime.tar.gz');
      PayloadExtracted := True;
    end;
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

procedure GPUOutput(const Line: String; const Error, FirstLine: Boolean);
begin
  if Error then Exit;
  if Pos('DF_PROGRESS=', Line) = 1 then begin
    Log(Line);
    RuntimeProgress.SetText(Copy(Line, 13, 110), 'CPU ready. GPU setup may take several minutes.');
  end;
  if Pos('DF_GPU=', Line) = 1 then GPUOutcome := Copy(Line, 8, 24);
end;

procedure TryOptionalGPU;
var
  Code: Integer;
  Space, Total: Int64;
begin
#ifdef CudaLicenseFile
  GPUOutcome := 'check';
  try
    if WizardIsTaskSelected('skipgpu') then GPUOutcome := 'skip'
    else if GetSpaceOnDisk64(ExpandConstant('{localappdata}'), Space, Total) and
            (Space < 7516192768) then GPUOutcome := 'space'
    else begin
      RuntimeProgress.SetText('Checking NVIDIA acceleration in WSL 2...', 'CPU ready.');
      RuntimeProgress.Show;
      try
        RuntimeProgress.Animate;
        ExtractTemporaryFile('install-gpu.py');
        if not ExecAndLogOutput(ExpandConstant('{sys}\wsl.exe'),
          '-d DiffeoForge-Reference-4.3 --exec /opt/diffeoforge/reference/bin/python -I -B ./install-gpu.py',
          ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code, @GPUOutput) then
          GPUOutcome := 'check'
        else if Code <> 0 then GPUOutcome := 'check';
      finally
        RuntimeProgress.Hide;
      end;
    end;
  except
    Log(GetExceptionMessage);
    GPUOutcome := 'check';
  end;
  Log('Optional NVIDIA engine: ' + GPUOutcome);
#endif
end;

procedure KernelOutput(const Line: String; const Error, FirstLine: Boolean);
begin
  if Error then Exit;
  if Pos('DF_PROGRESS=', Line) = 1 then begin
    Log(Line);
    RuntimeProgress.SetText(Copy(Line, 13, 110),
      'Preparing the first fit on this PC. This may take several minutes.');
  end;
  if Line = 'DF_KERNELS=ready' then KernelsReady := True;
end;

procedure PrepareKernels;
var
  Device: String;
  Code: Integer;
begin
#ifdef CudaLicenseFile
  KernelsReady := False;
  if GPUOutcome = 'ready' then Device := 'gpu' else Device := 'cpu';
  try
    RuntimeProgress.SetText('Preparing pilot and atlas calculations...',
      'Setup will reuse kernels already compiled on this PC.');
    RuntimeProgress.Show;
    try
      RuntimeProgress.Animate;
      ExtractTemporaryFile('warm-kernels.py');
      if not ExecAndLogOutput(ExpandConstant('{sys}\wsl.exe'),
        '-d DiffeoForge-Reference-4.3 --exec /opt/diffeoforge/reference/bin/python -I -B ./warm-kernels.py ' + Device,
        ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code, @KernelOutput) then
        KernelsReady := False
      else if Code <> 0 then begin
        Log(Format('Kernel preparation exit code %d.', [Code]));
        KernelsReady := False;
      end;
    finally
      RuntimeProgress.Hide;
    end;
  except
    Log(GetExceptionMessage);
    KernelsReady := False;
  end;
  if KernelsReady then Log('Kernels ready for ' + Device)
  else Log('Incomplete kernel preparation for ' + Device);
#endif
end;

function RequiredBytes(const Drive, AppDrive, TempDrive, EngineDrive: String;
  NeedDesktop, NeedArchive, NeedImage: Boolean): Int64;
begin
  // Lower bounds from the qualified RC1 bundle, gzip archive and Linux files.
  Result := 0;
#ifdef CudaLicenseFile
  if NeedDesktop and (Drive = AppDrive) then Result := Result + {#DesktopPayloadBytes};
#else
  if NeedDesktop and (Drive = AppDrive) then Result := Result + 697243183;
#endif
  if NeedArchive and (Drive = TempDrive) then Result := Result + 962341062;
  if NeedImage and (Drive = EngineDrive) then Result := Result + 2711539244;
end;

function StorageIssue: String;
var
  AppDrive, TempDrive, EngineDrive, Drive: String;
  Space, Total, Needed: Int64;
  I: Integer;
begin
  Result := '';
  AppDrive := UpperCase(ExtractFileDrive(WizardDirValue));
  TempDrive := UpperCase(ExtractFileDrive(ExpandConstant('{tmp}')));
  EngineDrive := UpperCase(ExtractFileDrive(ExpandConstant('{localappdata}')));
  for I := 1 to 3 do begin
    if I = 1 then Drive := AppDrive
    else if I = 2 then Drive := TempDrive
    else Drive := EngineDrive;
    Needed := RequiredBytes(Drive, AppDrive, TempDrive, EngineDrive,
      not DirExists(WizardDirValue), not PayloadExtracted,
      not DirExists(ExpandConstant('{localappdata}\DiffeoForge\runtimes\DiffeoForge-Reference-4.3')));
    if (Length(Drive) = 2) and (Needed > 0) and
       GetSpaceOnDisk64(AddBackslash(Drive), Space, Total) and (Space < Needed) then begin
      Result := 'Not enough space on ' + Drive + ' Setup needs at least ' +
        IntToStr((Needed + 1048575) div 1048576) + ' MiB free. Open Windows Settings > System > Storage, then try again.';
      Exit;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  NeedsRestart := False;
  Result := 'The CPU engine requires interactive license acceptance.';
  if WizardSilent or not TermsAccepted or not TermsShown then Exit;
  SupportDetails.Visible := False;
  CopyButton.Visible := False;
  SettingsButton.Visible := False;
  IssueCode := 0;
  Code := 1;
  if PendingRestart then begin
    NeedsRestart := True;
    Result := RestartInstructions;
    Exit;
  end;
  try
    Result := StorageIssue;
    if Result <> '' then begin
      IssueCode := 1;
      RuntimeDiagnostic := Result;
      Exit;
    end;
    Code := VerifyOrImportRuntime;
    Log(Format('Deformetrica runtime check returned %d.', [Code]));
    if Code = WslUpdateNeeded then begin
      Result := OfferWindowsStep(4);
      if Result = '' then Code := VerifyOrImportRuntime;
    end;
    case Code of
      0: begin
        Result := '';
        TryOptionalGPU;
        PrepareKernels;
      end;
      WslMissing: Result := OfferWindowsStep(1);
      PlatformDisabled: Result := OfferWindowsStep(2);
      WslUpdateNeeded: if Result = '' then Result := 'The WSL update did not restore the CPU engine. Ask IT to check WSL 2.';
      MissingComputeService: Result := 'The Windows Host Compute Service (vmcompute) is missing (1060). Ask IT to check Virtual Machine Platform.';
      ExistingRuntimeConflict: Result := 'An existing DiffeoForge-Reference-4.3 environment or folder conflicts with this build. Keep it intact and ask for help with the existing runtime.';
      ImportFailed: Result := 'The CPU engine could not be imported or verified. Check WSL 2, virtualization and free disk space before retrying.';
      InvalidRuntimeInput: Result := 'The runtime archive or destination failed verification. Check the installer checksum and the permissions on your local application data folder.';
    else
      Result := 'The CPU engine check failed. Ask IT to check Windows Subsystem for Linux 2.';
    end;
    if PendingRestart then begin
      NeedsRestart := True;
      Exit;
    end;
    if (Code <> 0) and (Code <> WslMissing) and (Code <> PlatformDisabled) and
       (Code <> WslUpdateNeeded) then begin
      if RuntimeDiagnostic <> '' then
        Result := RuntimeDiagnostic
      else
        Result := Result + Format(' (exit %d)', [Code]);
    end;
  except
    Log(GetExceptionMessage);
    Code := 1;
    Result := 'Setup could not prepare the CPU engine. Check free disk space and the permissions for this Windows account.';
  end;
  if Result <> '' then begin
    IssueCode := Code;
    RuntimeDiagnostic := Result;
    Log(Result);
    Result := Result + #13#10#13#10 + 'See the setup log at ' + ExpandConstant('{log}');
  end;
end;
#endif
