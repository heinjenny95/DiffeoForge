# Internal Windows CPU setup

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
Use the license from the fetch cache. Select a fresh output directory.

```powershell
python tools/windows_runtime/compile_setup.py --plan $plan --plan-sha256 $planHash --compiler $iscc --compiler-sha256 $compilerHash --archive $archive --runtime-sha256 $runtimeHash --license $license --output $output
```

Keep `build.json` with the internal build records. The EXE contains the
runtime archive, PowerShell helper and license. Setup checks the archive
again at import and verifies Deformetrica and CPU computation. The first
pilot can spend several minutes compiling local kernels.

The r3 setup checks available storage against lower bounds for the RC1
desktop files, temporary compressed archive and unpacked runtime on their
respective drives. Recalculate the byte counts in `RequiredBytes` and its
test fixture before changing these payloads. Extra space is needed for
the Linux filesystem, caches and any Windows components.

Before distribution, verify installation on clean Windows including WSL
activation, restart and retry, a pilot, an atlas and reopening its QC. Test
repair, upgrade and removal with an existing user distribution. The runtime
survives desktop removal. Complete third-party license, dependency, signing
and release review separately. This path produces an unsigned CPU test
installer and makes no GPU or public release claim.
