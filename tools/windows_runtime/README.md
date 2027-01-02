# Internal Windows setup r6

Use [Desktop installation](../../docs/DESKTOP_INSTALLATION.md) for the laptop
test. These steps build its single installer. The desktop freeze and the
per-user WSL 2 image have separate identities. The image is assembled from
locked public packages. Never use an export of a working user's distribution.

## Build the runtime

Use an isolated Linux amd64 builder with Python 3.11 or newer, GNU tar,
gzip, util-linux and permission to create private mount, PID and network
namespaces. Use a checkout with LF line endings and private, trusted work
directories on a Linux filesystem. Fetch as a regular user. Assembly needs
root for the isolated package installation and file ownership.

```sh
python3 tools/windows_runtime/fetch_locked.py /work/cache
sudo bash tools/windows_runtime/assemble.sh /work/cache /work/build
```

The build directory must be new. The fetcher checks the Python 3.8.20
image index, the amd64 manifest and layer digests, the 33 distinct files
from the two container locks and the Deformetrica license. The 28 Bookworm
package pins in `debian.json` come from the signed Debian amd64 package
index (Packages.xz SHA-256
`9e0b5aabb2465b3d2e7a7fe27f9913846277833f7a2826e7767acccff5b588c5`).
Revalidate sources and compatibility before updating pins. Provisioning
runs offline. The script checks the unprivileged runtime and creates
`reference.tar.gz` and `reference.tar.gz.sha256`. Preserve the digest
independently when transferring the archive to the Windows builder.

## Package the verified desktop

Use Python 3.11 or newer on Windows x64, the verified Inno Setup 7 compiler
and a trusted, previously validated desktop plan with its original freeze,
evidence and license paths. Supply their previously recorded SHA-256 values.
Use the Deformetrica license from the fetch cache. Set `$cudaLicense` to
the unmodified LICENSE from the pinned CUDA 12.0.1 nvcc redistribution.
The compiler helper checks its SHA-256 and includes the terms in the
agreement shown before setup begins. Select a fresh output directory.

```powershell
python tools/windows_runtime/compile_setup.py --plan $plan --plan-sha256 $planHash --compiler $iscc --compiler-sha256 $compilerHash --archive $archive --runtime-sha256 $runtimeHash --license $license --cuda-license $cudaLicense --output $output
```

Keep `build.json` with the internal build records. The EXE contains the
runtime archive, PowerShell helper and license. Setup checks the archive
again at import and verifies Deformetrica and CPU computation.

Setup checks available storage for the desktop, temporary archive and
unpacked runtime on their respective drives. The compiler helper sets
`SetupRevision` and calculates `DesktopPayloadBytes` from the verified
bundle, evidence, runtime helper and licences. Recalculate the archive
and Linux image sizes in `RequiredBytes` and its test fixture before
changing those payloads. Allow extra space for the Linux filesystem,
caches and any Windows components.

The r6 installer retains the r4 GPU package identity and installation
path. It tests a matching existing environment before reuse. A change
to the installer revision alone must preserve the engine paths saved
in existing projects.

The optional GPU helper checks device 0 through the CUDA driver in WSL
(compute capabilities 6.0 to 9.0). It downloads six size- and SHA-256-pinned
archives from NVIDIA and PyPI. The separate per-user environment keeps
the CPU Python installation intact. Only the GPU compiler subprocess
clears the project PYTHONPATH to keep solver hooks out of CMake. Two
Deformetrica reductions (float32 and float64) must pass in staging and
at the final path before writing the receipt. Keep the package identity in
`reference_runtime.py` synchronized with the pin set. Existing projects
keep their engine even when installed hardware changes.

After those checks, the automatic installer runs `warm-kernels.py` in the
managed WSL account. It selects the final GPU environment on GPU success
and the CPU environment otherwise. It exercises three-dimensional Float64
deformations, gradients and both surface attachments. The CUDA path uses
the production fused Current and Varifold formulas. The CPU path requests
the native Varifold derivatives. Each check compares synthetic values and,
where applicable, derivatives with direct CPU expressions. Do not copy
compiled libraries across machines or package a user cache.

The helper allows 20 minutes for compilation. Timeout or failure leaves
the verified engine available and reports incomplete preparation. Require
both the success marker and a zero exit status. Test with empty managed
caches and repeat with the same account. Check the first Current and
Varifold pilot and joint atlas logs for unexpected `Compiling libKeOps`
lines and confirm the worker reported the intended device.

Before public distribution, verify installation on clean Windows including WSL
activation, restart and retry, a pilot, an atlas and reopening its QC. Test
repair, upgrade and removal with an existing user distribution. The runtime
survives desktop removal. Complete third-party license, dependency, signing
and release review separately. This path produces an unsigned test
installer. Verify each supported GPU family on its target hardware.
