# Install DiffeoForge Desktop

These instructions cover the desktop test packages. The public 1.0.0
installers have yet to be qualified. Check the version and system requirements
that came with your package. If a trusted provider supplies a SHA-256 checksum,
compare it with the download before opening it.

You can inspect meshes and check alignment with the desktop alone. **Pilot fits
and atlas computation require Deformetrica 4.3.0.** The way you get this
runtime depends on the package.

## Windows

**Use the file ending in `Windows-x64-Auto-with-Deformetrica-Setup-r7.exe`.**
It includes the desktop, Deformetrica 4.3.0, Python and the CPU libraries.
Use an Intel or AMD x64 PC running Windows 11 or Windows 10 build 19041 or newer.

Save the installer in your local Downloads folder and double-click it
from the Windows account you will use for DiffeoForge. Read the licences.
Choose **Agree and install** to use the standard settings. **Options**
lets you change the folder and shortcuts. Setup may ask you to review a
previous installation folder. The test installer is unsigned. If your
organisation blocks it, consult IT and leave Windows protections enabled.

If you already use r3 through r6, let active jobs finish, close DiffeoForge and
run the new setup from the same account. Keep the existing engines and
projects. Setup r7 verifies and reuses a compatible GPU environment from r4 through r6.
The app version remains 1.0.0rc1. The installer window and Windows Installed
apps show the setup revision.

Setup verifies the CPU engine first. If WSL 2 exposes a supported NVIDIA
GPU, Setup can download about 985 MB from NVIDIA and PyPI. Allow 7 GiB of
free space for this step. You can skip the download through **Options**.
Setup checks the packages and tests two calculations on the GPU. The final
screen reports whether acceleration is ready. If the download or GPU test
fails, the CPU engine remains usable. Run Setup again to retry.

**Preparing the first fit** can take several minutes. Setup compiles small
calculation routines (kernels) for Current and Varifold on this PC. It uses
the verified NVIDIA engine when available and the CPU engine otherwise.
The four progress steps use synthetic data. You can leave Setup running.
It reuses kernels already available on this PC. At the end, Setup reports
whether preparation finished. If preparation was incomplete, the first fit
may take longer while the engine builds missing kernels.

Open DiffeoForge and leave **Automatic** selected for a **new project**.
The app tests the GPU before choosing an engine. If that check fails, it
chooses the CPU and explains why. **Require NVIDIA GPU kernels** stops
project creation if the check fails. **CPU only** skips GPU probing.
Existing projects keep their recorded engine. A running fit never switches
devices automatically. Switching engines, clearing the cache or using
different calculations can require additional compilation. Removing the
desktop leaves the engines in place.

### Check which device is running

The project summary shows the saved choice. During each pilot fit and
atlas run, the line by the progress bar changes from checking the device
to **GPU verified** or **CPU verified** when the backend starts. A first
objective measurement confirms that fitting has begun. **GPU kernels**
shows the NVIDIA model used for the KeOps calculations. Model tensors
remain on the CPU. **CPU only** means the fit uses the CPU. This line
reports the mode for the current fit, not system-wide utilization.

If Automatic chose the CPU, the desktop remembers the reason locally for
the unchanged project. Older projects may have no recorded reason. If
the worker cannot confirm the device, the line says **Compute device
unconfirmed**. Inspect the run details before drawing timing conclusions.

### If Windows needs attention

- **Windows asks for approval.** The CPU engine uses Windows Subsystem
  for Linux 2 (WSL 2). Setup can offer to enable WSL or Virtual Machine
  Platform, or to update WSL. These steps can require administrator
  approval and internet access to Microsoft. You can decline.
- **A restart is needed.** Save your work. Choose **Restart now** and
  **Finish** to let Setup reopen after you sign back in to the same
  account. The default is **I will restart later**. If you choose that
  option or Windows blocks automatic reopening, restart Windows and
  open the same EXE yourself. Leave the file in place under its original
  name. Setup can restore your choices once within three days.
- **A Windows service is missing.** Choose **Open Windows Update** to
  check for pending updates. If the problem persists, use **Copy details
  for IT** and give the text to your support team. This button sends
  nothing. Error 1060 means that Windows could not find a required
  service. After the repair choose **Try again** or reopen the installer.
- **A previous installation needs attention.** Keep the existing files
  and share the diagnostic details with support. Removing an existing
  Linux distribution deletes its contents.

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
4. KeOps needs Apple's Command Line Tools. From the r7 test package,
   opening the installed app in Finder offers **Open Installer** if the
   tools are missing. Complete Apple's installation before computing.
   If your Mac is managed, ask IT to provide the tools. Building the
   first CPU kernels can take several minutes.

The r7 test images identify the application as 1.0.0rc1. The Finder
version is 1.0.0 with build 1.0.0fc1. The disk image name includes both
the candidate label and r7. Use a fresh project for a Mac tutorial run.
Mac verification includes a two-iteration Float64 RK2 CPU atlas with
KeOps on public synthetic meshes as well as the historical example.
This short run checks execution and checkpoint creation. It cannot
establish morphospace stability or biological equivalence.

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
