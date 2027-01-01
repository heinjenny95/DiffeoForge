from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
CONTRACT = (
    ROOT
    / "distribution"
    / "windows"
    / "reference-runtime-payload-contract-v0.1.json"
)
INSTALLER = ROOT / "distribution" / "windows" / "DiffeoForge.iss"
INSTALLER_HELPER = (
    ROOT / "distribution" / "windows" / "install-reference-runtime.ps1"
)


def test_reference_runtime_payload_contract_retains_identity_and_license_boundary() -> None:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))

    assert contract["launcher"] == {
        "type": "wsl",
        "distribution": "DiffeoForge-Reference-4.3",
        "executable": "/opt/diffeoforge/reference/bin/deformetrica",
    }
    assert contract["engine"]["version"] == "4.3.0"
    assert contract["engine"]["commercial_use_permitted"] is False
    assert contract["archive"]["network_download_during_install"] is False
    assert contract["archive"]["overwrite_existing_distribution"] is False
    assert contract["public_distribution_authorized"] is False
    assert contract["release_authorized"] is False


def test_inno_installer_requires_hash_and_license_for_optional_runtime_payload() -> None:
    script = INSTALLER.read_text(encoding="utf-8")

    assert "#ifdef ReferenceRuntimeArchive" in script
    assert "#error ReferenceRuntimeSha256 is required" in script
    assert "#error ReferenceRuntimeLicenseFile is required" in script
    assert "DEFORMETRICA-LICENSE.txt" in script
    assert "install-reference-runtime.ps1" in script
    assert "-ExpectedSha256" in script
    assert "PrepareToInstall" in script
    assert "ExecAndLogOutput" in script


def test_runtime_installer_helper_never_overwrites_an_existing_distribution() -> None:
    script = INSTALLER_HELPER.read_text(encoding="utf-8")
    assert "$Distribution = 'DiffeoForge-Reference-4.3'" in script
    assert "[Security.Cryptography.SHA256]::Create()" in script
    assert "'--import', $Distribution" in script
    assert "--unregister" not in script
    assert "Remove-Item" not in script
    assert "Get-Command wsl.exe" not in script


# This program runs instead of wsl.exe, even if the machine has WSL installed.
# Never add a user-selectable WSL executable override to the shipped helper.
_FAKE = r"""
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
if sys.platform == "win32":
    import ctypes

    raw = ctypes.windll.kernel32.GetCommandLineW
    raw.restype = ctypes.c_wchar_p
    assert f'"{args[0]}"' not in raw(), "WSL treats quoted switches as Linux commands"
base = Path(__file__).parent
mode = os.environ["DF_FAKE_CASE"]
name = "DiffeoForge-Reference-4.3"
with (base / "calls.jsonl").open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(args) + "\n")
sys.stderr.buffer.write(b"warning from private runtime, never log this\n")
if args == ["--list", "--quiet"]:
    if mode in ("prompt", "hang"):
        import time

        assert sys.stdin.buffer.read(1) == b""
        sys.stdout.buffer.write("Press any key to install Windows Subsystem for Linux".encode(
            "utf-16-le"))
        sys.stdout.buffer.flush()
        if mode == "hang":
            time.sleep(60)
        sys.exit(0)
    failures = {
        "update": "wsl.exe --install / wsl.exe --update",
        "kernel": "0x800701bc",
        "virtualization": "0x80370102: wsl.exe --install --no-distribution",
        "disabled-platform": "Wsl/Service/CreateInstance/CreateVm/HCS/HCS_E_HYPERV_NOT_INSTALLED",
        "enabled-platform": "Wsl/Service/CreateInstance/CreateVm/HCS/HCS_E_HYPERV_NOT_INSTALLED",
        "virtualization-unrelated": "This has nothing to do with virtualization",
        "policy": "No access to Virtual Machine Platform. Wsl/Service/0x800704ec",
        "missing-both": "0x8007019e: enable virtualization and run wsl.exe --install",
        "localized-platform": "VM-Plattform aktivieren: wsl.exe --install --no-distribution",
        "repair": "REGDB_E_CLASSNOTREG: wsl.exe --install",
    }
    if mode in failures:
        sys.stderr.buffer.write(failures[mode].encode("utf-16-le"))
        sys.exit(1)
    if mode == "empty-localized":
        sys.stdout.buffer.write((
            "Consultez 'wsl.exe --list --online' pour voir les distributions\r\n"
            "et utilisez 'wsl.exe --install <Distro>' pour installer.\r\n"
        ).encode("utf-16-le"))
        sys.exit(1)
    if mode == "empty-symbolic":
        sys.stderr.buffer.write("WSL_E_DEFAULT_DISTRO_NOT_FOUND".encode("utf-16-le"))
        sys.exit(1)
    if mode == "empty-german" or mode.startswith("status-"):
        sys.stderr.buffer.write((
            "Windows-Subsystem für Linux verfügt über keine installierten Distributionen.\r\n"
            "wsl.exe --list --online und wsl.exe --install <Distro>\r\n"
        ).encode("utf-16-le"))
        sys.exit(1)
    if mode == "warning":
        sys.stderr.write("Optional update: wsl.exe --update")
    if mode in ("disabled", "existing-disabled"):
        sys.stderr.buffer.write("0x8007019e".encode("utf-16-le"))
        sys.exit(1)
    if mode == "unknown":
        sys.exit(5)
    if mode == "empty":
        sys.stdout.buffer.write("WSL has no installed distributions.\r\n".encode("utf-16"))
        sys.exit(1)
    if mode in ("none", "first-disabled", "first-denied", "first-unknown", "first-other",
                "first-ambiguous", "first-disabled-late"):
        sys.exit(0)
    if mode in ("partial", "imported-bad", "conflict", "prerequisite"):
        name += "-old"
    sys.stdout.buffer.write(("Ubuntu\r\n" + name + "\r\n").encode("utf-16-le"))
elif args == ["--status"]:
    message = "Standardversion: 2\r\n"
    if mode in ("status-enabled", "status-disabled", "status-denied", "status-unknown",
                "status-missing", "status-hcs-denied", "status-hcs", "status-blocked"):
        message += (
            "WSL2 kann nicht gestartet werden, da die Virtualisierung auf diesem Computer "
            "nicht aktiviert ist.\r\nwsl.exe --install --no-distribution\r\n"
            "https://aka.ms/enablevirtualization\r\n"
        )
    if mode == "status-id":
        sys.stderr.buffer.write("Wsl/Service/HCS_E_HYPERV_NOT_INSTALLED".encode("utf-16-le"))
        sys.exit(1)
    if mode == "status-kernel":
        sys.stderr.buffer.write("WSL_E_KERNEL_UPDATE_REQUIRED".encode("utf-16-le"))
        sys.exit(1)
    if mode == "status-update":
        sys.stderr.buffer.write("Bitte wsl.exe --update ausführen.".encode("utf-16-le"))
        sys.exit(1)
    if mode == "status-optional":
        message += "Optionales Update: wsl.exe --update\r\n"
    if mode == "status-wsl1":
        message += (
            "WSL1 wird nicht unterstützt. WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED\r\n"
            "wsl.exe --install --no-distribution\r\n"
        )
    if mode == "status-unsupported":
        sys.exit(87)
    sys.stdout.buffer.write(message.encode("utf-16-le"))
elif args == ["qc", "vmcompute"]:
    print("private service configuration 1060")
    if mode in ("status-denied", "status-hcs-denied"):
        sys.exit(5)
    if mode in ("status-missing", "status-id"):
        sys.stdout.buffer.write((
            "[SC] OpenService FEHLER 1060:\r\n"
            "Der angegebene Dienst ist kein installierter Dienst.\r\n"
        ).encode("utf-16-le"))
        sys.exit(1060)
    if mode == "status-unknown":
        sys.exit(87)
    sys.exit(0)
elif args[0] == "--import":
    assert args[1] == name and args[4:] == ["--version", "2"]
    assert Path(args[3]).read_bytes() == b"public payload"
    if mode in ("prerequisite", "first-disabled-late", "status-hcs", "status-hcs-denied"):
        sys.stderr.write("HCS_E_HYPERV_NOT_INSTALLED")
        sys.exit(1)
    target = Path(args[2])
    target.mkdir()
    (target / "sentinel").write_bytes(b"keep")
    sys.exit(2 if mode == "partial" else 0)
elif args == ["--list", "--verbose"]:
    state = "1" if mode == "wsl1" else "2"
    row = "* " + name + "    Beendet    " + state + "\r\n"
    sys.stdout.buffer.write(("  NAME    STATUS   VERSION\r\n" + row).encode("utf-16-le"))
elif args[:3] == ["-d", name, "--exec"]:
    if args[3:] == ["/bin/cat", "/opt/diffeoforge/reference/.diffeoforge-runtime"]:
        if mode == "existing-kernel":
            sys.stderr.write("WSL_E_WSL2_KERNEL_FILE_NOT_FOUND")
            sys.exit(1)
        if mode == "launch-disabled":
            sys.stderr.write("Wsl/Service/CreateVm/HCS/0x80370114")
            sys.exit(1)
        marker = "wrong" if mode in ("foreign", "imported-bad") else name + "/4.3.0/1"
        sys.stdout.buffer.write(marker.encode() + (b"" if mode == "short-marker" else b"\n"))
    elif args[3:] == ["/opt/diffeoforge/reference/bin/deformetrica", "--help"]:
        print("usage: deformetrica [-h] {estimate,compute,initialize,finalize,gui} ...")
        print("version " + ("4.3.0.post1" if mode == "version" else "4.3.0"))
    elif args[3:] == ["/opt/diffeoforge/reference/bin/df-check"]:
        print("DF_REFERENCE_CPU_OK", file=sys.stderr if mode == "stderr" else sys.stdout)
        if mode == "trailing":
            print("unexpected")
        sys.exit(1 if mode == "bad-cpu" else 0)
    else:
        sys.exit(77)
else:
    sys.exit(78)
"""

# In production the query is read-only. In these tests the host's WSL status
# and optional Windows features must never influence the result.
_FAKE_CIM = r"""
function Get-TestFeature($ClassName, $Filter, $Property, $OperationTimeoutSec, $ErrorAction) {
    if ($ClassName -ne 'Win32_OptionalFeature' -or $Filter -ne "Name='VirtualMachinePlatform'") {
        exit 80
    }
    $script:Queries += 1
    $disabled = [pscustomobject]@{Name='VirtualMachinePlatform'; InstallState=2}
    switch ($env:DF_FAKE_CASE) {
        { $_ -in 'enabled-platform', 'status-enabled', 'status-hcs', 'status-hcs-denied' } {
            return [pscustomobject]@{Name='VirtualMachinePlatform'; InstallState=1}
        }
        { $_ -in 'first-denied', 'status-denied' } { throw 'private runtime' }
        'first-unknown' { return [pscustomobject]@{Name='VirtualMachinePlatform'; InstallState=4} }
        'first-other' { return [pscustomobject]@{Name='Other'; InstallState=2} }
        'first-ambiguous' { return @($disabled, $disabled) }
        'first-disabled-late' { if ($script:Queries -gt 1) { return $disabled } }
        { $_ -in 'first-disabled', 'missing-both', 'disabled-platform', 'launch-disabled',
                 'existing', 'conflict', 'status-disabled' } { return $disabled }
    }
}
$script:Queries = 0
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell 5.1 runtime contract")
@pytest.mark.parametrize(("mode", "expected", "last_call"), [
    ("none", 0, "df-check"),
    ("empty", 0, "df-check"),
    ("empty-localized", 0, "df-check"),
    ("empty-symbolic", 0, "df-check"),
    ("empty-german", 0, "df-check"),
    ("status-enabled", 0, "df-check"),
    ("status-disabled", 14, "--quiet"),
    ("status-denied", 0, "df-check"),
    ("status-unknown", 0, "df-check"),
    ("status-missing", 15, "vmcompute"),
    ("status-id", 15, "vmcompute"),
    ("status-kernel", 16, "--status"),
    ("status-update", 16, "--status"),
    ("status-optional", 0, "df-check"),
    ("status-hcs", 12, "2"),
    ("status-hcs-denied", 12, "2"),
    ("status-blocked", 0, "df-check"),
    ("status-wsl1", 0, "df-check"),
    ("status-unsupported", 0, "df-check"),
    ("first-disabled", 14, "--quiet"),
    ("first-disabled-late", 14, "2"),
    ("first-denied", 0, "df-check"),
    ("first-unknown", 0, "df-check"),
    ("first-other", 0, "df-check"),
    ("first-ambiguous", 0, "df-check"),
    ("existing", 0, "df-check"),
    ("warning", 0, "df-check"),
    ("existing-kernel", 16, ".diffeoforge-runtime"),
    ("existing-disabled", 12, "--quiet"),
    ("update", 16, "--quiet"),
    ("kernel", 16, "--quiet"),
    ("virtualization", 12, "--quiet"),
    ("virtualization-unrelated", 12, "--quiet"),
    ("policy", 12, "--quiet"),
    ("localized-platform", 12, "--quiet"),
    ("disabled-platform", 14, "--quiet"),
    ("enabled-platform", 12, "--quiet"),
    ("missing-both", 10, "--quiet"),
    ("launch-disabled", 14, ".diffeoforge-runtime"),
    ("repair", 12, "--quiet"),
    ("disabled", 10, "--quiet"),
    ("prompt", 10, "--quiet"),
    ("hang", 10, "--quiet"),
    ("junction", 13, None),
    ("missing", 10, None),
    ("unknown", 12, "--quiet"),
    ("conflict", 11, "--quiet"),
    ("wsl1", 11, "--verbose"),
    ("foreign", 11, ".diffeoforge-runtime"),
    ("short-marker", 11, ".diffeoforge-runtime"),
    ("version", 11, "--help"),
    ("stderr", 11, "df-check"),
    ("trailing", 11, "df-check"),
    ("bad-cpu", 11, "df-check"),
    ("partial", 12, "2"),
    ("prerequisite", 12, "2"),
    ("imported-bad", 12, ".diffeoforge-runtime"),
    ("bad-hash", 13, None),
    ("wrong-root", 13, None),
    ("traversal", 13, None),
])
def test_powershell_runtime_helper(tmp_path, mode, expected, last_call):
    local = tmp_path / "Lokal Käfer [test]"
    local.mkdir()
    archive = local / "runtime package.tar.gz"
    archive.write_bytes(b"public payload")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    root = local / "DiffeoForge/runtimes"
    target = root / "DiffeoForge-Reference-4.3"
    if mode == "junction":
        import _winapi

        outside = tmp_path / "outside"
        outside.mkdir()
        _winapi.CreateJunction(str(outside), str(local / "DiffeoForge"))
    if mode in ("existing", "conflict", "existing-disabled"):
        target.mkdir(parents=True)
        (target / "sentinel").write_bytes(b"keep")

    # Rewrite a disposable copy instead of changing PATH or the real user's profile.
    script = INSTALLER_HELPER.read_text(encoding="utf-8")
    assert script.count("[IO.Path]::Combine($system, 'wsl.exe')") == 1
    script = script.replace("[IO.Path]::Combine($system, 'wsl.exe')", "$env:DF_FAKE_EXE")
    assert script.count("[IO.Path]::Combine($system, 'sc.exe')") == 1
    script = script.replace("[IO.Path]::Combine($system, 'sc.exe')", "$env:DF_SERVICE_EXE")
    script = script.replace("[Environment]::GetFolderPath('LocalApplicationData')", "$env:DF_LOCAL")
    assert script.count(r"CimCmdlets\Get-CimInstance") == 1
    script = script.replace(r"CimCmdlets\Get-CimInstance", "Get-TestFeature")
    script = script.replace("$stream = $null", _FAKE_CIM + "\n$stream = $null")
    script = script.replace("$start.Arguments = ", "$start.Arguments = '-I -B -S fake.py ' + ")
    if mode == "hang":
        script = script.replace("'--quiet') 20", "'--quiet') 2")
    assert "$wsl = $env:DF_FAKE_EXE" in script
    assert "wsl.exe'" not in script
    assert "sc.exe'" not in script
    helper = tmp_path / "test.ps1"
    helper.write_text(script, encoding="utf-8")
    (tmp_path / "fake.py").write_text(_FAKE, encoding="utf-8")
    result = subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-NoLogo", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", str(helper),
            "-Archive", str(local / ".." / local.name / archive.name
                            if mode == "traversal" else archive),
            "-ExpectedSha256", "0" * 64 if mode == "bad-hash" else digest,
            "-InstallRoot", str(local if mode == "wrong-root" else root),
        ],
        env={
            **os.environ,
            "DF_FAKE_CASE": mode,
            "DF_LOCAL": str(local),
            "DF_FAKE_EXE": str(tmp_path / "absent.exe") if mode == "missing" else sys.executable,
            "DF_SERVICE_EXE": (
                str(tmp_path / "absent.exe") if mode == "status-blocked" else sys.executable
            ),
        },
        cwd=tmp_path, capture_output=True, timeout=30,
    )
    assert result.returncode == expected, (result.stdout, result.stderr)
    assert b"private runtime" not in result.stderr + result.stdout
    assert b"private service" not in result.stderr + result.stdout
    displayed = (result.stdout + result.stderr).lower()
    for instruction in (b"--", b"powershell", b"cmd.exe", b"sc.exe", b"wsl.exe", b"delete"):
        assert instruction not in displayed
    assert len(result.stderr) <= 350
    if expected == 14:
        assert b"Virtual Machine Platform is disabled" in result.stderr
    if last_call in ("vmcompute", "--status") or mode in ("first-disabled", "status-disabled"):
        assert not root.exists()
    if expected == 15:
        assert b"WSL 2 status" in result.stderr
        assert b"vmcompute" in result.stderr and b"1060" in result.stderr
        assert b"missing" in result.stderr and b"Ask IT" in result.stderr
        assert b"OpenService" not in result.stderr
    if mode == "status-id":
        assert b"HCS_E_HYPERV_NOT_INSTALLED" in result.stderr
    if mode in ("enabled-platform", "status-hcs", "status-hcs-denied"):
        assert b"Virtual Machine Platform is enabled" in result.stderr
        assert b"vmcompute" in result.stderr
        assert b"firmware" not in result.stderr.lower()
    if mode == "status-hcs-denied":
        assert b"vmcompute query (5)" in result.stderr
    if mode in ("enabled-platform", "disabled-platform"):
        assert b"WSL detection (HCS_E_HYPERV_NOT_INSTALLED)" in result.stderr
    if mode in ("prerequisite", "first-disabled-late", "status-hcs", "status-hcs-denied"):
        assert b"WSL import (HCS_E_HYPERV_NOT_INSTALLED)" in result.stderr
    if mode == "launch-disabled":
        assert b"WSL launch (0x80370114)" in result.stderr
    if mode == "policy":
        assert b"0x800704ec" in result.stderr
        assert b"denied access" in result.stderr
    if mode == "virtualization-unrelated":
        assert b"Virtual Machine Platform" not in result.stderr
    if mode == "virtualization":
        assert b"0x80370102" in result.stderr
    if mode in ("virtualization", "prerequisite"):
        assert b"Virtual Machine Platform" in result.stderr
    if expected == 16:
        assert b"WSL needs an update" in result.stderr
        assert b"Setup" in result.stderr
    if mode == "status-kernel":
        assert b"WSL_E_KERNEL_UPDATE_REQUIRED" in result.stderr
    if mode == "kernel":
        assert b"0x800701bc" in result.stderr
    if mode in ("repair", "existing-disabled"):
        assert b"repair" in result.stderr.lower()
    trace = tmp_path / "calls.jsonl"
    if mode == "junction":
        assert not list(outside.iterdir())
    if last_call is None:
        assert not trace.exists()
        return
    calls = [json.loads(row) for row in trace.read_text(encoding="utf-8").splitlines()]
    assert calls[-1][-1].endswith(last_call), calls
    imports = [args for args in calls if args[0] == "--import"]
    queries = [args for args in calls if args[0] == "qc"]
    if mode in ("status-enabled", "status-denied", "status-missing", "status-id",
                "status-hcs", "status-hcs-denied", "status-unknown"):
        assert queries == [["qc", "vmcompute"]]
        assert calls[1:3] == [["--status"], ["qc", "vmcompute"]]
    else:
        assert not queries
    first_install = mode in (
        "none", "empty", "empty-localized", "empty-symbolic", "empty-german",
        "first-denied", "first-other", "first-ambiguous", "first-unknown",
        "status-wsl1", "status-unsupported", "status-unknown", "status-blocked",
        "status-denied", "status-enabled", "status-optional",
    )
    if first_install or mode in (
        "partial", "imported-bad", "prerequisite", "first-disabled-late",
        "status-hcs", "status-hcs-denied",
    ):
        assert calls[:2] == [["--list", "--quiet"], ["--status"]]
        assert imports == [["--import", target.name, str(target), str(archive), "--version", "2"]]
    else:
        assert not imports
        if last_call not in ("vmcompute", "--status"):
            assert ["--status"] not in calls
    if first_install or mode in (
        "existing", "conflict", "existing-disabled", "partial", "imported-bad"
    ):
        assert (target / "sentinel").read_bytes() == b"keep"
