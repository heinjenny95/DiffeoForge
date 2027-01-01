# DiffeoForge Validation Lab

The Validation Lab is the post-pilot evidence layer for Deformetrica parameter
selection. It does not claim that one parameter set is universally best. Its
strongest automatic conclusion is deliberately narrower:

> The same finalist was preferred robustly within a frozen, neighboring
> parameter search space when the training-cohort composition changed.

## Why this is separate from pilot calibration

Pilot calibration explores attachment width, deformation width/control-point
spacing, noise, and integration accuracy. Reusing the same pilot runs as final
validation would reward the parameters on the data that selected them. The
Validation Lab therefore:

1. requires a completed pilot-calibrated configuration;
2. freezes the pilot-selected values and their nearest tested more-local and
   smoother neighbors;
3. reserves a deterministic, geometry-diverse holdout before execution;
4. compares every finalist on the same non-heldout training cohort;
5. repeats the comparison on predeclared deterministic training resamples; and
6. produces one scoped uncertainty report only after every frozen run finishes.

Before starting any new validation, Validation Lab verifies the original plan,
the effective plan reconstructed from the pilot journal, and the saved selection.
This also applies when the plan stayed unchanged and no learned field was saved.
Keep the completed pilot study with the atlas configuration so the selected
model values can be checked. If the records are missing, restore the study
before starting a new validation. Each validation cohort starts from the
verified original template with zero initial momenta. Each finalist builds
a control grid at its declared spacing, even when the source configuration
specifies an external grid. Explicit full-cohort starting files are copied
and hashed separately for the archived width-refinement seed. Learned fields
remain bound to the pilot hashes. You can inspect an older study whose run
configurations refer to an external grid. Start a new validation to compare
the declared spacings or generate further evidence.

Validation Lab rejects byte-identical subject meshes before splitting the
cohort. Check the reported filenames against the specimen inventory, resolve
any duplicates explicitly and prepare a new study. File hashes alone cannot
identify the same geometry encoded in two different ways. Previous studies
remain available for inspection. Duplicated cohorts cannot be resumed or
extended to produce new evidence.

Every resample must omit at least one training subject. The lab rounds the
requested fraction to a count between three and the training size minus one.
For example, 95% of eight training subjects gives seven per resample. The
seed determines the order of selection. If a draw repeats a previous group,
the lab takes the next unused combination in that order. All finalists share
the same groups. An impossible request fails before any runs are staged.
Reduce the number of resamples or choose another fraction in that case.

The exact VTK filenames and content hashes are fixed for every training,
resampling, holdout and template robustness cohort. Added, missing or changed
meshes block the study. Distance measurements use the verified inputs staged
for each run. Keep these files with the study when restoring a backup.

After the training/resampling comparison completes, DiffeoForge creates a
separate SHA-bound holdout study. For each finalist it copies the estimated
training-only template and control points, freezes both, and estimates only the
heldout-subject momenta. The same reserved subjects are registered against every
frozen finalist. Training reconstruction error is never relabeled as heldout
error, and the original Validation Lab manifest and report remain unchanged.

## Common external evidence

Every finalist is assessed using the same surface error, P95 absolute log
triangle-area distortion relative to the initial template, invalid-face count
and Deformetrica tolerance-stop evidence. The lab records how often each
finalist wins across the training cohort and its frozen resamples.

### Surface error in new studies

Validation Lab metric **0.3** uses the [atlas QC protocol](ATLAS_SURFACE_QC.md)
(`atlas-point-to-surface-v2`) for each specimen. The lab compares **absolute
distances in mesh coordinates** with the equivalence margin. The percentage
of the target diagonal and the atlas visual-review flags play no part in
choosing a finalist.

1. For each specimen, take two area-stratified samples of 8,192 points on
   each mesh using seeds 20261021 and 20261022. Measure each point against
   the complete opposite triangle surface in double precision.
2. Keep the two directions and two repeats separate. Calculate the linear
   95th percentile (type 7) for each of the four groups. The largest of
   these four values is the specimen P95 used for paired holdout comparisons.
3. For each run, pool the **point distances** across specimens within each
   direction and repeat. Each specimen contributes 8,192 distances per group
   regardless of mesh density. Calculate the four linear P95 values and take
   their maximum as the run's external P95. This score determines which
   finalists fall within the fit margin in training and resampling.

The same measurement applies to new starting-template robustness studies.
Small localized errors can escape a global P95 even with a complete target
surface. Inspect features relevant to the biological question.

### Existing studies

Earlier studies retain metric **0.2** when reopened, resumed or recovered.
Holdouts and width extensions inherit their parent study's metric. Version
0.2 samples up to 3,000 vertices and 5,000 opposing triangles per direction
by index. Omitting a nearby triangle can give a positive distance even for
identical dense surfaces. To compare finalists under 0.3, start a separate
study with all finalists. Keep scores and rankings from different metrics
separate. If the original holdout results have been examined, reusing those
subjects cannot provide independent confirmation. See the
[metric inventory](RECONSTRUCTION_METRICS.md) for both aggregation rules.

### Selection

Deformetrica's internal attachment and regularity magnitudes are not used as a
universal cross-kernel score. Runtime is reported, but it is not an anatomical
quality metric. Within the surface-error margin, the lab compares distortion,
then prefers the smoother deformation model. If the smoothest models still
tie, no finalist wins that comparison. It stays in the denominator. Filenames,
finalist identifiers, runtime and input order never break a scientific tie.

The practical surface-error equivalence margin is 5% of a researcher-measured
smallest relevant feature when available. Without that measurement, the lab
uses 0.5% of the template diagonal as an explicitly numerical fallback and
warns that it is not a biological threshold.

## Confidence states

- `incomplete`: at least one frozen run is absent;
- `failed_validity_gate`: at least one finalist did not converge, produced
  invalid geometry, or lacks a common external metric;
- `ambiguous`: no finalist wins 60% of completed cohort comparisons;
- `sensitive`: a finalist wins at least 60% but less than 80%;
- `robust_within_search_space`: one finalist wins at least 80% of the complete
  predeclared comparisons and all required runs pass automatic validity gates.

The separate fixed-template holdout reports:

- `failed_validity_gate`: at least one frozen registration lacks valid common
  evidence;
- `ambiguous_on_holdout`: no finalist wins 60% of paired subject comparisons;
- `sensitive_on_holdout`: support is at least 60% but below 80%;
- `heldout_preference_identified`: support reaches 80%, but the training study
  had no unique prior winner to confirm;
- `confirmed_on_holdout`: at least 80% support and agreement with the training
  preference; or
- `training_preference_not_confirmed`: at least 80% support for a different
  finalist.

Even the strongest holdout state still requires an independent anatomy-specific
criterion and a final locked full-cohort atlas before strong manuscript language
is justified.

Only a robust training result supplies a recommendation for confirmation.
The reported support is the largest share of wins, including when several
finalists share that value. An ambiguous or sensitive result has no named
preference. A robust holdout result can identify a preference in this case,
but cannot confirm it. Invalid or incomplete training cannot support a
confirmation. Report version 0.2 identifies these decision rules independently
of the surface metric version. When loading an older report, DiffeoForge
reassesses the stored measurements and warns if the decision has changed.
The original JSON and HTML files remain unchanged.

## PCA stability evidence

DiffeoForge provides `compare_pca_stability` as a versioned numerical building
block for paired finalist or repeat analyses. It pairs specimens by their exact
labels and reports two complementary score-geometry measures:

- linear CKA, which is invariant to principal-component signs, orthogonal
  rotations, and a common score-scale change; and
- Spearman correlation of all paired inter-specimen score distances, which is
  also insensitive to monotone distance rescaling.

Direct loading-subspace principal angles are reported only when the declared
feature space, named feature identities, and selected subspace dimension match.
They are deliberately withheld when finalists use different control-point
systems; similarly numbered momenta coordinates are not assumed homologous.
Components are selected by a declared cumulative-variance target (90% by
default) or an explicit fixed count. The result contains no automatic pass
threshold and explicitly does not claim biological meaning or group
separation. Binding these measurements into newly versioned Validation Lab
study artifacts and prospectively calibrating thresholds remain separate work;
existing immutable studies are not reinterpreted retroactively.

Two already verified Deformetrica PCA bundles can be compared and bound into a
new immutable artifact now:

```powershell
diffeoforge reference-pca-stability `
  "C:\result-a\analysis\reference-result-analysis-v0.3" `
  "C:\result-b\analysis\reference-result-analysis-v0.3" `
  --output "C:\comparison\pca-stability" `
  --variance-target 0.90

diffeoforge reference-pca-stability-verify `
  "C:\comparison\pca-stability"
```

The verifier rechecks both complete PCA bundles, their source hashes, and the
exact stability calculation. Existing destinations are never replaced.

## Desktop workflow

Open a verified Deformetrica result and choose **Open Validation Lab** on the
Results & PCA page. DiffeoForge creates or resumes one study next to the
pilot-calibrated configuration. After the training comparison, the same dialog
prepares and runs the fixed-template holdout extension. Before execution it
states the exact run and registration count, iteration cap, broad time and disk
planning ranges, and safe-cancellation behavior. During execution it shows the
active run, first-iteration activity, logged optimizer iteration, elapsed time,
and a live ETA. Cancellation retains completed immutable runs.

The disk allowance covers all pending configurations. It uses the larger of
ten times the protected input size and the combined size of those inputs
and estimated surface exports. Each run has its own template size, subject
count and time grid. A large template can dominate the estimate even when
all target files are small. The dialog compares this allowance with current
free space. Copies, partial writes and other jobs may require more space.

If a run exhausts memory or disk space, the study stops before starting the
next configuration. Free the resource before following the recovery steps
below. Preserve the journal and the original attempt.

Each training, resampling, holdout and starting-template run uses its frozen
iteration cap and optimizer convergence tolerance. A joint atlas stop rule,
including an unlimited one, stays with the source atlas. Reaching the cap
alone does not demonstrate convergence. After an interrupted optimization,
the lab checks the saved checkpoint against the same absolute cap. It refuses
to restart from zero if the checkpoint cannot be verified or the budget is
exhausted. A cancellation before the optimizer started consumes no iterations.

## Cancellation and recovery

After you request cancellation, leave the dialog open until the current
operation stops. A cancellation at the start notification prevents launch.
Cancellation during a run asks its controller to stop and blocks the next run.

When you reopen a training or holdout study, DiffeoForge checks the order
and identity of attempts against the frozen design. The configuration, iteration
budget, cohort, local backend receipt and inventoried outputs must agree.
New completions also record the digests of the run manifest, result and inventory.
Older completions without those digests still require verifiable local artifacts.

The first check measures the results from the local files, including residuals
for each subject. This can take time on large meshes. Later checks in the same
process can reuse measurements after verifying the same inputs, outputs and logs.
A conflict with a recorded measurement prevents reuse and report generation.
Keep all attempt files and preserve the original journal when investigating
a mismatch. Verification does not restart the optimizer.

Training, holdout and template robustness each allow one writer per study.
If another writer owns the journal, wait for it to finish. A process exit
releases its journal lock. Keep older desktop versions closed while resuming.

If report publication stops after the runs have been recorded, run the same
study command again. It checks JSON and HTML against the recorded evidence,
reuses matching files and restores missing files before recording completion.
A conflicting file is preserved. Investigate the discrepancy before retrying.
If a training or holdout backend finished but its study entry is missing,
follow the [evidence recovery procedure](reference-validation-evidence-recovery.md)
to verify and adopt the original attempt.

If Validation Lab cannot read or verify a run's `result.json`, it pauses and
identifies the affected file. Close the dialog or leave it open while you
check access and locate a verified copy of that attempt. Keep the damaged
file for diagnosis. Do not copy a receipt from a different run. After an
opening failure, **Retry preparation** rechecks the study without starting
a fit. Starting or resuming a fit still requires the workload confirmation.

## Reproducible command-line workflow

Before starting or resuming template robustness, DiffeoForge checks that
the selected starting meshes have the same vertex count and the same ordered
triangle indices, including winding. Coordinates may differ. You still need
to establish anatomical correspondence. Each arm, including the baseline,
starts from a uniform grid at the specified spacing on its own template
and zero momenta. Learned or external fields stay with the source evidence.
An atlas started from those fields cannot claim this comparison as evidence
for the same initialization. All arm configurations and any checkpoints
must pass validation before the first launch. Recreate an unfinished older
study that relies on external starting fields. Completed reports remain readable.

Holdout checks match exact filenames
independently of directory order and preserve existing momentum row assignments.

```powershell
diffeoforge reference-validation-study-init `
  "C:\project\atlas-calibrated.yaml" `
  --output "C:\project\diffeoforge-validation-lab" `
  --holdout-fraction 0.20 `
  --resamples 5 `
  --resample-fraction 0.80

diffeoforge reference-validation-study-run `
  "C:\project\diffeoforge-validation-lab"

diffeoforge reference-validation-study-status `
  "C:\project\diffeoforge-validation-lab" --json

diffeoforge reference-holdout-study-init `
  "C:\project\diffeoforge-validation-lab"

diffeoforge reference-holdout-study-run `
  "C:\project\diffeoforge-validation-lab\heldout-confirmation"

diffeoforge reference-holdout-study-status `
  "C:\project\diffeoforge-validation-lab\heldout-confirmation" --json
```

The output contains a SHA-bound manifest, append-only hash-chained event
ledger, immutable candidate configurations and runs, and JSON plus HTML final
reports.

The holdout extension has its own immutable manifest, digest, event ledger, run
specifications, and JSON/HTML report. It binds the parent study manifest, parent
training report, training-run result inventories, estimated templates, estimated
control points, and exact heldout mesh bytes by SHA-256.

Restore the holdout journal together with its own manifest, attempt
directories and results. Opening the study checks each completed attempt
against the local configuration, model, cohort and output inventory. New
completions also record digests of the backend manifest, result and inventory.
If the journal belongs to another study, restore the matching backup.

### Exit codes for study execution

The validation, holdout, template robustness and calibration run commands
report technical completion separately from the scientific assessment.

| Code | Meaning |
|---:|---|
| 0 | All required runs and reports finished, or calibration reached its planned manual review without a technical failure. |
| 1 | Execution failed or results are incomplete, including `ready_to_retry` or a missing report. |
| 2 | Invalid configuration or input. |
| 130 | The user interrupted this invocation. |

The run commands return 1 for missing or changed recorded reports and
invalid result bindings even when verification fails before the first
execution event. Repeating a finished calibration checks the stored reports,
final configuration and recorded review hashes of the selected fits. It
does not launch another batch. Historical automatic selections without
review hashes retain their original evidence limits.

Only start dependent commands on exit code 0. Check the report before using
the results. An inconclusive or negative scientific verdict can still return
0. Calibration pauses for visual review even with `--complete`. A successful
status query only indicates that the study state could be read.

An adaptive pilot records its technical stop in the `completion_reason`
field of `adaptive_fit_finished`. The run command checks the recorded
reason, the iteration ledger and the saved native evidence on reopening,
including with `--complete`. A deadline can end a fully verified trial at
review. Missing evidence, a failed handoff or a reservation still held
for an incomplete trial returns 1. Only cancellation of the current
invocation returns 130. Older journals that combine cancellation and a
deadline are preserved and report an incomplete run when reopened.

## Independent synthetic ground truth

The lab also supplies an analytic benchmark generator that does not use
Deformetrica to create its truth. It creates local, global, and mixed smooth
deformations while retaining exact ordered vertex correspondence:

```powershell
diffeoforge reference-validation-synthetic-create `
  "C:\meshes\template.vtk" `
  --output "C:\validation\analytic-ground-truth" `
  --subjects-per-family 6

diffeoforge reference-validation-synthetic-evaluate `
  "C:\recovered\subject.vtk" `
  "C:\validation\analytic-ground-truth\truth-mixed-01.vtk"
```

Analytic truth tests correspondence recovery under known deformations. It does
not reproduce every biological structure, segmentation artifact, or sampling
regime and therefore cannot replace independent real-data validation.

## Interpreting the evidence

See [Validation Lab interpretation](VALIDATION_LAB_INTERPRETATION.md) for the
distinction between numerical preference and anatomical validity, the pooled
holdout tie-break, metric-sampling limitations, and comparisons with landmark PCA.
