# Windows PowerShell 5.1. Setup runs this as the installing user, never as SYSTEM.
# Exit codes shared with DiffeoForge.iss: 10 WSL prerequisite, 11 name/path
# conflict, 12 import/verification, 13 unsafe or invalid payload,
# 14 Virtual Machine Platform disabled, 15 missing vmcompute service,
# 16 WSL update required, 1 unexpected.
param(
    [Parameter(Mandatory = $true)][string]$Archive,
    [Parameter(Mandatory = $true)][string]$ExpectedSha256,
    [Parameter(Mandatory = $true)][string]$InstallRoot
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Distribution = 'DiffeoForge-Reference-4.3'
$Executable = '/opt/diffeoforge/reference/bin/deformetrica'
$Marker = '/opt/diffeoforge/reference/.diffeoforge-runtime'
$Check = '/opt/diffeoforge/reference/bin/df-check'

function Stop-RuntimeSetup([int]$Code, [string]$Message) {
    # Never relay arbitrary distribution output or environment details to Setup.
    [Console]::Error.WriteLine("DiffeoForge runtime ($Code): $Message")
    exit $Code
}

function Assert-LocalRuntimePath([string]$Path) {
    # Reject relative paths, device namespaces, alternate streams, ambiguous
    # trailing dots/spaces and links at any level, including broken junctions.
    if ($Path -cnotmatch '^[A-Za-z]:\\' -or
        $Path.Substring(3) -match '[:/"*?<>|\x00-\x1f]|[. ](?:\\|$)' -or
        [IO.Path]::GetFullPath($Path) -ne $Path) {
        Stop-RuntimeSetup 13 'Use ordinary absolute local paths for the runtime and archive.'
    }
    $item = $Path
    while ($item) {
        try {
            if ([IO.File]::GetAttributes($item) -band [IO.FileAttributes]::ReparsePoint) {
                Stop-RuntimeSetup 13 'A runtime or archive folder is linked. Use a local folder without links.'
            }
        } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] {
            # An absent destination is expected. Check its parents too.
        }
        $item = [IO.Path]::GetDirectoryName($item)
    }
}

function ConvertFrom-WslBytes([IO.MemoryStream]$Stream) {
    $data = $Stream.ToArray()
    if ($data.Length -ge 2 -and (($data[0] -eq 255 -and $data[1] -eq 254) -or
        ($data.Length % 2 -eq 0 -and $data -contains 0))) {
        return [Text.Encoding]::Unicode.GetString($data).TrimStart([char]0xfeff)
    }
    return [Text.Encoding]::UTF8.GetString($data).TrimStart([char]0xfeff)
}

function Invoke-RuntimeWsl([string[]]$Arguments, [int]$TimeoutSeconds = 120) {
    # WSL management commands commonly emit UTF-16LE. Linux commands use
    # UTF-8. Capture both streams as bytes so PS 5.1 does not turn a benign
    # stderr warning into a terminating NativeCommandError.
    $stage = switch ($Arguments[0]) {
        '--list'   { if ($Arguments[1] -eq '--quiet') { 'WSL detection' } else { 'WSL registration' } }
        '--status' { 'WSL 2 status' }
        '--import' { 'WSL import' }
        default    { 'WSL launch' }
    }
    $client = [Diagnostics.Process]::new()
    $stdout = [IO.MemoryStream]::new()
    $stderr = [IO.MemoryStream]::new()
    try {
        $start = $client.StartInfo
        $start.FileName = $wsl
        # Arguments are constants or validated file paths without quotes or
        # trailing separators. Do not invoke a shell or resolve wsl.exe on PATH.
        # WSL parses the raw command line. Quoting --list can turn it into a
        # shell command in the default distro instead of a management command.
        $start.Arguments = ($Arguments | ForEach-Object {
            if ($_ -match '\s') { '"' + $_ + '"' } else { $_ }
        }) -join ' '
        $start.UseShellExecute = $false
        $start.CreateNoWindow = $true
        $start.RedirectStandardInput = $true
        $start.RedirectStandardOutput = $true
        $start.RedirectStandardError = $true
        [void]$client.Start()
        $client.StandardInput.Close()
        $outTask = $client.StandardOutput.BaseStream.CopyToAsync($stdout)
        $errTask = $client.StandardError.BaseStream.CopyToAsync($stderr)
        $timedOut = -not $client.WaitForExit($TimeoutSeconds * 1000)
        if ($timedOut) {
            # Only our command-line client. Never terminate a distribution.
            if (-not $client.HasExited) { $client.Kill() }
            if (-not $client.WaitForExit(3000)) {
                Stop-RuntimeSetup 12 "$stage timed out. Ask IT to check whether Windows is still setting up WSL 2."
            }
        }
        if (-not $outTask.Wait(5000) -or -not $errTask.Wait(5000)) {
            Stop-RuntimeSetup 12 "$stage stopped responding. Ask IT to check WSL 2 before retrying."
        }
        $result = [pscustomobject]@{
            Stage = $stage
            Code = $client.ExitCode
            Output = ConvertFrom-WslBytes $stdout
            ErrorText = ConvertFrom-WslBytes $stderr
            # A native UTF-8 warning can precede a UTF-16LE diagnostic.
            # Only use this fallback for ASCII system identifiers on failure.
            Diagnostic = [Text.Encoding]::ASCII.GetString($stderr.ToArray()).Replace([string][char]0, '')
        }
        if ($timedOut) {
            Assert-WslPrerequisites $result ($Arguments[0] -eq '--list' -and $Arguments[1] -eq '--quiet')
            Stop-RuntimeSetup 12 "$stage timed out. Ask IT to check whether Windows is still setting up WSL 2."
        }
        return $result
    } finally {
        $stdout.Dispose()
        $stderr.Dispose()
        $client.Dispose()
    }
}

function Assert-VirtualMachinePlatform([string]$Stage) {
    # Win32_OptionalFeature reports 1 enabled, 2 disabled. Access can be
    # restricted on managed computers. An inconclusive query never requests
    # elevation or prevents WSL itself from demonstrating readiness.
    try {
        $features = @(CimCmdlets\Get-CimInstance -ClassName Win32_OptionalFeature -Filter "Name='VirtualMachinePlatform'" -Property Name,InstallState -OperationTimeoutSec 5 -ErrorAction Stop)
        if ($features.Count -ne 1 -or $features[0].Name -ne 'VirtualMachinePlatform') { return }
        $state = $features[0].InstallState
    } catch { return }
    if ($state -eq 2) {
        Stop-RuntimeSetup 14 "$Stage. Virtual Machine Platform is disabled. Setup can request this Windows feature for WSL 2."
    }
    if ($state -eq 1) { return 'enabled' }
}

function Get-VmComputeQueryCode {
    # Mirror WSL's read-only service configuration check. Ignore both output
    # streams, including translated text, service paths and account names.
    $probe = [Diagnostics.Process]::new()
    try {
        $start = $probe.StartInfo
        $start.FileName = [IO.Path]::Combine($system, 'sc.exe')
        $start.Arguments = 'qc vmcompute'
        $start.UseShellExecute = $false
        $start.CreateNoWindow = $true
        $start.RedirectStandardOutput = $true
        $start.RedirectStandardError = $true
        [void]$probe.Start()
        $outTask = $probe.StandardOutput.BaseStream.CopyToAsync([IO.Stream]::Null)
        $errTask = $probe.StandardError.BaseStream.CopyToAsync([IO.Stream]::Null)
        if (-not $probe.WaitForExit(5000)) {
            if (-not $probe.HasExited) { $probe.Kill() }
            return
        }
        if ($outTask.Wait(1000) -and $errTask.Wait(1000)) { return $probe.ExitCode }
    } catch {
        # A restricted computer may block this query and still run WSL.
        return
    } finally { $probe.Dispose() }
}

function Assert-WslPrerequisites($Result, [bool]$Initial = $false) {
    # Only emit labels assigned here and allowlisted identifiers. Never copy
    # arbitrary WSL diagnostics (including paths and Linux output) into Setup.
    $exitCode = '0x{0:X8}' -f $Result.Code
    $detail = "$exitCode " + $Result.Output + ' ' + $Result.ErrorText + ' ' + $Result.Diagnostic
    $platform = '0x80370102|0x80370114|HCS_E_HYPERV_NOT_INSTALLED|HCS_E_SERVICE_NOT_AVAILABLE|WSL_E_WSL2_NEEDED'
    $kernel = '0x800701BC|WSL_E_WSL2_KERNEL_FILE_NOT_FOUND|WSL_E_KERNEL_UPDATE_REQUIRED'
    $repair = '0x80040154|REGDB_E_CLASSNOTREG|WSL_E_INSTALL_PROCESS_FAILED'
    $missing = '0x8007019E|WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED'
    $access = '0x80070005|0x800704EC|E_ACCESSDENIED'
    $stage = $Result.Stage
    $virtualizationHint = $detail -match '\baka\.ms/enablevirtualization\b'
    # A successful status report can also advertise an optional update.
    # Only treat the command hint as required when the WSL operation failed.
    $updateRequired = $Result.Code -ne 0 -and $detail -match 'wsl(?:\.exe)?\s+--update\b'
    if ($stage -eq 'WSL 2 status' -and -not $updateRequired -and $detail -notmatch "\b($kernel)\b") {
        # WSL emits this warning even if the user simply lacks permission
        # to query vmcompute. WSL 1-only guidance is unrelated to WSL 2.
        if ($detail -match "\b($platform)\b") {
            $stage += " ($($Matches[1]))"
        } elseif (-not $virtualizationHint) { return }
        $query = Get-VmComputeQueryCode
        if ($query -eq 1060) {
            Stop-RuntimeSetup 15 "$stage. A Windows service needed for WSL 2 is missing (vmcompute, error 1060). Ask IT to repair Virtual Machine Platform."
        }
        if ($query -eq 5) { $script:vmComputeNote = ' Windows denied the vmcompute query (5).' }
        return
    }
    if ($detail -match "\b($platform|$kernel|$repair|$missing|$access)\b") {
        $id = $Matches[1]
        $stage += " ($id)"
    } else {
        $id = ''
        if ($Result.Code -ne 0) { $stage += " (exit $exitCode)" }
    }
    if ($id -match $access) {
        Stop-RuntimeSetup 12 "$stage. Windows denied access. Ask IT to check WSL 2 permissions and device policy."
    }
    if ($id -match $kernel -or (-not $id -and $updateRequired)) {
        Stop-RuntimeSetup 16 "$stage. WSL needs an update. You can update it through Setup or ask IT for help."
    }
    if ($id -match $repair) {
        Stop-RuntimeSetup 12 "$stage. Ask IT to repair Windows Subsystem for Linux in Windows Settings."
    }
    # The translated text can mention --install even when WSL is already
    # installed. A hypervisor error does not by itself identify a BIOS issue.
    if ($id -match $platform -or (-not $id -and $virtualizationHint)) {
        $state = Assert-VirtualMachinePlatform $stage
        $feature = if ($state -eq 'enabled') { 'Virtual Machine Platform is enabled.' } else { 'Ask IT to check Virtual Machine Platform.' }
        Stop-RuntimeSetup 12 "$stage. WSL 2 cannot start. $feature$vmComputeNote Ask IT to check Hyper-V Host Compute Service (vmcompute) and WSL 2 policy."
    }
    if ($id -match $missing -or $detail -match ('optional component is not enabled|' +
        'press any key to install Windows Subsystem for Linux|wsl(?:\.exe)?\s+--install\b(?!\s+--no-distribution)')) {
        if ($Initial -and -not (Test-Path -LiteralPath $target)) {
            Stop-RuntimeSetup 10 "$stage. Setup can install WSL 2. Restart Windows only if prompted."
        }
        Stop-RuntimeSetup 12 "$stage. Ask IT to repair the existing WSL installation."
    }
}

function Assert-ManagedRuntime([int]$FailureCode) {
    $listing = Invoke-RuntimeWsl @('--list', '--verbose') 20
    if ($listing.Code -ne 0) { Assert-WslPrerequisites $listing }
    $name = [regex]::Escape($Distribution)
    $rows = @($listing.Output -split '\r?\n' | Where-Object { $_ -match "^\s*\*?\s*$name\s+" })
    if ($listing.Code -ne 0 -or $rows.Count -ne 1 -or
        $rows[0] -cnotmatch "^\s*\*?\s*$name\s+.+\s+2\s*$") {
        Stop-RuntimeSetup $FailureCode 'Setup could not verify DiffeoForge-Reference-4.3 in WSL 2. Keep the existing installation and ask IT for help.'
    }
    $identity = Invoke-RuntimeWsl @('-d', $Distribution, '--exec', '/bin/cat', $Marker)
    if ($identity.Code -ne 0) { Assert-WslPrerequisites $identity }
    $expectedMarker = "DiffeoForge-Reference-4.3/4.3.0/1`n"
    if ($identity.Code -ne 0 -or -not [string]::Equals($identity.Output, $expectedMarker, [StringComparison]::Ordinal)) {
        Stop-RuntimeSetup $FailureCode 'The named distribution lacks the exact managed runtime marker. Preserve it and check the installation.'
    }
    $help = Invoke-RuntimeWsl @('-d', $Distribution, '--exec', $Executable, '--help')
    if ($help.Code -ne 0) { Assert-WslPrerequisites $help }
    # The pinned 4.3.0 CLI emits "version 4.3.0" on its own help line.
    $versions = @($help.Output -split '\r?\n' | ForEach-Object { $_.Trim() } |
        Where-Object { $_ -match '^(?:Deformetrica\s+)?version\s+|^Deformetrica\s+\d' })
    if ($help.Code -ne 0 -or $versions.Count -ne 1 -or
        $versions[0] -notmatch '^(?:Deformetrica (?:version )?|version )4\.3\.0$') {
        Stop-RuntimeSetup $FailureCode 'The managed executable did not report Deformetrica 4.3.0. Check the runtime installation.'
    }
    $checkResult = Invoke-RuntimeWsl @('-d', $Distribution, '--exec', $Check)
    if ($checkResult.Code -ne 0) { Assert-WslPrerequisites $checkResult }
    if ($checkResult.Code -ne 0 -or $checkResult.Output -cnotmatch '(?:\A|\n)DF_REFERENCE_CPU_OK(?:\r?\n)?\z') {
        Stop-RuntimeSetup $FailureCode 'The reference CPU check failed. Review the installed runtime before fitting.'
    }
}

$script:vmComputeNote = ''
$stream = $null
try {
    $local = [Environment]::GetFolderPath('LocalApplicationData')
    if (-not $local -or $InstallRoot -ne [IO.Path]::Combine($local, 'DiffeoForge\runtimes')) {
        Stop-RuntimeSetup 13 'Use the current Windows user account and its DiffeoForge runtime folder.'
    }
    $target = [IO.Path]::Combine($InstallRoot, $Distribution)
    Assert-LocalRuntimePath $target
    Assert-LocalRuntimePath $Archive
    if ($ExpectedSha256 -notmatch '\A[0-9a-f]{64}\z' -or -not [IO.File]::Exists($Archive)) {
        Stop-RuntimeSetup 13 'The bundled runtime archive or checksum is missing. Obtain a complete installer.'
    }
    # Keep a read-only handle through import to prevent replacement after hashing.
    $stream = [IO.File]::Open($Archive, 'Open', 'Read', 'Read')
    $sha256 = [Security.Cryptography.SHA256]::Create()
    try {
        $digest = [BitConverter]::ToString($sha256.ComputeHash($stream)).Replace('-', '')
    } finally {
        $sha256.Dispose()
    }
    if ($stream.Length -eq 0 -or $digest -ne $ExpectedSha256) {
        Stop-RuntimeSetup 13 'The bundled runtime archive failed SHA-256 verification. Obtain a complete installer.'
    }
    $system = if ([Environment]::Is64BitProcess) { [Environment]::SystemDirectory }
              else { [IO.Path]::Combine([Environment]::GetFolderPath('Windows'), 'Sysnative') }
    $wsl = [IO.Path]::Combine($system, 'wsl.exe')
    if (-not [IO.File]::Exists($wsl)) {
        Stop-RuntimeSetup 10 'Setup can install WSL 2. Restart Windows only if prompted.'
    }
    # Close stdin and bound even the Windows stub's interactive install prompt.
    $list = Invoke-RuntimeWsl @('--list', '--quiet') 20
    $names = @($list.Output -split '\r?\n' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $message = $list.Output + ' ' + $list.ErrorText + ' ' + $list.Diagnostic
    # Some WSL versions return an error for an empty first-time install.
    # Their instructions also mention --install, so identify that case first.
    $empty = 'WSL_E_DEFAULT_DISTRO_NOT_FOUND|no installed distributions|keine installierten Distributionen'
    # Translated empty-list guidance pairs the online catalogue command with
    # the install command. An install hint alone is not evidence of an empty list.
    $guidance = $message -match 'wsl(?:\.exe)?\s+--list\s+--online\b' -and
        $message -match 'wsl(?:\.exe)?\s+--install\b'
    if (($message -match $empty -or $guidance) -and $names -notcontains $Distribution) {
        $names = @()
    } elseif ($list.Code -ne 0 -or $list.Output -match '--install|--update|Press any key') {
        Assert-WslPrerequisites $list ($names -notcontains $Distribution)
        if ($list.Code -ne 0) {
            Stop-RuntimeSetup 12 ('WSL detection failed (exit 0x{0:X8}). Ask IT to check WSL 2 on this computer.' -f $list.Code)
        }
    }
    if ($names -contains $Distribution) {
        Assert-ManagedRuntime 11
        Write-Output 'Verified the existing DiffeoForge reference runtime. No import was needed.'
        exit 0
    }

    if (Test-Path -LiteralPath $target) {
        Stop-RuntimeSetup 11 'WSL lists no matching distribution, but its runtime folder already exists. Preserve it and ask IT to check the previous import.'
    }
    # Only a confirmed disabled feature or missing service blocks preflight.
    # The import itself tests WSL 2 when the status report is ambiguous.
    $null = Assert-VirtualMachinePlatform 'Before WSL import'
    $status = Invoke-RuntimeWsl @('--status') 20
    Assert-WslPrerequisites $status
    [void][IO.Directory]::CreateDirectory($InstallRoot)
    Assert-LocalRuntimePath $target
    if (Test-Path -LiteralPath $target) {
        Stop-RuntimeSetup 11 'The runtime folder appeared during setup. Preserve it and check the previous installation.'
    }
    $import = Invoke-RuntimeWsl @('--import', $Distribution, $target, $Archive, '--version', '2') 2700
    if ($import.Code -ne 0) {
        Assert-WslPrerequisites $import
        Stop-RuntimeSetup 12 ('WSL import failed (exit 0x{0:X8}). Check free space in Windows Settings > System > Storage. Ask IT to check the installation before retrying.' -f $import.Code)
    }
    Assert-ManagedRuntime 12
    Write-Output 'Installed and verified the DiffeoForge reference CPU runtime.'
    exit 0
} catch {
    Stop-RuntimeSetup 1 'Setup could not verify the runtime. Ask IT to check folder permissions and WSL 2.'
} finally {
    if ($null -ne $stream) { $stream.Dispose() }
}
