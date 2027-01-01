# Install DiffeoForge Desktop

These instructions cover the desktop test packages. The public 1.0.0
installers have yet to be qualified. Check the version and system requirements
that came with your package. If a trusted provider supplies a SHA-256 checksum,
compare it with the download before opening it.

You can inspect meshes and check alignment with the desktop alone. **Pilot fits
and atlas computation require Deformetrica 4.3.0.** The way you get this
runtime depends on the package.

## Windows

**For the internal CPU test, use the file ending in
`Windows-x64-CPU-with-Deformetrica-Setup-r2.exe`.** It contains the desktop,
Deformetrica 4.3.0, Python and their CPU dependencies. Use an Intel or AMD
x64 PC running Windows 11 or Windows 10 build 19041 or newer. The older
`Windows-CPU-x86_64-Setup.exe` contains the desktop only.

1. Save the EXE in your local Downloads folder. Open it normally from
   the Windows account you will use for DiffeoForge. Read both
   licences. The test installer is unsigned. If your organisation blocks it,
   consult IT and leave Windows protections enabled.
2. The engine runs in Windows Subsystem for Linux 2 (WSL 2). If Setup offers
   to enable WSL or Virtual Machine Platform, Windows may need administrator
   approval and an internet connection to Microsoft. On a managed PC,
   consult IT if you cannot enable these features.
   See [Microsoft's WSL requirements](https://learn.microsoft.com/windows/wsl/install).
3. If prompted, save your work. **Restart now** followed by **Finish** asks
   Windows to restart and reopens Setup once when you sign back in. The
   default is **I will restart later**. In that case, or if automatic
   reopening is unavailable, restart Windows and open the same EXE yourself.
   Keep it in the same location with the same name. The r2 installer can
   restore your licence confirmations, destination and shortcut choices
   once within three days. Earlier installers did not save those choices.
4. Keep Setup open while it imports and verifies the engine. A matching
   installation can be reused. Open **DiffeoForge** from Start and select
   CPU. The first pilot can spend several minutes compiling numerical
   kernels. Your existing GPU runtime is separate from this CPU package.
5. Check runtime readiness in the application before starting a fit. If
   verification fails, run `wsl --list --verbose` in PowerShell. A managed
   installation should list `DiffeoForge-Reference-4.3` with version `2`.
   An older private setup may detect a different distribution. Keep the
   diagnostic message and ask the provider for help before changing it.
   Removing the desktop leaves the runtime in place. Unregistering a
   distribution deletes its contents.

An empty distribution list is normal before the first import. You do not
need to install Ubuntu or WSL 1. If WSL reports a virtualization problem
even though Virtual Machine Platform is enabled, keep the exact error code.
Run `wsl.exe --version`, `sc.exe qc vmcompute` and `sc.exe query vmcompute`
from the same account. These commands only read the Windows configuration.
Windows error 1060 means the service is missing. If your organisation
permits it, check the feature state in an administrator PowerShell window.

```powershell
Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform | Select-Object State
```

If the state is `EnablePending`, save your work and restart Windows.
If it is `Enabled` but `vmcompute` still returns 1060, ask IT to check
the Windows installation. Run DiffeoForge Setup from your regular account
after the service is available. The [WSL status check](https://github.com/microsoft/WSL/blob/2.7.7/src/windows/common/WslClient.cpp#L1099-L1105)
alone cannot identify a firmware setting.

## macOS

1. Check **About This Mac**. Choose the `AppleSilicon.dmg` for an Apple
   M-series chip or the `Intel.dmg` for an Intel processor. Both builds
   require macOS 15 or later.
2. Open the image, drag **DiffeoForge** to **Applications** and copy the
   **Example** folder to Documents. Eject the image and launch the installed
   application. Current test builds use ad hoc signing and lack Apple
   notarization. If macOS blocks launch, confirm the build with your provider
   or IT team. Leave system security protections enabled.
3. The app includes a CPU-only Intel runtime with its own Python. On Apple
   silicon, the interface runs natively and computation requires Rosetta 2.
   Confirm Rosetta is available for your macOS version. If prompted, install
   it before computing.
4. KeOps needs Apple's Command Line Tools. If compiler setup fails, run
   `xcode-select --install` in Terminal and reopen the app when installation
   finishes. Building the first CPU kernels can take several minutes.

## Check the installation

Use the [synthetic example](../examples/synthetic/README.md) before opening
research data. In **Data & engine**, select the `synthetic/meshes` folder,
enter `subject-*.vtk` and select `template.vtk` separately. Choose a new,
writable project folder outside the app and the example. **Run deep mesh
validation** should find five subjects and one template. Follow the
[walkthrough](PUBLIC_REFERENCE_WALKTHROUGH.md) to check a fit.

Before upgrading, close the app after all jobs have stopped and back up the
whole project. Keep the original runtime available for existing checkpoints.
When reporting a problem, include the app version, operating system, processor,
failed step and exact error. Remove private names and paths from shared logs.
