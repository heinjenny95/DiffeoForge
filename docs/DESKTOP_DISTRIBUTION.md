# Desktop executable and installer architecture

The desktop application supports Deformetrica execution and review. Build
evidence, distribution approval and scientific validation are separate gates.

Tracked by [engineering issue #22](https://github.com/heinjenny95/DiffeoForge/issues/22)
and [ADR 0003](decisions/0003-windows-desktop-distribution.md). The
machine-readable boundary is
`distribution/desktop-contract-v0.1.json`.

## User-facing target

The Windows x86-64 desktop package targets use without a pre-existing
Python installation.

1. install DiffeoForge from a verified package;
2. select a mesh/project directory;
3. optionally import and review homologous landmarks and aligned mesh copies;
4. review preflight, parameters, resource estimate and Deformetrica runtime;
5. start/cancel/resume compute in a worker process;
6. inspect the atlas, convergence evidence, PCA tables/plots, and provenance;
7. export a reproduction bundle that does not contain unpublished data unless
   the user explicitly includes them.

PySide6 is the current GUI direction because it is the official Qt for Python
binding and supports Windows, Linux, and macOS. The first source-only GUI slice
is available through the optional `desktop` dependency and is documented in
[Desktop project-setup preview](DESKTOP_PREVIEW.md). The base CLI installs
without PySide6 or PyMeshLab. The preliminary PySide6 licensing boundary is
documented, but exact-module licensing, notices, corresponding-source and
relinking obligations still block redistribution of a frozen binary. Qt's
official documentation lists both PyInstaller and the Nuitka-based
`pyside6-deploy`; the first packaging spike will compare their frozen artifacts
before locking exact tool versions.

## Process and backend boundary

The GUI can call fast validation and reporting functions in process.
A supervised worker handles Deformetrica execution. The reviewed request,
phase transitions and terminal evidence are checked outside the Qt event
loop. See the [reference worker protocol](REFERENCE_WORKER_PROTOCOL.md).

The [Windows freeze](WINDOWS_FREEZE_EVIDENCE.md) separates the windowed
application from mesh filtering, the protocol harness, preparation and
execution. It records the exact file inventory against a clean source commit.
The build also produces [dependency metadata](DESKTOP_DEPENDENCY_METADATA_EVIDENCE.md)
and a [CycloneDX SBOM](DESKTOP_SBOM.md). License review and release approval
remain separate.

### Mesh worker checks

The desktop extra and the Windows and macOS builders pin PyMeshLab to
`2025.7.post1`. Run `python -m diffeoforge.mesh_filter_probe` after installing
the desktop wheel. It measures two distances twice, checks both a closed
octahedron and intersecting triangles, then simplifies the octahedron.
Each operation runs in a separate child process. The ordinary CLI can start
without the native mesh package.

The frozen app and its qualification cache use the same executable beside
the running program. On Windows this is `DiffeoForgeWorker.exe`. Both Mac
architectures use `Contents/MacOS/DiffeoForgeWorker`. The mesh worker keeps
the wheel's Qt 5 libraries separate from the desktop's Qt 6 runtime. macOS
preserves the wheel's relative library paths and signs the private frameworks.
See the [component notice](../distribution/third-party/PyMeshLab-NOTICE.txt).

Before reserving adaptive effort or launching a pilot fit that needs those
filters, the runner verifies their operation. A successful check is reusable
for up to five minutes in that process while the worker digest, package version
and plugin file stamps match. Missing or broken filters leave the attempt
unstarted. Repair the desktop installation and retry the saved study.

Windows build and installation checks and both Mac package checks run
`--mesh-filter-probe` on the packaged worker. The fresh report must match
the expected geometry, platform architecture, package version and worker
digest. A checkout test cannot certify a native app on a different platform.

The reviewed template can now be displayed without adding a visualization
runtime: an immutable Qt-independent model supplies bounded XY/XZ/YZ wireframe
projections to QtGui's QPainter. Large meshes use a deterministic, explicitly
reported display-edge budget. The widget never edits or decimates the source
mesh. A separate QtGui canvas now provides interactive 3D surface-landmark
placement from that immutable geometry without adding a visualization runtime;
the orthographic inspection widget remains independently bounded and read-only.

For interrupted runs and recovery of an abandoned execution, see
[resume and recovery](RESUME_AND_RECOVERY.md).

Deformetrica 4.3 remains an external reference backend. Its Python 3.8 stack is
not copied into the desktop executable. Desktop step 2 can now bind the exact
reviewed container engine/image to the existing read-only `doctor` checks and
show their raw status, summary, and guidance outside the GUI thread. It neither
installs nor starts that environment. A passing check unlocks a separately
tested source execution supervisor.

The read-only prelaunch layer can now serialize the exact reviewed hash,
container settings, normalized run ID, and resolved destination through a
versioned JSON Schema. It rechecks those inputs without creating the destination
or starting a process. The current source supervisor consumes and reverifies
this request inside its contained child before any preparation mutation.

The reference route also has a separate schema-valid worker event vocabulary
and parent-side lifecycle ledger. It explicitly
distinguishes stopping before preparation, retaining an immutable prepared run,
and interrupting active execution with a terminal result hash.

A dedicated source execution child now consumes that request, rechecks preflight,
prepares immutably, starts the existing external adapter, reports phases and
parsed optimizer observations, and verifies terminal evidence. Its independent
parent controller provides Windows Job containment, strict protocol/exit
reconciliation, iteration-cap binding, and a second result verification. The Qt
bridge exposes phase-dependent cancellation and labels its rolling observed-rate
estimate as ETA to the configured iteration cap, not convergence. The prospective
v0.4 freeze now gives this worker its own sibling executable, queued-cancel smoke,
and hard-parent-death audit. Fresh clean-runner evidence and a rebuilt installer
remain pending; recovery/resume and reference PC deformation rendering remain
open in the installed preview. Source builds can freeze and execute exact
Deformetrica Shooting PC endpoints from a dedicated nonblocking result-screen
action and display the verified default-location result; the installer has not
yet been rebuilt with that path. Source-level
shared PCA import is connected. See
[supervised desktop Deformetrica execution](DESKTOP_REFERENCE_EXECUTION.md).

A source-level nonnumerical harness consumes it over real stdin/stdout, rechecks
the prelaunch request in the child process, and guarantees a terminal stop
before preparation. A Qt-independent parent controller now attaches that child
to the Windows kill-on-close Job, bounds output, enforces a timeout, reconciles
the exact harness lifecycle, and independently reverifies the request. The
evidence build now freezes this harness as the sibling
`DiffeoForgeReferenceWorker.exe` and makes its exact three-event
`stopped_before_prepare` smoke mandatory before bundle evidence can be
written. A second mandatory audit starts that frozen worker suspended, assigns
it through the real controller to the Windows kill-on-close Job, hard-exits the
controller, and verifies bounded worker termination. No run is prepared by this
historical harness; it is not the source execution worker.

A separate child can consume an independently hash-bound
preparation-only approval and atomically publish a verified immutable run with
terminal outcome `prepared_not_executed`. It has its own narrow request/event
schemas and does not alter the frozen nonnumerical worker. The evidence build
now freezes it as `DiffeoForgeReferencePreparationWorker.exe` and requires a
real five-event controller smoke using an externally created, independently
hash-bound approval before v0.3 evidence can be written. It is not exposed by
the GUI; that remains a separate product and safety gate.

The child has a Qt-independent parent controller that performs that
Job assignment before request delivery, bounds transport and runtime, and
independently verifies the published prepared run. A source parent resolves the
Python module; a frozen parent resolves only the dedicated sibling beside its
own executable. Source and frozen siblings now each have a dedicated
suspended-worker hard-parent-death
audit at the real Job-assignment boundary. These pre-request gates do not prove
recovery or containment after preparation begins; installer integration and
GUI enablement remain open. See
[frozen preparation-worker parent-death evidence](FROZEN_REFERENCE_PREPARATION_PARENT_DEATH.md).

## Bundle and installer decisions

The first evidence build now uses pinned PyInstaller 6.21.0 in one-directory
mode, not a single-file executable. PyInstaller documents that one-file applications
extract bundled content into a temporary directory at launch. A large,
long-running scientific application containing Qt and PyTorch benefits from an
inspectable installed directory, no repeated temporary extraction, simpler DLL
inventory, and clearer antivirus/signing diagnostics.

Inno Setup is the selected Windows installer wrapper. The first exact design is
fixed by
[ADR 0006](decisions/0006-reproducible-windows-installer-contract.md) and the
[reproducible installer build contract](WINDOWS_INSTALLER_CONTRACT.md). It pins
the immutable official Inno Setup 7.0.2 x64 asset and its independent
attestation, SHA-256, and Authenticode checks. The toolchain can compile scripts
noninteractively, install per-user or administratively, create signed
installers/uninstallers, log setup, support extended-length and Unicode paths,
and perform silent installs for clean-VM CI. The future installer contains the
already frozen one-directory application; it does not resolve Python packages
on the user's computer. The exact offline `.iss` script and a hash-bound,
non-overwriting build-plan generator are implemented. The generator verifies
the full bundle and exact six-file downloaded evidence, then records an
explicit non-shell compiler argument vector with execution disabled. No Inno
Setup tool is downloaded or executed, and no installer executable is created
or distributed merely because this planning slice exists.
The separate
[toolchain-authenticity evidence workflow](INNO_TOOLCHAIN_EVIDENCE.md) now
checks the exact release attestation and Windows Authenticode publisher for a
pre-downloaded asset, records the verifier and raw observations, and still
leaves both downloaded-asset and compiler execution unauthorized.

Record Qt and the desktop dependencies in a reviewed release lock and SBOM.
Deformetrica keeps its pinned PyTorch runtime separate from the GUI. The
installer design now pins Inno Setup 7.0.2, but that tool pin does not approve
the bundled runtime for redistribution. No unpinned `latest` downloads may
occur during a release build.
The first SBOM design is now fixed by
[ADR 0005](decisions/0005-cyclonedx-post-build-sbom.md) as deterministic
CycloneDX 1.7 JSON generated only from externally hash-bound freeze and
dependency evidence. The machine contract is
`distribution/windows/sbom-contract-v0.1.json`. The implemented generator
requires exact external hashes for both source-evidence documents, refuses
overwrite and output inside the bundle, and reconstructs the mapping during
verification. This does not satisfy license or redistribution review.

Primary packaging references:

- [PyInstaller usage and one-directory/one-file modes](https://pyinstaller.org/en/stable/usage.html)
- [PyInstaller spec files and one-file extraction](https://pyinstaller.org/en/stable/spec-files.html)
- [Qt for Python deployment options](https://doc.qt.io/qtforpython-6/deployment/index.html)
- [Qt for Python `pyside6-deploy`](https://doc.qt.io/qtforpython-6/deployment/deployment-pyside6-deploy.html)
- [Inno Setup capabilities](https://jrsoftware.org/isinfo.php)
- [Inno Setup command-line compiler](https://jrsoftware.org/ishelp/topic_compilercmdline.htm)

## Files and privacy

Installed application files and user projects never share a directory. Meshes,
landmarks, runs, and results stay under a user-selected project root. Per-user
application settings contain preferences only. Uninstall preserves project
data. The default application performs no telemetry, update check, model
download, or mesh upload; any future network feature requires a separate
consent and threat-model decision.

## Installer release gates

Before an installer may be called usable, CI and a named human reviewer must
demonstrate on a clean Windows VM with no Python/developer tools:

- offline install, launch, `doctor`, public CC0 smoke, exit, and uninstall;
- current-user and administrator installation behavior;
- spaces, long paths, and non-ASCII project/specimen names;
- Authenticode signature, SHA-256 checksums, SBOM, and license inventory;
- Windows Defender scan and DLL inventory;
- interruption/crash recovery without a surviving worker or mutable partial
  result presented as complete (Windows parent-death termination evidence now
  covers the frozen Deformetrica worker boundaries;
  power-loss and abandoned-state reconciliation remain open);
- installer/uninstaller logs and preservation of user projects;
- no network requests by default;
- CPU numerical validation on the exact bundled artifact.

GPU, Linux, macOS, and HPC distributions receive separate gates. A developer
machine smoke test is not clean-machine evidence.
