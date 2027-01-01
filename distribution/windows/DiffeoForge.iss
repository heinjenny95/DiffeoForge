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
  RestartInstructions = 'Close Setup, save your work and restart Windows. Then open this same installer again from your regular Windows account.';

var
  RuntimeConsent: TInputOptionWizardPage;
  RuntimeProgress: TOutputProgressWizardPage;
  RuntimeDiagnostic: String;
  WslRequested: Boolean;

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
  Result := True;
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
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = RuntimeConsent.ID then begin
    Result := RuntimeConsent.Values[0];
    if not Result then
      MsgBox('Accept the Deformetrica license to continue or cancel Setup.', mbInformation, MB_OK);
  end;
end;

function OfferWsl: String;
var
  Wsl: String;
  Code: Integer;
begin
  Wsl := ExpandConstant('{sys}\wsl.exe');
  Result := 'WSL 2 is required. Ask your Windows administrator to enable it, then reopen this installer.';
  if WizardSilent or not FileExists(Wsl) then Exit;
  if MsgBox('DiffeoForge needs WSL 2. Enable it now?'#13#10#13#10 +
    'Only the Windows WSL command will request administrator permission. Windows may retrieve components from Microsoft and require a restart. ' +
    'This step does not install Ubuntu.'#13#10#13#10 +
    'Choose No to leave Windows unchanged.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then Exit;
  if not ShellExec('runas', Wsl, '--install --no-distribution', ExpandConstant('{sys}'),
      SW_SHOWNORMAL, ewWaitUntilTerminated, Code) then begin
    Result := Format('Windows could not start WSL setup (%d). %s', [Code, SysErrorMessage(Code)]);
    Exit;
  end;
  Log(Format('Windows WSL setup returned %d.', [Code]));
  if (Code <> 0) and (Code <> 3010) then begin
    Result := Format('Windows could not enable WSL 2 (exit %d). Check Windows Update, virtualization and administrator access before trying again.', [Code]);
    Exit;
  end;
  WslRequested := True;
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
  if WslRequested then begin
    Result := RestartInstructions;
    Exit;
  end;
  try
    Code := VerifyOrImportRuntime;
    Log(Format('Deformetrica runtime check returned %d.', [Code]));
    case Code of
      0: Result := '';
      WslMissing: Result := OfferWsl;
      ExistingRuntimeConflict: Result := 'An existing DiffeoForge-Reference-4.3 environment or folder conflicts with this build. Keep it intact and ask for help with the existing runtime.';
      ImportFailed: Result := 'The CPU engine could not be imported or verified. Check WSL 2, virtualization and free disk space before retrying.';
      InvalidRuntimeInput: Result := 'The runtime archive or destination failed verification. Check the installer checksum and the permissions on your local application data folder.';
    else
      Result := 'The CPU engine check failed. Check that Windows PowerShell and WSL 2 are available.';
    end;
    if (Code <> 0) and (Code <> WslMissing) then begin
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
