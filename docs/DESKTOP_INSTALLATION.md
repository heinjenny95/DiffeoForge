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
`Windows-x64-CPU-with-Deformetrica-Setup.exe`.** It contains the desktop,
Deformetrica 4.3.0, Python and their CPU dependencies. Use an Intel or AMD
x64 PC running Windows 11 or Windows 10 build 19041 or newer. The older
`Windows-CPU-x86_64-Setup.exe` contains the desktop only.

1. Open the bundled installer normally from your Windows account. Read both
   licences. The test installer is unsigned. If your organisation blocks it,
   consult IT and leave Windows protections enabled.
2. The engine runs in Windows Subsystem for Linux 2 (WSL 2). If Setup offers
   to enable WSL, Windows may need administrator approval and an internet
   connection to Microsoft. Save your work, restart Windows if requested
   and reopen the same EXE. The installer will never restart the PC itself.
   See [Microsoft's WSL requirements](https://learn.microsoft.com/windows/wsl/install).
3. Keep Setup open while it imports and verifies the engine. A matching
   installation can be reused. Open **DiffeoForge** from Start and select
   CPU. The first pilot can spend several minutes compiling numerical
   kernels. Your existing GPU runtime is separate from this CPU package.
4. Check runtime readiness in the application before starting a fit. If
   verification fails, run `wsl --list --verbose` in PowerShell. A managed
   installation should list `DiffeoForge-Reference-4.3` with version `2`.
   An older private setup may detect a different distribution. Keep the
   diagnostic message and ask the provider for help before changing it.
   Removing the desktop leaves the runtime in place. Unregistering a
   distribution deletes its contents.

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
