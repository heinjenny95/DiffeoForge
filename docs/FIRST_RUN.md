# First-run workflow

Status: **pre-alpha usability workflow; not validated for scientific production**

**Trying the desktop?** Follow the [seven-step example with five synthetic
subjects](PUBLIC_REFERENCE_WALKTHROUGH.md). It includes a landmark file and
the exact file pattern. To bring your own data, start below and use the
[desktop guide](USER_GUIDE.md) for pilot decisions, atlas review and export.

**Using the command line?** The [diagnostics and setup commands](#1-diagnose-the-computer)
below assume the `diffeoforge` command is installed in your environment.
Desktop users can skip those commands.

### Try the CLI with the public example

Copy the `examples/synthetic` folder from the source archive into an empty
working directory and name the copy `example`. From the working directory,
run the following commands. The five subjects are synthetic and unitless.

```powershell
diffeoforge doctor --json
diffeoforge init example/meshes --units unitless --subject-pattern "subject-*.vtk" --threads 1 --device cpu --random-seed 20260715
diffeoforge validate atlas.yaml --report reports/input-review.html
diffeoforge reference-plan atlas.yaml --run-id pilot-001
diffeoforge prepare atlas.yaml --run-id pilot-001
diffeoforge status runs/pilot-001
```

Inspect the HTML report and the planned paths before preparing the run.
Preparation does not start the optimizer. If `doctor` reports a Docker
failure, check which launcher you intend to use. The example can still be
prepared locally. Execution requires a working [reference backend](REFERENCE_BACKEND.md).

For a separate CPU trial with a configured WSL backend, copy `atlas.yaml`
to `cpu.yaml`. Set `runtime.launcher` to your WSL launcher, with its own
`distribution` and absolute Linux `executable` path. Set `runtime.kernel_backend`
to `torch`, `optimization.max_iterations` to `100` and
`optimization.convergence_tolerance` to `0.0001`. Leave the original run intact.

```powershell
diffeoforge validate cpu.yaml
diffeoforge reference-plan cpu.yaml --run-id cpu-001
diffeoforge prepare cpu.yaml --run-id cpu-001
diffeoforge execute runs/cpu-001
diffeoforge status runs/cpu-001
diffeoforge report runs/cpu-001
```

These settings exercise the workflow on a small example. Choose a new run
ID for another attempt. Use the same ID in the plan, preparation and paths.

## Desktop intake before landmarks exist

1. Preserve the received archive and extracted originals. If repairs are
   required, use separate documented working copies, record their hashes and
   operations, and rerun the structural gates. Do not silently simplify,
   smooth, rescale, mirror, or remove anatomical components.
2. Confirm the coordinate unit with the data provider. On **Data & engine**,
   set the working mesh folder, file pattern, template, empty project folder
   and unit. Choose **Run deep mesh validation** and check the subject count.
   Resolve any blockers before proceeding.
3. Choose at least three corresponding points that do not lie on one line.
   Set **Planned landmarks** and open **Place landmarks**. Click the points
   in the same order on every surface. Clicks snap to the original surface.
   The editor exports `landmarks.csv` in the selected project folder. A separate
   template copy is another annotation entry, not another independent specimen;
   its source specimen may remain in the target cohort.
4. Keep anatomical outliers and component advisories visible for user review.
   Passing structural gates does not establish anatomical completeness or
   justify excluding a specimen. Do not assert existing GPA alignment merely
   because the surfaces look similarly oriented.
5. After annotation, choose the [size treatment](USER_GUIDE.md#prepare-and-align)
   and select **Preview alignment**. Use **Open visual GPA review** to check
   the overlay and individual surfaces. Complete the review, approve the
   alignment if suitable and select **Continue to parameter setting**.

Keep unpublished meshes, specimen identifiers, landmarks, and private intake
reports out of public repository updates.

## Preparing a clean input folder for a fresh start

When the cohort changes, consolidate the documented current membership into a
new input folder and keep the received originals and earlier projects intact.
Use the recorded inclusion/exclusion decisions and source metadata, rather than
collecting every historical STL or inferring specimen identity from filenames.

Reuse already prepared working copies when their source hashes and transformations
still match. A filename containing `right` may describe the original side even
after a recorded reflection; do not reflect it again based on its name. For an
STL reflection, verify transformed coordinates, reversed facet winding and
transformed stored normals. Retain previously authorized component repairs as
documented copies, without silently introducing new repairs or scale changes.

Verify the copied mesh inventory, byte sizes and SHA-256 values, and rerun the
applicable structural gates. Keep a private manifest connecting each specimen
to its source, preparation, side metadata and output hash. These checks do not
replace anatomical review or establish physical units.

Use an empty project folder for a requested restart from zero. Do not carry old
landmark drafts, GPA approvals, pilot selections or atlas/PCA results into the
new project. A separate template alias must remain distinct from the target
specimen inventory; keep it outside the subject folder or explicitly exclude it
from the file pattern. Preparing this folder does not start a computation.

## 1. Diagnose the computer

From the intended project directory, run:

```powershell
diffeoforge doctor
```

`doctor` is read-only. It checks the host Python version, operating system,
logical CPU count, physical memory, workspace access, free disk space, Docker
command, Docker service, and pinned reference-image availability. Each check is
reported as `PASS`, `WARN`, `FAIL`, or `SKIP`.

A warning does not block the command. A failed check produces overall status
`blocked` and exit code 1. Machine-readable output is available with:

```powershell
diffeoforge doctor --json
```

The command does not install software, start Docker, download an image, or run
Deformetrica. This keeps diagnosis separate from state-changing setup.

## 2. Initialize a mesh directory

The shortest non-interactive command is:

```powershell
diffeoforge init "C:\path\to\meshes" --units millimeter
```

When `--units` is omitted in an interactive terminal, DiffeoForge asks for it.
Units are never silently inferred from coordinates. The template is
auto-detected only when exactly one file is literally named `template.vtk`
(case-insensitive). Otherwise pass it explicitly:

```powershell
diffeoforge init "C:\path\to\meshes" `
  --template "initial-template.vtk" `
  --units millimeter `
  --config "atlas.yaml"
```

The command validates every selected mesh before writing anything. On success
it creates:

- `atlas.yaml`: the complete, schema-valid configuration;
- `atlas.preflight.html`: a self-contained input and parameter report.

Existing files are never replaced unless `--force` is explicitly supplied,
and even then only files carrying the DiffeoForge generator marker qualify.
Unrelated YAML or HTML files are protected from replacement.
The default subject pattern is `*.vtk`; the resolved template is excluded from
the subject list. Use `--subject-pattern` when a directory contains unrelated
VTK files.

## Command-line exploratory fallback values

Four model parameters cannot be inferred scientifically from file validity.
When they are not supplied to the command-line `init` command, it creates
clearly labelled compatibility values from the template bounding-box diagonal:

| Parameter | Exploratory ratio |
| --- | ---: |
| attachment kernel width | 0.10 |
| deformation kernel width | 0.15 |
| initial control-point spacing | 0.15 |
| noise standard deviation | 0.025 |

These ratios are reproducible initialization rules, not validated defaults.
The generated YAML header identifies every derived parameter, its exact value,
and its ratio. Override any or all of them explicitly:

```powershell
diffeoforge init "C:\path\to\meshes" `
  --units millimeter `
  --attachment-kernel-width 0.45 `
  --deformation-kernel-width 0.60 `
  --control-point-spacing 0.60 `
  --noise-std 0.10
```

The desktop Deformetrica workflow no longer presents these ratios as
“recommended.” It first requires either a user declaration that the selected
coordinates are already GPA aligned or an exact approved DiffeoForge
landmark-GPA preview. It then analyzes the aligned coordinates and combines:

- measured cohort and template scale;
- centroid and bounding-box size dispersion;
- deterministic sampled triangle-edge resolution;
- the researcher-selected surface-detail scale;
- the researcher-selected local, balanced, or global deformation scale.

The resulting configuration uses the `data_assisted` provenance profile and
stores the recommendation fingerprint, measurements, user decisions, warnings,
and parameters that still require pilot validation. Noise standard deviation
and optimization behavior are not claimed to be inferable from geometry.
See [Data-assisted Deformetrica parameter guidance](DATA_ASSISTED_PARAMETERS.md).

## 3. Regenerate or relocate the report

Run validation on its own or save a separate report at a new path.

```powershell
diffeoforge validate atlas.yaml
diffeoforge validate atlas.yaml --report reports/input-review.html
```

Without a path, `--report` targets `atlas.preflight.html`, which
`init` normally creates. Choose a new name to preserve that file.
Use `--force-report` only to replace a recognized DiffeoForge report
deliberately. The report covers the following items.

- resolved input and template paths;
- subject count, total input size, units, and geometry ranges;
- parameter-to-template-size ratios;
- review notices for unitless coordinates, heterogeneous resolution or scale,
  and cohorts larger than 250 subjects;
- one row per mesh with points, triangles, encoding, scale, bytes, and SHA-256;
- the exact effective YAML configuration;
- an explicit scientific boundary statement.

The HTML contains no JavaScript, network calls, or external assets. Passing it
means the declared files and supported geometry are internally readable. It
does not validate biological interpretation, registration, parameter choice,
or equivalence between numerical engines.

## 4. Review before computation

After reviewing `atlas.yaml` and the report, preview the proposed run.

```powershell
diffeoforge reference-plan atlas.yaml --run-id pilot-001
```

`reference-plan` is a read-only JSON preview. It requires the same explicit run
ID that will later be supplied to `prepare`, inventories every selected mesh,
renders the exact future effective YAML and Deformetrica XML bytes in memory,
and confirms that the destination does not exist. It does not create the output
root or contact the configured launcher. See
[read-only reference preparation plan](REFERENCE_PREPARATION_PLAN.md).

### Standard preparation

If you need to record an approval before creating a run, skip to
[approval-based preparation](#approval-based-preparation). Otherwise, after
checking the planned layout, XML, hashes and command, write the run files.

```powershell
diffeoforge prepare atlas.yaml --run-id pilot-001
```

Once prepared, go to [Start a prepared run](#start-a-prepared-run).

### Approval-based preparation

Use new filenames for both files. Save the JSON as ASCII so that the
verification command can read it across PowerShell versions.

```powershell
diffeoforge reference-plan atlas.yaml --run-id pilot-001 `
  --report pilot-001-preparation.html |
  Out-File -Encoding ascii -NoClobber -FilePath pilot-001-preparation.json
```

The HTML is offline and self-contained, and it refuses to replace any existing
file. It contains full specimen paths and names, so review it before sharing.
Verify a saved pair later with:

```powershell
diffeoforge reference-plan-verify pilot-001-preparation.json `
  --report pilot-001-preparation.html `
  --output pilot-001-plan-verification.json
```

This checks the saved artifacts only; it does not claim the current meshes are
unchanged. An independently recorded `--expect-fingerprint` adds external
tamper binding. See
[saved reference preparation verification](REFERENCE_PREPARATION_VERIFICATION.md).

Optionally record that the exact reviewed plan — and only its immutable staging
step — was approved:

```powershell
diffeoforge reference-plan-approve atlas.yaml --run-id pilot-001 `
  --approve-fingerprint REVIEWED_SHA256 `
  --output pilot-001-approval.json

diffeoforge reference-plan-approval-verify pilot-001-approval.json `
  --current-config atlas.yaml `
  --output pilot-001-approval-verification.json
```

This request embeds the full plan, fresh-matches it to the copied fingerprint,
and permanently fixes engine authorization to false. It is not an identity or
signature record. Both verifier outputs are deterministic, exclusive-create
evidence files; hash each complete evidence file independently before
archiving it. See
[reference preparation-only approval](REFERENCE_PREPARATION_APPROVAL.md).

Before preparation, after a successful stopped-before-execution preparation,
or after an uncertain crash, classify only the exact approved paths without
changing them:

```powershell
diffeoforge reference-preparation-status pilot-001-approval.json `
  --current-config atlas.yaml `
  --expect-request-sha256 REVIEWED_REQUEST_SHA256 `
  --output pilot-001-preparation-status.json
```

The command can identify a verified published prepared run or a complete but
still unpublished private stage. It never publishes, deletes, resumes, or
repairs anything. See
[approval-bound reference preparation status](REFERENCE_PREPARATION_RECONCILIATION.md).

Independently hash and later verify the exact saved report without consulting
the current project or run:

```powershell
$statusHash = (Get-FileHash pilot-001-preparation-status.json -Algorithm SHA256).Hash
diffeoforge reference-preparation-status-verify `
  pilot-001-preparation-status.json `
  --expect-report-sha256 $statusHash `
  --output pilot-001-preparation-status-verification.json
```

Hash the complete verification-evidence file independently before archiving or
sharing it. Neither evidence creation nor verification reopens current project
or run state.

See [saved status verification](REFERENCE_PREPARATION_RECONCILIATION_VERIFICATION.md).

For the strict approval-aware mutation, independently record the complete
request SHA-256 printed by the verifier, then run:

```powershell
diffeoforge reference-prepare-approved pilot-001-approval.json `
  --current-config atlas.yaml `
  --expect-request-sha256 REVIEWED_REQUEST_SHA256 |
  Out-File -Encoding ascii pilot-001-preparation-evidence.json
```

This path fresh-replans, exact-matches private staged bytes, atomically publishes
without replacement, verifies the immutable run and empty output, and returns
before any engine execution. The generic `prepare` command does not enforce an
approval. See
[atomically prepare an approved reference plan](REFERENCE_APPROVED_PREPARATION.md).

### Start a prepared run

Only run the following command when ready to start Deformetrica. Use the
actual run folder printed during preparation if it differs from this example.

```powershell
diffeoforge execute runs\pilot-001
```

Once execution ends, generate the report from that same directory.

```powershell
diffeoforge report runs\pilot-001
```

For a cohort of hundreds of specimens, start with a small representative pilot
and inspect the objective curves, lifecycle, evidence checks, and output
inventory before committing the full dataset. The result report deliberately
distinguishes a successful backend exit from demonstrated convergence and from
scientific validity. See [result-report interpretation](RESULT_REPORT.md).
Before starting an atlas, review the [atlas stopping rule](ATLAS_MORPHOSPACE_STOP.md)
and the iteration limit, if applicable. New projects use Deformetrica 4.3.
For long runs, review the checkpoint save interval and the explicit
[interruption and resume workflow](RESUME_AND_RECOVERY.md) before starting.
The desktop shows a broad planning estimate before launch. During a run,
the estimated time to the iteration limit depends on the observed pace.
Convergence may occur earlier or remain unconfirmed at the limit.
