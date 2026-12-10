# Architecture

Status: **draft**

## Layered design

```text
GUI and CLI
    |
Application service (validate, prepare, execute, run, recover, resume, status, report)
    |
Versioned configuration and run-manifest contracts
    |
Backend interface
    +-- Deformetrica reference backend
```

The GUI must not implement separate scientific behavior. It edits the same
configuration schema and calls the same application service as the CLI.

## Configuration as a public contract

The user-facing YAML is validated against a versioned JSON Schema. This allows
the CLI, GUI, documentation, and future workflow integrations to share field
names, types, allowed values, and descriptions.

The YAML is not passed directly to a numerical engine. A backend adapter
translates the validated configuration into engine-specific input and records
the fully effective configuration in the run directory.

## Prepared-run boundary

Preparation is atomic: files are first assembled in a temporary directory and
renamed to the final run ID only after geometry inspection, input copying, XML
generation, hashing, and manifest-schema validation all succeed. Preparation
never overwrites an existing run ID.

`manifest.json` and its SHA-256 sidecar describe all evidence known before
execution. Staged input, source/effective configuration, and generated XML are
protected by hashes. `events.jsonl` records the append-only lifecycle.
Execution verifies this evidence and requires an empty output directory before
starting the backend exactly once. `result.json`, `logs/convergence.csv`, and
`output-inventory.json` record the terminal outcome without rewriting the
prepared manifest.

`result-report.html` is a derived, regenerable view of those evidence files.
It is not a substitute for them and is not included in the numerical output
inventory. Report generation revalidates the prepared-manifest digest and
checks consistency among the terminal event, result, convergence-row count,
and output inventory. The report is self-contained and performs no network
requests.

## Interruption and successor boundary

A clean keyboard interrupt is finalized as a terminal `interrupted` state with
partial logs, convergence history, output inventory, and checkpoint evidence. An
unclean `started` state can be finalized only by an explicit recovery operation
after the caller confirms that the numerical process has stopped.

Resume does not reopen the source run. It atomically prepares an immutable
successor containing a versioned `resume/resume.json` provenance record and a
protected copy of the source checkpoint. The execution copy is placed under the
new run's `output/` only after protected-artifact and environment verification.
The adapter treats the checkpoint as opaque bytes; only the pinned backend may
deserialize it.

## Backend boundary

The backend contract is defined by operations comparable to:

```text
capabilities()
validate(config, dataset)
prepare(config, dataset, run_directory)
execute(run_directory, progress_callback)
resume(run_directory, progress_callback)
collect(run_directory)
```

The interface is deliberately defined by observable behavior and artifacts,
not by Deformetrica's XML structure. The current reference adapter generates
three XML files and invokes an externally supplied Deformetrica 4.3.0
executable. DiffeoForge retains a read-only compatibility boundary for
[supported archived results](USER_GUIDE.md#existing-results).

Desktop intake separates source geometry, display geometry, and computation
geometry. Exact asynchronous preflight records full source evidence with compact
topology bookkeeping and observable per-mesh progress. Numerical GPA reuses that
metadata, while the interactive review retains bounded deterministic face subsets.
After approval, project preparation streams the cohort mesh-by-mesh through the
full-resolution similarity transform and canonical writer. Display proxies never
cross the engine boundary; no analysis mesh is silently decimated. The client still
needs memory for its largest individual parsed mesh. See
[high-resolution inputs](HIGH_RESOLUTION_INPUTS.md).

The external reference path has a separate observational readiness seam in
desktop step 2. It parses the exact bytes captured by the completed review,
extracts the configured container engine and image, and runs the existing
read-only doctor service outside the GUI thread. A second hash check discards
the report if the configuration changes during observation. Passing this check
does not itself prepare or launch Deformetrica; it unlocks a separately reviewed
and independently revalidated execution action. See
[the desktop reference-readiness contract](REFERENCE_DESKTOP_READINESS.md).

A separate Qt-independent reference prelaunch seam now binds that matching
review/readiness pair to a versioned request containing the exact config hash,
container engine/image, normalized run ID, and resolved absolute destination.
The request is round-trip schema validated and repeatably rechecks bytes,
launcher settings, output resolution, and destination nonexistence. It performs
no preparation or execution itself and is the immutable input contract for the
contained execution supervisor. See
[the desktop reference-prelaunch contract](REFERENCE_PRELAUNCH.md).

Reference worker transport uses a versioned event vocabulary and a parent-side
ledger. It distinguishes no destination, an immutable prepared destination and
a terminal interrupted run. It rejects sequence, phase, terminal and evidence
contradictions. Deformetrica iteration observations must increase strictly and
can appear only during execution. See
[the reference worker protocol](REFERENCE_WORKER_PROTOCOL.md).

A deliberately nonnumerical reference worker harness now exercises that request
and event vocabulary over a real child-process stdio boundary. It revalidates
the exact request in the child and terminates with `stopped_before_prepare`;
tests prove the project tree remains byte-identical. It is not the production
worker and creates no descendant process, run directory, or engine artifact.

A dedicated historical Qt-independent parent controller launches only that harness. It
assigns the child to a Windows kill-on-close Job before sending the request,
enforces a finite timeout and bounded stdout/stderr, requires the exact
three-event harness lifecycle and matching exit code, and repeats the complete
request/destination verification after child success. This closes the
nonnumerical supervision seam and remains separate from engine execution. See
[the reference harness controller](REFERENCE_HARNESS_CONTROLLER.md).

A separate production source worker now uses the same strict request and event
vocabulary to run the complete shared preflight, immutable preparation,
Deformetrica adapter, finalization, and result-verification sequence. Raw engine
stdout is redirected to the durable run log and worker stderr so protocol stdout
contains JSON events only. Parsed objective rows add observed iteration,
objective components, elapsed time, and a rolling-median ETA explicitly bounded
to the configured iteration cap rather than convergence.

Its parent controller assigns the execution worker to a Windows kill-on-close
Job before request delivery, bounds protocol lines and diagnostics, validates
the reviewed maximum iteration against every progress event, reconciles terminal
outcome with process exit, and independently verifies the resulting filesystem
and `result.json` hash. Desktop step 3 exposes this controller through a Qt task,
supports phase-dependent cancellation, and defers window close until the outcome
is reconciled. A completed reference run then enters a separately verified,
source-bound momenta-PCA bundle and the shared Results & PCA view. Terminal
interrupted/failed reference runs can be discovered read-only from the desktop;
the complete source evidence is reverified before the GUI binds a new immutable
checkpoint successor. The v0.4
freeze contract adds a dedicated execution sibling with nonmutating queued-cancel
and hard-parent-death gates; fresh clean-runner evidence remains pending. The
path does not yet recover an abandoned nonterminal run. Reference PC
deformation endpoints use a separate hash-bound Deformetrica Shooting design
and supervised CLI result; verified default-location results are exposed in the
shared native mesh viewer, while a dedicated desktop launch action remains open. See
[supervised desktop Deformetrica execution](DESKTOP_REFERENCE_EXECUTION.md).

The Windows one-directory build freezes that same harness as a third sibling
entry point. Freeze-evidence schema v0.2 required the GUI, Modern worker, and
reference harness in the exact inventory, and the build exercises the frozen
harness through its controller before evidence is written. Verification retains
version-dispatched v0.1 and v0.2 compatibility without granting either legacy
artifact a newer evidence claim.

The clean Windows build additionally audits hard parent death at this exact
frozen boundary. It creates the reference worker suspended, lets the real
controller complete Job assignment, then terminates that controller without
cleanup and requires the worker PID to stop. Suspension prevents normal harness
exit or pipe EOF from masquerading as Job-driven containment. This is termination
evidence only, not crash recovery or reference execution; see
[the frozen reference parent-death evidence](FROZEN_REFERENCE_PARENT_DEATH.md).

Before any preparation mutation, a separate shared-core service can now derive a
strict v0.1 reference preparation plan for an explicit run ID. It inventories
and rechecks all input bytes, resolves the absent destination, renders the exact
effective YAML and three Deformetrica XML payloads in memory, and exposes every
future protected path/hash plus the command preview. The real atomic prepare path
uses the same byte renderer, and parity tests require its protected artifacts to
match the plan exactly. This is read-only transparency, not a prepared run or a
desktop execution permission; see
[the reference preparation plan](REFERENCE_PREPARATION_PLAN.md).

An optional deterministic HTML view is derived directly from that same validated
plan object. It owns no backend or preparation behavior, has no active content or
network dependency, and is published only to an explicitly selected absent path.
The unchanged JSON stdout remains the machine-readable contract.

A separate read-only verifier parses a saved plan under strict JSON rules,
revalidates its versioned schema, computes the canonical content fingerprint,
optionally binds an externally recorded fingerprint, and requires any supplied
HTML to equal deterministic regeneration byte-for-byte. Its own v0.1 evidence
schema reports saved-artifact consistency only; it deliberately does not reread
current mesh sources or reinterpret an old absent-destination observation as
current state. See
[saved reference preparation verification](REFERENCE_PREPARATION_VERIFICATION.md).

A separate deterministic v0.1 approval request binds explicit
preparation-only intent to one complete embedded plan and its reviewed canonical
fingerprint. Request creation freshly replans and fails on any mismatch; strict
verification can additionally replan against a current config and require the
destination to remain absent. The record fixes engine authorization to false,
has no identity/signature claim, and is not consumed by the existing prepare
path. A future atomic consumer must fresh-replan again immediately before
staging and must stop before execution. See
[reference preparation-only approval](REFERENCE_PREPARATION_APPROVAL.md).

The approval-aware preparation service adds the first intentionally mutating
consumer without weakening the execution boundary. It requires an external hash
of the complete request, freshly exact-matches the embedded plan, stages under a
private temporary directory, compares all plan-bound manifest and protected-byte
fields, and rereads the request immediately before publication. Windows uses a
non-replacing rename and Linux uses `renameat2(RENAME_NOREPLACE)` so a destination
appearing during staging is preserved. Only after schema-valid evidence exists
is the directory published; the service then invokes the full prepared-run
verifier and returns status `prepared_approved_reference_run_not_executed`. It
does not call the engine or alter the frozen worker harness. See
[approved reference preparation](REFERENCE_APPROVED_PREPARATION.md).

A distinct preparation worker now carries that exact authorization
across a real child-process pipe. Its immutable request binds the complete
approval hash, current config hash, approved plan fingerprint, run ID, and
destination while fixing engine authorization to false. Its separate event
ledger requires all three preparation phases in order and accepts
`prepared_not_executed` only when the nested preparation evidence, manifest,
destination, approval hash, and plan fingerprint agree. The worker performs no
engine launch. It intentionally leaves the frozen nonmutating worker untouched.
The evidence-only Windows build now adds it as a fourth sibling and v0.3 exact
inventory entry; an externally created, independently hash-bound approval must
complete the real frozen controller smoke before evidence is written. Before
that mutating smoke, the builder now hard-exits the real controller after Job
assignment and proves the suspended frozen preparation sibling terminates with
zero request delivery or filesystem mutation. Cancel semantics and GUI
enablement remain open. See
[the frozen preparation parent-death evidence](FROZEN_REFERENCE_PREPARATION_PARENT_DEATH.md).
See [the approval-bound preparation worker](REFERENCE_PREPARATION_WORKER.md).

Its distinct Qt-independent parent controller now prevalidates the request,
assigns the source or dedicated frozen child to a Windows kill-on-close Job before sending an
ASCII-safe request line, and bounds time, event count, line size, and stderr. It
accepts only the exact five-event lifecycle with exit code 0, then independently
verifies the prepared run and binds the observed manifest, run ID, copied config
hash, and backend to the request. Failure preserves any published destination
or private crash stage. The controller is not GUI-wired and performs no
deletion, reconciliation, cancellation, or execution. See
[the preparation parent controller](REFERENCE_PREPARATION_CONTROLLER.md).

The controller's Windows hard-parent-death seam now has a deterministic
source-worker audit. It creates the real preparation worker suspended, performs
the real kill-on-close Job assignment, durably records the PID, and hard-exits
the controller before request delivery. An independent process requires bounded
worker termination plus absent destination/private stage and schema-valid v0.1
evidence. This proves Job-driven termination at that exact pre-request boundary,
not frozen-bundle containment or crash recovery after staging begins. See
[the preparation parent-death evidence](REFERENCE_PREPARATION_PARENT_DEATH.md).

One approval-bound read-only reconciliation service now covers the state after
an uncertain preparation outcome. It external-hash-binds the complete approval,
freshly exact-matches the current plan even when the approved destination
exists, and twice observes only that destination plus exact private-stage
names. Real directories must have the exact approved surface and pass manifest,
protected-byte, prepared-lifecycle, and pristine-output verification; links are
never followed. The versioned report can identify a verified complete but
unpublished private stage, but it never deletes, publishes, resumes, repairs,
or executes one. See
[approval-bound preparation status](REFERENCE_PREPARATION_RECONCILIATION.md).

A separate saved-report verifier strict-loads one reconciliation artifact,
requires an external complete-file SHA-256, validates its schema and exact
deterministic serialization, and rereads it before returning versioned
verification evidence. It deliberately reads no current config, meshes,
approval, run path, process, container, or engine state. See
[saved status verification](REFERENCE_PREPARATION_RECONCILIATION_VERIFICATION.md).

The older saved-plan and saved-approval verifiers expose the same exact-output
discipline at the CLI boundary. Their shared serializers schema-revalidate and
produce deterministic ASCII bytes for either binary stdout or an explicitly
selected new evidence file. Exclusive creation requires an existing real
parent, refuses existing paths and links, rereads exact bytes, and reports a
complete-file SHA-256. This changes no plan, approval, preparation, or engine
semantics; it only removes shell text encoding from evidence archival. See
[saved plan verification](REFERENCE_PREPARATION_VERIFICATION.md) and
[preparation-only approval](REFERENCE_PREPARATION_APPROVAL.md).

The first desktop screen maps that same verifier into a Qt-independent bounded
view model and runs it on the shared background-operation gate. It requires no
active project or review. Path/hash edits invalidate prior evidence, and the
GUI discards any result that is no longer bound to the exact worker inputs.
Validated evidence is retained as deterministic immutable ASCII bytes with its
own hash and can be written only through a user-selected exclusive-create path;
the CLI exposes the same serializer and writer through `--output`.
See [desktop saved-status verification](DESKTOP_SAVED_REFERENCE_PREPARATION_STATUS_VERIFICATION.md).

Desktop step 2 consumes that report through a separate Qt-independent bounded
view model. It first binds the current config bytes to the completed desktop
review, delegates all reconciliation semantics to the shared core, and checks
the review binding again before returning. The background Qt task discards a
result if the approval path/hash or reviewed config binding changed while it
ran. The view exposes raw status/reason/hash evidence and never turns a clear
destination or verified private stage into preparation or publication
authority. A user may export the exact immutable, schema-valid report bytes to
one explicitly selected new JSON file; exclusive creation prevents overwrite,
and the GUI discloses the byte count, SHA-256, and private-path surface. See
[desktop reference preparation status](DESKTOP_REFERENCE_PREPARATION_STATUS.md).

Desktop setup passes the selected template path to a
Qt-independent immutable preview model. The model reuses the strict VTK parser,
binds the source SHA-256 before and after loading, freezes vertices, triangles,
bounds, and sorted unique edges, and computes deterministic aspect-preserving
XY/XZ/YZ projections without rereading the file. A QPainter widget receives
only this model and draws at most the disclosed display-edge budget. This is a
native inspection seam, not a second QC service. See
[the template-preview contract](TEMPLATE_PREVIEW.md). A separate native Qt
landmark canvas consumes the same immutable geometry, applies interactive 3D
camera transforms, and resolves a click against the frontmost full-resolution
triangle by barycentric interpolation. The editor stores only surface
coordinates and hash-bound resumable draft state; project setup remains the
sole boundary that applies those coordinates as Procrustes preprocessing.

For supported archived Modern workflows, the result reviewer verifies the
outer and nested manifests before reading the listed optimizer, PCA,
deformation and mesh-quality evidence. The Qt task exposes
bounded display values and the scientific boundaries recorded by those
manifests. Before a selected VTK, CSV, JSON, or SVG is handed to the operating
system, a second read-only task rechecks both manifest hashes and that artifact's
path containment, regular-file status, byte size, and SHA-256. This is an
auditable file handoff, not native rendering or biological interpretation.

The [historical architecture](https://github.com/heinjenny95/DiffeoForge/blob/cb1b9689340d5396d02ad695973049428b9ba1ff/docs/ARCHITECTURE.md#backend-boundary)
records the retired Modern optimizer, benchmarks and server protocol.

## Security and privacy boundary

Preparation and execution keep meshes, metadata, logs and telemetry local.
Review file paths and specimen identifiers before sharing diagnostic bundles.

## Open questions

- exact mesh library for robust VTK/PLY/STL/OBJ inspection;
- container strategy for Windows, Linux, and HPC;
- validation of checkpoint compatibility beyond the identical frozen backend;
- portable path representation and privacy-preserving diagnostic exports;
- quantitative comparison formats and tolerance governance.
