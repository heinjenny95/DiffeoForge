# Windows PowerShell 5.1. Setup runs this as the installing user, never as SYSTEM.
# Exit codes shared with DiffeoForge.iss: 10 WSL prerequisite, 11 name/path
# conflict, 12 import/verification, 13 unsafe or invalid payload, 1 unexpected.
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
                Stop-RuntimeSetup 12 'WSL timed out. Check WSL and any pending import before retrying.'
            }
        }
        if (-not $outTask.Wait(5000) -or -not $errTask.Wait(5000)) {
            Stop-RuntimeSetup 12 'WSL did not finish responding. Check its status before retrying.'
        }
        $result = [pscustomobject]@{
            Code = $client.ExitCode
            Output = ConvertFrom-WslBytes $stdout
            ErrorText = ConvertFrom-WslBytes $stderr
            # A native UTF-8 warning can precede a UTF-16LE diagnostic.
            # Only use this fallback for ASCII system identifiers on failure.
            Diagnostic = [Text.Encoding]::ASCII.GetString($stderr.ToArray()).Replace([string][char]0, '')
        }
        if ($timedOut) {
            Assert-WslPrerequisites $result ($Arguments[0] -eq '--list' -and $Arguments[1] -eq '--quiet')
            Stop-RuntimeSetup 12 'WSL timed out. Check WSL and any pending import before retrying.'
        }
        return $result
    } finally {
        $stdout.Dispose()
        $stderr.Dispose()
        $client.Dispose()
    }
}

function Assert-WslPrerequisites($Result, [bool]$Initial = $false) {
    # Never suggest installing WSL again for a failed import or a broken
    # installation. Check stable HRESULTs/identifiers before generic advice.
    $detail = ('{0:X8} ' -f $Result.Code) + $Result.Output + ' ' + $Result.ErrorText + ' ' + $Result.Diagnostic
    if ($detail -match ('80370102|80370114|HCS_E_HYPERV_NOT_INSTALLED|HCS_E_SERVICE_NOT_AVAILABLE|' +
        'WSL_E_WSL2_NEEDED|Virtual Machine Platform|virtualization')) {
        Stop-RuntimeSetup 12 'Check firmware virtualization and the Virtual Machine Platform Windows feature. Restart Windows and check wsl --status.'
    }
    if ($detail -match ('800701BC|WSL_E_WSL2_KERNEL_FILE_NOT_FOUND|WSL_E_KERNEL_UPDATE_REQUIRED|' +
        'wsl(?:\.exe)?\s+--update\b|kernel component|must be updated')) {
        Stop-RuntimeSetup 12 'WSL needs an update. Run wsl --update, restart Windows if requested and check wsl --status.'
    }
    if ($detail -match '80040154|REGDB_E_CLASSNOTREG|WSL_E_INSTALL_PROCESS_FAILED|repair|reinstall') {
        Stop-RuntimeSetup 12 'Repair Windows Subsystem for Linux in Windows Settings and check wsl --status before retrying.'
    }
    if ($detail -match ('8007019E|WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED|optional component is not enabled|' +
        'press any key to install Windows Subsystem for Linux|wsl(?:\.exe)?\s+--install\b')) {
        if ($Initial -and -not (Test-Path -LiteralPath $target)) {
            Stop-RuntimeSetup 10 'Enable WSL 2 and restart Windows if requested.'
        }
        Stop-RuntimeSetup 12 'Check wsl --status, repair the existing WSL installation and restart Windows if requested.'
    }
}

function Assert-ManagedRuntime([int]$FailureCode) {
    $listing = Invoke-RuntimeWsl @('--list', '--verbose') 20
    if ($listing.Code -ne 0) { Assert-WslPrerequisites $listing }
    $name = [regex]::Escape($Distribution)
    $rows = @($listing.Output -split '\r?\n' | Where-Object { $_ -match "^\s*\*?\s*$name\s+" })
    if ($listing.Code -ne 0 -or $rows.Count -ne 1 -or
        $rows[0] -cnotmatch "^\s*\*?\s*$name\s+.+\s+2\s*$") {
        Stop-RuntimeSetup $FailureCode 'Expected exactly one DiffeoForge-Reference-4.3 registration using WSL 2. Check wsl --list --verbose.'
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
        Stop-RuntimeSetup 10 'Install WSL 2, restart Windows if requested and run Setup again.'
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
    } elseif ($list.Code -ne 0 -or $names.Count -eq 0 -or $list.Output -match '--install|--update|Press any key') {
        Assert-WslPrerequisites $list ($names -notcontains $Distribution)
        if ($list.Code -ne 0) {
            Stop-RuntimeSetup 12 'Cannot list distributions. Check wsl --status and retry after WSL is ready.'
        }
    }
    if ($names -contains $Distribution) {
        Assert-ManagedRuntime 11
        Write-Output 'Verified the existing DiffeoForge reference runtime. No import was needed.'
        exit 0
    }

    [void][IO.Directory]::CreateDirectory($InstallRoot)
    Assert-LocalRuntimePath $target
    if (Test-Path -LiteralPath $target) {
        Stop-RuntimeSetup 11 'An unregistered runtime folder already exists. Preserve it and review the previous installation.'
    }
    $import = Invoke-RuntimeWsl @('--import', $Distribution, $target, $Archive, '--version', '2') 2700
    if ($import.Code -ne 0) {
        Assert-WslPrerequisites $import
        Stop-RuntimeSetup 12 'Runtime import failed. Check free space, WSL status and any partial registration before retrying.'
    }
    Assert-ManagedRuntime 12
    Write-Output 'Installed and verified the DiffeoForge reference CPU runtime.'
    exit 0
} catch {
    Stop-RuntimeSetup 1 'Setup could not verify the runtime. Check local folder permissions and WSL status before retrying.'
} finally {
    if ($null -ne $stream) { $stream.Dispose() }
}
