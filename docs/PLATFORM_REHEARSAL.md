# Desktop release rehearsal

Record each candidate by Git commit, package filename, byte count and SHA-256.
Use the same packaged bytes throughout the rehearsal. Use disposable profiles
and only the public synthetic example. Keep the project outside the installation
and store the evidence separately.

## Local checks

Run these checks with the development dependencies installed.

```sh
python -m pytest -q tests/test_macos_packaging.py tests/test_mesh_filter_evidence.py tests/test_installer_installation_evidence.py tests/test_windows_installer_contract.py tests/test_reference_runtime_installer_contract.py tests/test_desktop_installer_plan.py tests/test_installer_build_evidence.py
```

The PowerShell guard test requires `pwsh`. It evaluates only the profile
and command checks against temporary files. The Mac tests use simulated image
bytes and controller responses. Run the three Mac qualification scripts with
assertions enabled. Optimized Python skips checks so the scripts reject it.

## Candidate checks on fresh hosts

| Target | Required observation | Evidence to retain |
| --- | --- | --- |
| Windows x64 | Use the existing disposable runner workflow. The Start Menu group and per-user registration must be absent before Setup. Verify the shortcut, display name, version and exact uninstaller. Check the installed desktop and mesh worker. Uninstall and verify that the project sentinel is unchanged. | Installer and lifecycle observations, setup and uninstall logs, before and after hashes |
| Intel Mac | Verify the Intel image in a separate clean job on the target OS. Run the copy extracted from the downloaded image using a fresh home. Verify the application inventory and signature before and after the probes. | Build verification, independent verification, logs and image hash |
| Apple silicon Mac | Repeat with the Apple silicon image. Record the availability of Rosetta for the x86-64 reference runtime. Distinguish the host application from the runtime in support claims. | Separate observations for each OS and host architecture |

Use the existing [packaging workflow](../.github/workflows/windows-freeze-evidence.yml).
The Windows observer is restricted to ephemeral runners. A successful fresh
install provides no evidence about upgrades. A Mac image digest proves a match
to the supplied record. Check the record against the trusted build job and
assess signing and notarization separately.

## Manual pass for each advertised configuration

1. Record OS version, architecture, candidate identity and prerequisites.
   Launch as a standard user and record any prompts or access failures.
2. With the network disconnected after prerequisite setup, open the public
   example under a path containing a space and an umlaut. Check input validation,
   save, close and reopen. Record unavailable backend messages separately from
   successful computation.
3. Exercise Automatic and Interactive on separate synthetic project copies.
   Record cancellation and recovery, export locations and the files that open.
   Keep an inventory of relative paths, sizes and hashes after closing.
4. On a separate disposable machine for each supported upgrade path, open a
   copy created with the prior version. Keep an untouched baseline. Verify the
   existing project, results and settings after the upgrade, and record any
   migration. Test uninstall independently with the project closed and compare
   the complete project inventory before relaunching.
5. Record the tester, date, exact action, expected and actual outcome, evidence
   location and any issue. Mark missing observations as untested. Repeat the
   affected checks after replacing a package.

These observations address packaging and usability. Scientific acceptance,
redistribution clearance and publication remain separate decisions.
