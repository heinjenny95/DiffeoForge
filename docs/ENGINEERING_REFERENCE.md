# DiffeoForge engineering reference

This detailed workflow and implementation catalogue was moved from the repository
homepage to keep the entry point readable. Start with the
[repository homepage](../README.md) and [desktop workflow](USER_GUIDE.md).
Version-specific paragraphs below describe their original engineering milestones;
they do not identify the executable installed on a particular computer.

Deformetrica 4.3 is the only computation backend from v256 onward. For previously
saved Modern results, see [existing results](USER_GUIDE.md#existing-results).

> [!WARNING]
> **Pre-alpha research software.** DiffeoForge is not yet validated for
> scientific production use. Its reference backend can invoke exact
> Deformetrica 4.3.0 CPU runtimes through native, WSL, or developer-container
> launchers and an experimentally verified NVIDIA KeOps-kernel route through
> WSL, but scientific equivalence, public redistribution, and production-scale
> use are not yet validated.

DiffeoForge is the working title for an open-source, reproducible workflow for
diffeomorphic atlas construction from 3D surface meshes. The project aims to
make Deformetrica usable by researchers without requiring Python, notebook,
XML, or CUDA expertise while preserving full access to every scientific
parameter and generated file. Optional homologous landmarks and an explicit
generalized-Procrustes step belong to DiffeoForge's engine-independent
preprocessing, not to one numerical backend.

DiffeoForge code is open source. Deformetrica 4.3.0 is a separately licensed,
non-free reference component restricted to educational, research, and
evaluation use under the INRIA Non-Commercial License; a future bundled
installer must retain that separate license and cannot broaden its terms.

The project is being developed in public from its first engineering decisions.
The name may change before the first release.

The v112 correction verifies desktop preview approvals during completion and
reopening, then returns directly to full atlas setup without starting a run.
See [the handoff correction](V112_PILOT_COMPLETION_HANDOFF.md).

The v111 pilot separates native optimizer convergence, fixed-state integration
checks and anatomical review. Its default final check does not optimize again.
A valid iteration-capped fit can finish only through an explicit, reviewed,
provisional decision; warnings and original qualification receipts are preserved.
Complete search/decision history is exportable. See
[the completion contract and verification scope](V111_PILOT_COMPLETION.md).

## Intended user experience

The eventual application should support both a graphical interface and the
same operations from a command line:

```text
Select mesh directory
  -> validate and inspect meshes
  -> optionally place/import homologous landmarks
  -> review Procrustes alignment and immutable aligned copies
  -> analyze the aligned cohort and state the biological detail/locality of interest
  -> review warnings, parameters, and estimated resource use
  -> run the recommended Deformetrica backend with progress and bounded ETA
  -> inspect atlas convergence, quality, PCA, and shape plots
  -> export a reproducible run bundle
```

The current command-line workflow is:

```bash
diffeoforge validate atlas.yaml
diffeoforge reference-plan atlas.yaml --run-id experiment-001
# Review exact paths, staged inputs, effective YAML, XML bytes/hashes, and command.
# Optionally create an offline browser review while retaining JSON on stdout:
diffeoforge reference-plan atlas.yaml --run-id experiment-001 --report experiment-001-preparation.html > experiment-001-preparation.json
diffeoforge reference-plan-verify experiment-001-preparation.json --report experiment-001-preparation.html --output experiment-001-plan-verification.json
# After human review, record preparation-only approval for that exact fingerprint:
diffeoforge reference-plan-approve atlas.yaml --run-id experiment-001 --approve-fingerprint REVIEWED_SHA256 --output experiment-001-approval.json
diffeoforge reference-plan-approval-verify experiment-001-approval.json --current-config atlas.yaml --output experiment-001-approval-verification.json
diffeoforge reference-preparation-status experiment-001-approval.json --current-config atlas.yaml --expect-request-sha256 REVIEWED_REQUEST_SHA256 --json
diffeoforge reference-prepare-approved experiment-001-approval.json --current-config atlas.yaml --expect-request-sha256 REVIEWED_REQUEST_SHA256
# Inspect manifest.json and engine/*.xml before committing compute time.
diffeoforge execute runs/experiment-001
diffeoforge status runs/experiment-001
diffeoforge report runs/experiment-001
# After the atlas PCA exists, compose the publication-facing evidence report:
diffeoforge scientific-report runs/experiment-001
diffeoforge scientific-report-verify runs/experiment-001-scientific-report
diffeoforge reference-sensitivity-assess runs/validation-study
diffeoforge reference-sensitivity-verify runs/validation-study-sensitivity
diffeoforge reference-template-robustness-init atlas.yaml --output runs/template-robustness
diffeoforge reference-template-robustness-status runs/template-robustness
diffeoforge pca-metadata runs/pca-bundle metadata.csv --output runs/pca-metadata
diffeoforge pca-metadata-verify runs/pca-metadata
diffeoforge atlas-compare runs/first runs/second --output runs/comparison
diffeoforge atlas-compare-verify runs/comparison
diffeoforge publication-export runs/experiment-001
diffeoforge publication-verify runs/experiment-001-publication

# Or prepare and execute a new run in one command:
diffeoforge run atlas.yaml --run-id experiment-002

# If a terminal failed/interrupted run has an inventoried checkpoint:
diffeoforge resume runs/experiment-001 --run-id experiment-001-resume-01

# If a confirmed-stopped crash left the latest lifecycle event at started:
diffeoforge recover runs/experiment-001 --reason "workstation lost power" --confirm-process-stopped
```

If the Python Scripts directory is not available on `PATH`, the packaged
fallback `python -m diffeoforge` invokes this exact same parser and commands;
it is not a separate workflow implementation.

The generic `prepare` command does not consume an approval. The stricter
`reference-prepare-approved` path requires an externally recorded request hash,
exact-matches private staging to the approved plan, publishes atomically, and
stops before execution. Approval never authorizes engine execution.

Prepared run directories are write-once. DiffeoForge refuses to overwrite or
execute one a second time. Resume creates a new immutable successor and preserves
the source run.

## Design principles

- **No hidden defaults:** effective values are written to every run manifest.
- **Engine independence:** workflow logic is separated from numerical engines.
- **Deformetrica execution:** the validated request and the runtime are recorded separately.
- **Fail before compute:** invalid paths, meshes, units, and parameter ranges
  should be detected before an expensive run starts.
- **Immutable runs:** inputs, configuration, software versions, hashes, logs,
  and outputs are stored together and never silently overwritten.
- **Local data:** project preparation and computation keep specimen files local.
- **Scientific validation:** numerical plausibility is not treated as evidence
  of equivalence or correctness.
- **No AI dependency:** AI tools may assist development, but users will never
  need an AI service to run the software.

## Current milestone

This repository currently provides:

- versioned, machine-readable atlas-configuration and run-manifest schemas;
- geometry-aware preflight for classic and VTK 5.1 triangular PolyData;
- deterministic input discovery, staging, SHA-256 inventories, and immutable
  run directories;
- a versioned read-only reference preparation plan with exact future staged
  paths, effective YAML, Deformetrica XML contents/hashes, and command preview;
- a deterministic preparation-only approval request bound to a freshly
  recomputed exact plan, plus strict internal and optional current-state
  verification and exact non-overwriting verification-evidence export without
  preparation or engine authorization;
- an approval-aware atomic reference preparation path that externally binds the
  request bytes, exact-matches private staging, never replaces an appearing
  destination, and verifies pristine `prepared` state without engine launch;
- explicit Deformetrica XML generation and native or Windows-to-WSL launchers;
- automatic or explicit NVIDIA KeOps-kernel acceleration for the WSL
  Deformetrica route, guarded by a real kernel smoke test and process-scoped
  CUDA-compatible host compiler selection;
- exact command, environment, lifecycle, convergence, result, and output
  inventories;
- an engine-independent architecture decision;
- an explicit scientific validation strategy;
- automated linting, tests, and package-build checks;
- a deterministic CC0 synthetic mesh cohort for public integration tests;
- versioned Deformetrica outputs and a tolerance-based reference comparator;
- a read-only environment doctor and transparent mesh-directory initializer;
- an asynchronous read-only desktop input preflight that inventories selected
  surface workload, estimates template-to-all-target attachment work from combined
  face counts instead of treating a fixed per-mesh face count as a defect, reports
  individual density only as context, distinguishes biological size variation from
  unresolved units according to the active GPA scaling policy, compares each mesh
  with its own landmarks when a canonical CSV is present, and blocks only clear
  mesh-to-landmark coordinate-frame incompatibilities before GPA without silently
  rescaling, decimating, or asserting an absolute unit; exact deep inspection emits
  per-mesh progress, its metadata are reused by GPA, visual review retains only bounded
  display proxies, and approved project preparation transforms one full-resolution
  surface at a time instead of retaining the full cohort;
- an optional PySide6 desktop preview for non-overwriting mesh-folder
  validation, Deformetrica project creation, effective-parameter review,
  hash-bound reference-environment and future-prelaunch inspection plus
  approval-bound read-only reference preparation status with an exact,
  non-overwriting JSON provenance export and strict external-hash saved-report
  verification plus exact evidence export in both CLI and the
  project-independent first desktop screen,
  exact non-overwriting CLI evidence exports for saved plan and approval
  verification,
  a manually observed clean-runner Windows freeze workflow that executes the
  complete engineering smoke contract while withholding the unsigned binary
  bundle and publishing only independently inspected exact-inventory evidence,
  plus a hash-bound, explicitly unreviewed installed-distribution metadata and
  license-file inventory and a deterministic CycloneDX 1.7 generator/verifier
  that preserves incomplete-composition and nonapproval boundaries;
- supervised source-level Deformetrica execution followed by strict momenta and
  control-point import, a source-bound deterministic linear-PCA bundle, and the
  shared verified Results & PCA screen;
- interactive native 3D surface-landmark placement with rotation, zoom, pan,
  arbitrary triangle-point interpolation, a researcher-selected landmark count,
  optional automatic next-mesh loading after the final planned point,
  hash-validated resumable drafts, strict reusable landmark CSV output, and
  validated per-mesh tagged-TXT, 3D Slicer FCSV, and Markups JSON (`.mrk.json`)
  folder importers that match
  mesh stems, reject incomplete or mixed-coordinate-system cohorts, and preserve
  coordinate values without implicit RAS/LPS conversion, unit conversion, or sliding,
  configurable landmark-guided alignment, with landmarks restricted
  to homologous orientation and explicit complete-surface shape normalization,
  published PAMS compatibility, size-preserving form analysis, and legacy landmark
  scaling; read-only convergence/residual/scale preview plus preprocessing-only scaling
  sensitivity with exact fingerprint approval, immutable
  content-addressed aligned mesh copies, and hash-verified alignment evidence
  in parameter review;
- reviewed triangular PLY, OBJ, and ASCII/binary STL import for landmarking and
  GPA, with byte-identical original-format copies under `raw/`, one canonical
  aligned VTK cohort under `aligned-vtk/`, and format/conversion provenance;
- GPA-gated, data-assisted Deformetrica parameter guidance that measures cohort
  scale, centroid dispersion, and mesh sampling, combines those observations
  with explicit researcher choices for anatomical detail and deformation
  locality, and records the recommendation fingerprint, automatic inferences,
  user decisions, and pilot-validation requirements in YAML; geometry-derived
  values are explicitly presented only as provisional pilot centers, while
  advanced manual controls remain an explicit calibration opt-out;
- a hash-bound transparent pilot-calibration workflow with direct 3D
  anatomical-feature measurement, deterministic geometry-diverse subject
  selection, sequential attachment/deformation/noise/integration candidates,
  automatic immutable candidate execution, resumable stage orchestration,
  verified geometric-distance/distortion/convergence/runtime evidence,
  mandatory visual review and explicit researcher selection, tamper detection,
  automatic application of the selected read-only final parameters, and
  publication-oriented JSON/HTML/SHA-256 provenance; the graphical workflow
  highlights the next required action and no balanced-score suggestion is
  presented as automatic scientific approval;
- a self-contained HTML input-validation and parameter-scale report;
- a self-contained HTML convergence, lifecycle, and result report;
- an immutable scientific atlas completion report with a claim matrix, ranked
  subject-QC table, source-bound researcher decisions, exact methods draft,
  publication tables/figures, and optional Validation Lab, fixed-template
  holdout, and paired PCA-stability evidence;
- an immutable publication bundle that reverifies the source atlas, creates the
  scientific report, and copies exact SVG figures, open tables, the estimated
  template, and available PCA endpoint meshes with captions and a recursive
  SHA-256 inventory; raster DPI and deformation videos are never guessed from
  endpoint meshes;
- terminal interruption capture, explicit unclean-stop recovery, and
  provenance-bound checkpoint successors;
- contribution and AI-usage policies suitable for public research software;
- read-only verification of supported archived Modern workflows and atlas bundles;
- [structural mesh checks](MESH_QUALITY.md) before preparation and execution;
- a desktop run-management path with completed-run discovery, independently
  verified interrupted-run checkpoints, explicit crash reconciliation,
  immutable resume successors, observed-rate ETA
  bounds, and live reference-backend CPU/RAM process-tree telemetry; optional
  CUDA telemetry is labelled device-wide and never attributed solely to one
  WSL/container run.

<details>
<summary>Historical engineering milestones through v255</summary>

The Modern experiments described here are retired.

- an opt-in fresh-process objective/gradient benchmark with explicit subject
  selection, raw repeats, sampled process RSS, exact provenance, explicit
  standard/recompute blockwise measurement, separately recorded benchmark-only
  effective rectangular tile plans, and no extrapolation to full-cohort runtime;
- an immutable prospective paired-benchmark design that freezes config/input
  hashes, subject-prefix sizes, repeats, and deterministic condition order
  before standard/recompute observations exist;
- explicit non-approximate blockwise Gaussian convolution, x-gradient,
  Current, and Varifold primitives with bounded tile tensors and dense
  forward/autograd parity, plus an explicit opt-in plan through the complete
  objective, optimizer, reconstructions, PCA meshes, and immutable public-run
  provenance; and an explicit direct-engine tile-recompute plan with complete
  objective/optimizer parity and saved-tensor evidence, not yet a public
  workflow setting or peak-RAM claim.

The experimental modern path is a public CLI/application-service workflow and
can now create and review a starter project through the GUI preview, bind the
launch to the reviewed configuration hash, show exact workflow/optimizer
events, request cooperative cancellation, and expose a detailed result view
only after the workflow, nested bundle, inventories, hashes, mesh QC, and SVG
safety checks pass again. It can alternatively submit the same exact reviewed
portable request to an operator-selected private server, persist the reconnect state
without storing the bearer token, and accept the downloaded result only after strict
request-bound verification. Before worker launch, step 4 now shows the exact
destination, existing-result state, and any private candidate status/path/reason;
it checks again immediately before launch and never mutates recovery state.
Each selected result artifact is rechecked by size
and SHA-256 immediately before it is opened by a local application. The
Deformetrica route can run a read-only, configuration-hash-bound diagnostic of
its exact native, WSL, or developer-container launcher from review step 3.
Normal Windows projects prefer the installer-owned WSL identity and the private
alpha can reuse an existing exact Deformetrica 4.3.0 WSL environment read-only.
When the check passes, the source desktop binds one immutable launch request and supervises
preflight, preparation, execution, phase-dependent cancellation, observed
iterations, and an explicitly bounded ETA-to-iteration-cap in a contained child
process. A Qt-independent parent independently reconciles terminal filesystem,
result-report, and hash evidence before the GUI accepts the outcome. This real
execution child now has a dedicated PyInstaller sibling, cancel-before-prepare
smoke, and hard-parent-death gate in the next freeze contract; a fresh clean-runner
v0.4 observation remains a release gate. The desktop can
discover a terminal interrupted/failed reference run, reverify its complete evidence,
and bind an immutable checkpoint successor without changing the source. It can also
discover a nonterminal `started` run after a hard crash, require explicit confirmation
that every writer has stopped, rehash retained evidence, reconcile complete partial
terminal publication, and route a verified checkpoint into the same immutable-successor
workflow. Reference PC deformation rendering remains open. The verified
source-level momenta PCA handoff is connected. The older preparation-only child
remains a separate narrow sibling in the
evidence-only freeze and cannot authorize engine execution. The Modern path now
writes complete-cycle checkpoints and provides a guarded source-level command
that freezes a separate successor from a verified abandoned private run.
Engine 0.9 preserves committed L-BFGS history, relative-objective baselines,
and accepted gradients exactly; it is not automatic or mid-cycle process resume
and is not yet exposed in the GUI. Engine 1.0 adds explicit deterministic
subject batching for memory-bounded large cohorts while preserving the complete
cohort objective and frozen subject order; see
[subject batching](MODERN_SUBJECT_BATCHING.md). Engine 1.1 additionally
makes shared template/control-point step initialization cohort invariant; see
[shared-step scaling](MODERN_SHARED_STEP_SCALING.md). Engine 1.2 adds
separate bounded L-BFGS curvature histories for every configured optimizer
block and checkpoint v0.3 for exact multi-block continuation; real-cohort
evidence on 16 real 5k meshes shows stable, stronger fixed-cycle optimization
but higher wall time. Optimizer benchmark v0.2 now persists and strictly
verifies every per-block objective record so shorter-cycle efficiency can be
tested without hiding the trajectory. Engine 1.3 adds an explicit experimental
`momenta_updates_per_cycle` schedule for allocating more work to subject-local
Momenta between shared template/control updates; see
[multi-rate atlas optimization](MODERN_MULTIRATE_OPTIMIZATION.md). Engine
1.4 adds an opt-in deterministic CPU worker pool across already memory-bounded
subject batches. It preserves the serial batch reduction order and records the
worker count in bundles, benchmarks, and checkpoint bindings; the default stays
at one across machines. A prospective Ryzen 9 7950X gate selected two workers
and then preserved exact result hashes on 236 real 5k meshes while reducing the
two-cycle optimizer time by 21.55%; its increased memory use keeps the result
hardware-specific. See
[parallel subject batching](MODERN_SUBJECT_BATCHING.md). The real source
preparation worker also has suspended-process Windows
hard-parent-death evidence before request delivery. For the Modern compute
worker, Windows parent death terminates the contained worker tree and
command-pipe EOF requests cooperative cancellation on every platform.
Versioned private markers and OS-released
leases now support exact-destination, read-only discovery after hard crashes;
automatic deletion and automatic recovery remain deliberately unavailable.

</details>

DiffeoForge can also load selected meshes outside the GUI thread and render
deterministic native XY/XZ/YZ wireframe projections with an explicit
display-edge budget and exact source hash. The separate guided landmark editor
renders a rotatable native 3D surface and stores a barycentrically interpolated
point on the frontmost triangle under each click. Its autosaved draft is bound
to the exact mesh paths and SHA-256 identities before it can be resumed. The
researcher chooses the planned landmark count before opening the editor. GPA
requires at least three non-collinear points, but DiffeoForge does not impose an
arbitrary ten-landmark study cap. Automatic loading of the next mesh after the
last planned point is a visible, draft-persisted option and can be disabled for
manual navigation. High-face-count rotation may use a bounded transient
triangle preview, but every mouse release schedules a complete opaque surface
repaint before the next landmark is chosen. Neither view is mesh QC or
registration evidence. Before project creation, an optional GPA route requires
explicit approval of a converged numerical preview bound to the exact source
hashes and settings; it is not proof of landmark homology or biological
suitability.
DiffeoForge does **not** yet ship a public redistributable binary. Same-owner
private Windows installers are used for local testing. A clean-commit,
exact-inventory Windows one-directory
[engineering build](WINDOWS_FREEZE_EVIDENCE.md) now exercises the GUI and
separate frozen workers. The exact Inno Setup pipeline has compiled one private,
unsigned engineering setup without executing or distributing it. A separate
ephemeral-runner [installation-evidence workflow](INSTALLER_INSTALLATION_EVIDENCE.md)
has completed its first real install/smoke/uninstall observation; a small
retained-integrity-verifier refinement has also completed re-observation. No
usable-installer or release claim follows from either compilation or lifecycle
evidence.
DiffeoForge still does not provide triangle-triangle self-intersection detection or promise
CPU/GPU equivalence or 300-specimen production performance. See the
[reference backend](REFERENCE_BACKEND.md) for the exact boundaries.
Reference projects at 300 subjects and approximately 10,000 faces now fail closed
unless checkpoints are written at least every five iterations and the output filesystem
has a measured run-plus-resume reserve. See the
[reference production-scale qualification contract](REFERENCE_PRODUCTION_SCALE.md).
The desktop reference diagnostic has its own
[non-mutation contract](REFERENCE_DESKTOP_READINESS.md).
The native projection preview is specified in
[Template projection preview](TEMPLATE_PREVIEW.md).

## First run from a mesh directory

Check the computer, create a transparent starter configuration, and review its
automatically generated HTML preflight report:

```powershell
diffeoforge doctor
diffeoforge init "C:\path\to\meshes" --units millimeter
# Review atlas.yaml and atlas.preflight.html before computation.
diffeoforge run atlas.yaml --run-id pilot-001
diffeoforge report runs/pilot-001
# After a completed Deformetrica atlas, create and independently recheck PCA:
diffeoforge reference-pca runs/pilot-001
diffeoforge reference-pca-verify `
  runs/pilot-001/analysis/reference-result-analysis-v0.3 --source-run runs/pilot-001
```

`init` never guesses coordinate units or silently overwrites files. A file
named `template.vtk` can be detected automatically; otherwise pass
`--template`. Model parameters that were not explicitly supplied are labelled
as exploratory, geometry-scaled starting values in both the YAML and report.
See the [first-run workflow](FIRST_RUN.md) for every check, parameter rule,
override, and scientific boundary.

Deformetrica preflight checks mesh structure before
expensive execution: duplicate faces, isolated vertices, non-manifold edges,
inconsistent face orientation, and zero-area faces block the run. Open surfaces
and disconnected components are reported for explicit study-level review rather
than silently repaired. The exact limitations are documented in
[Mesh quality](MESH_QUALITY.md).

The [v255 command examples](https://github.com/heinjenny95/DiffeoForge/blob/cb1b9689340d5396d02ad695973049428b9ba1ff/docs/ENGINEERING_REFERENCE.md#first-run-from-a-mesh-directory)
record the retired experimental workflow for reproducibility.

## Developer quick start

DiffeoForge currently requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev,desktop,sbom-builder]"

diffeoforge validate examples/minimal-atlas.yaml
diffeoforge prepare examples/minimal-atlas.yaml --run-id synthetic-smoke
# After executing a compatible reference run:
diffeoforge compare-reference examples/runs/synthetic-smoke reference/synthetic-v1
pytest
ruff check .
```

The bundled example uses one template and five deterministic synthetic meshes.
It exercises geometry preflight and immutable run preparation without private
research data. Reference execution currently requires a compatible verified
Deformetrica runtime. The public Windows installer target will import its own
offline, hash-verified WSL runtime; Docker remains a developer and CI option
below.

For developer/CI validation of an isolated, hash-locked Deformetrica 4.3.0 CPU
environment, build the reference container and use the container example:

```bash
docker build --platform linux/amd64 -f container/Dockerfile \
  -t diffeoforge-deformetrica:4.3.0-cpu .
diffeoforge run examples/minimal-atlas-container.yaml --run-id container-smoke
diffeoforge compare-reference \
  examples/runs/container-smoke reference/synthetic-v1
```

See the [container reference documentation](CONTAINER_REFERENCE.md) for
the frozen dependency boundary, first-run compilation cost, security limits,
and workflow for another mesh directory.

## Documentation

- [Desktop user guide](USER_GUIDE.md)
- [Project specification](PROJECT_SPECIFICATION.md)
- [Architecture](ARCHITECTURE.md)
- [High-resolution mesh intake](HIGH_RESOLUTION_INPUTS.md)
- [Deformetrica reference backend](REFERENCE_BACKEND.md)
- [Managed Windows reference runtime](MANAGED_REFERENCE_RUNTIME.md)
- [Deterministic mesh-quality evidence](MESH_QUALITY.md)
- [Landmark-based Procrustes alignment](PROCRUSTES_ALIGNMENT.md)
- [MARGO human mandible dataset intake](MARGO_DATASET_INTAKE.md)
- [Data-assisted Deformetrica parameter guidance](DATA_ASSISTED_PARAMETERS.md)
- [Transparent Deformetrica parameter calibration](PARAMETER_CALIBRATION.md)
- [Post-pilot DiffeoForge Validation Lab](VALIDATION_LAB.md)
- [Automatic neighboring-parameter sensitivity](AUTOMATIC_SENSITIVITY_ASSESSMENT.md)
- [Multi-start template robustness](TEMPLATE_ROBUSTNESS_STUDY.md)
- [Post-PCA subject metadata](PCA_METADATA.md)
- [Quantitative atlas comparison](ATLAS_COMPARISON.md)
- [Scientific atlas completion report](SCIENTIFIC_ATLAS_REPORT.md)
- [PCA of atlas-derived subject features](ATLAS_PCA.md)
- [Verified PCA of Deformetrica momenta](REFERENCE_PCA.md)
- [Desktop executable and installer architecture](DESKTOP_DISTRIBUTION.md)
- [Reproducible Windows installer build contract](WINDOWS_INSTALLER_CONTRACT.md)
- [Inno Setup toolchain authenticity evidence](INNO_TOOLCHAIN_EVIDENCE.md)
- [Inno Setup ISSigTool signature evidence](INNO_SIGNATURE_EVIDENCE.md)
- [Portable Inno toolchain and compiler-probe evidence](INNO_PORTABLE_TOOLCHAIN_EVIDENCE.md)
- [Engineering-only Windows installer build evidence](INSTALLER_BUILD_EVIDENCE.md)
- [Isolated Windows installer installation evidence](INSTALLER_INSTALLATION_EVIDENCE.md)
- [Same-owner local Windows private-alpha handoff](PRIVATE_ALPHA_HANDOFF.md)
- [Windows one-directory freeze evidence](WINDOWS_FREEZE_EVIDENCE.md)
- [Frozen dependency metadata evidence](DESKTOP_DEPENDENCY_METADATA_EVIDENCE.md)
- [Deterministic Windows CycloneDX 1.7 SBOM](DESKTOP_SBOM.md)
- [ADR 0005: deterministic CycloneDX 1.7 post-build SBOM](decisions/0005-cyclonedx-post-build-sbom.md)
- [Desktop project-setup preview](DESKTOP_PREVIEW.md)
- [Desktop reference prelaunch contract](REFERENCE_PRELAUNCH.md)
- [Read-only reference preparation plan](REFERENCE_PREPARATION_PLAN.md)
- [Saved reference preparation verification](REFERENCE_PREPARATION_VERIFICATION.md)
- [Reference preparation-only approval](REFERENCE_PREPARATION_APPROVAL.md)
- [Atomically prepare an approved reference plan](REFERENCE_APPROVED_PREPARATION.md)
- [Approval-bound read-only reference preparation status](REFERENCE_PREPARATION_RECONCILIATION.md)
- [Saved reference preparation status verification](REFERENCE_PREPARATION_RECONCILIATION_VERIFICATION.md)
- [Desktop saved reference status verification](DESKTOP_SAVED_REFERENCE_PREPARATION_STATUS_VERIFICATION.md)
- [Desktop reference preparation status](DESKTOP_REFERENCE_PREPARATION_STATUS.md)
- [Approval-bound reference preparation worker](REFERENCE_PREPARATION_WORKER.md)
- [Frozen approval-bound reference preparation worker](FROZEN_REFERENCE_PREPARATION_WORKER.md)
- [Approval-bound reference preparation parent controller](REFERENCE_PREPARATION_CONTROLLER.md)
- [Source preparation-worker parent-death evidence](REFERENCE_PREPARATION_PARENT_DEATH.md)
- [Frozen preparation-worker parent-death evidence](FROZEN_REFERENCE_PREPARATION_PARENT_DEATH.md)
- [Versioned reference worker lifecycle protocol](REFERENCE_WORKER_PROTOCOL.md)
- [Supervised desktop Deformetrica execution](DESKTOP_REFERENCE_EXECUTION.md)
- [Nonnumerical reference worker pipe harness](REFERENCE_WORKER_HARNESS.md)
- [Nonnumerical reference harness controller](REFERENCE_HARNESS_CONTROLLER.md)
- [Frozen reference-worker parent-death evidence](FROZEN_REFERENCE_PARENT_DEATH.md)
- [Open synthetic validation dataset](SYNTHETIC_DATASET.md)
- [Surface input formats for landmark preprocessing](SURFACE_INPUT_FORMATS.md)
- [Synthetic numerical reference](../reference/synthetic-v1/README.md)
- [Frozen Deformetrica CPU container](CONTAINER_REFERENCE.md)
- [First-run workflow](FIRST_RUN.md)
- [Result-report interpretation](RESULT_REPORT.md)
- [Checkpoint, interruption, and resume](RESUME_AND_RECOVERY.md)
- [Release checklist](RELEASE_CHECKLIST.md)
- [Validation strategy](VALIDATION_STRATEGY.md)
- [Roadmap](../ROADMAP.md)
- [Contributing](../CONTRIBUTING.md)
- [AI usage](../AI_USAGE.md)

### Historical engine work

These records describe retired experiments. For supported archived files, see
[existing results](USER_GUIDE.md#existing-results).

- [Portable Modern atlas execution on a server](REMOTE_ATLAS_EXECUTION.md)
- [Modern-engine feasibility baseline](MODERN_ENGINE_FEASIBILITY.md)
- [Experimental momenta-only optimizer](MOMENTA_OPTIMIZER.md)
- [Experimental full atlas optimizer](FULL_ATLAS_OPTIMIZER.md)
- [Immutable modern atlas result bundle](MODERN_ATLAS_BUNDLE.md)
- [Experimental modern mesh-folder workflow](MODERN_WORKFLOW.md)
- [Verified Modern optimizer continuation](MODERN_CONTINUATION.md)
- [Modern complete-cycle checkpoints](MODERN_CHECKPOINTS.md)
- [Guarded Modern checkpoint recovery](MODERN_CHECKPOINT_RECOVERY.md)
- [Exact complete-cycle optimizer continuation](MODERN_STATEFUL_RESUME.md)
- [Modern configured-engine workload planning](MODERN_WORKLOAD.md)
- [Versioned modern progress events](MODERN_PROGRESS.md)
- [Modern objective/gradient benchmark protocol](MODERN_BENCHMARK.md)
- [Modern multi-cycle optimizer benchmark](MODERN_OPTIMIZER_BENCHMARK.md)
- [Single-block optimizer boundary reuse](SINGLE_BLOCK_BOUNDARY_REUSE.md)
- [Symmetric blockwise Current and Varifold self terms](SYMMETRIC_CURRENT_TILES.md)
- [RK2 first-stage reuse](RK2_STAGE_REUSE.md)
- [Recompute query-tile checkpoint grouping](RECOMPUTE_QUERY_GROUPS.md)
- [Prospective optimizer scaling design](MODERN_OPTIMIZER_BENCHMARK_DESIGN.md)
- [Centered Gaussian matrix evaluation](CENTERED_GAUSSIAN_MATRIX.md)
- [Fused recomputed Current tiles](FUSED_RECOMPUTED_CURRENT_TILES.md)
- [Modern optimizer convergence evidence](MODERN_OPTIMIZER_CONVERGENCE.md)
- [Experimental Modern L-BFGS direction](MODERN_LBFGS.md)
- [Experimental multi-rate atlas optimization](MODERN_MULTIRATE_OPTIMIZATION.md)
- [Experimental Strong-Wolfe line search](MODERN_STRONG_WOLFE.md)
- [Modern relative-objective stopping semantics](MODERN_OBJECTIVE_STOPPING.md)
- [Bounded-memory blockwise Gaussian primitives](BLOCKWISE_GAUSSIAN.md)
- [Modern paired PCA stability evidence](MODERN_PCA_STABILITY.md)
- [Versioned desktop worker protocol](DESKTOP_WORKER.md)

## Data policy

Do not commit unpublished specimen meshes, sensitive metadata, manuscript
results, generated atlas outputs, or credentials. Test data must be synthetic,
public domain, or accompanied by a license that permits redistribution.

## License

DiffeoForge is released under the [MIT License](../LICENSE). Third-party engines,
datasets, and dependencies retain their own licenses and must be documented
before redistribution.
