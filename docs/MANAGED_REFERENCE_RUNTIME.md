# Managed Deformetrica reference runtime

**Internal Windows CPU package.** The [build procedure](../tools/windows_runtime/README.md)
combines an existing desktop freeze with a separate, hash-checked WSL 2 archive.
The [installation guide](DESKTOP_INSTALLATION.md) distinguishes the two installers.
Clean-machine qualification and public redistribution remain open.

## End-user contract

The bundled package requires no separate Docker, Python, Conda or Deformetrica
installation. Setup installs the engine for the current Windows user. It retains
the distribution on uninstall and preserves conflicting or incomplete installations.
The intended user states are

- **Ready** — the exact Deformetrica 4.3.0 runtime is verified;
- **Repair required** — the managed runtime or WSL prerequisite is missing or
  differs; or
- **Restart required** — Windows must complete activation of WSL or Virtual
  Machine Platform. The bundled installer asks before changing either.

The r3 installer presents both licence texts on the first screen. A new
standard installation requires one explicit agreement. The installer uses a
PowerShell helper internally. Users need no terminal or separate packages.
Setup can offer an update for a missing WSL kernel, then verify the engine
again. The [WSL status check](https://github.com/microsoft/WSL/blob/3.0.5/src/windows/common/WslClient.cpp#L1119-L1125)
can report a virtualization problem when Windows cannot query the compute
service. Setup distinguishes a missing service from restricted access.
Opening Windows Update and copying diagnostic text are separate user
actions. The installer leaves operating system repairs to the owner or IT.

Setup offers **Restart now** after a successful Windows prerequisite step.
It defaults to a manual restart. The automatic path registers one launch
in the current user's RunOnce key for a local installer under their profile.
Both paths use the same one-use record of the interactive choices. Setup
checks the original EXE path, digest, restart and three-day expiry. The
record does not authorize another elevation. If activation still fails,
check the reported Windows error and involve IT before retrying.
Existing distributions and incomplete import folders are preserved.

The stable managed launcher is:

```yaml
launcher:
  type: wsl
  distribution: DiffeoForge-Reference-4.3
  executable: /opt/diffeoforge/reference/bin/deformetrica
```

The desktop binds that complete launcher mapping to the reviewed configuration
hash and re-verifies its version in the execution worker immediately before
preparation. Docker configurations remain valid for developers and CI, but the
desktop no longer generates them for ordinary Windows projects.

## Same-owner alpha migration

Before a managed payload is installed, the private alpha may discover an
executable at `/home/<user>/deformetrica/bin/deformetrica` in an existing WSL
distribution. It accepts that launcher only after `--help` identifies exact
version 4.3.0. Discovery performs no writes and never changes the distribution.
New public installations must use the separately named managed distribution.

## Runtime payload release gates

A publishable payload needs all of the following:

1. a minimal WSL2 root filesystem built from pinned upstream artifacts;
2. a locked CPU dependency environment and reproducible build recipe;
3. an internal manifest binding every artifact and SHA-256;
4. exact Deformetrica 4.3.0 invocation and synthetic-atlas validation;
5. complete source, binary, and third-party license notices;
6. explicit presentation of the INRIA Non-Commercial License during install;
7. install, repair, upgrade, restart, and uninstall tests on clean Windows
   machines; and
8. an independent legal/license review before public redistribution.

The installed Deformetrica license permits only educational, research, or
evaluation use and requires redistribution under the same terms. DiffeoForge's
open-source license applies only to DiffeoForge code and does not broaden the
reference engine's permissions.

