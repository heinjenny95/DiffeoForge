# Verified Deformetrica result analysis and deformation-kernel PCA

Status: **connected source-level analysis path; not yet scientifically validated**

A completed DiffeoForge Deformetrica run can now produce a self-contained PCA
snapshot from Deformetrica's estimated subject initial momenta. The desktop does
this automatically after parent verification succeeds. The same operation is
available without the GUI:

```powershell
diffeoforge reference-pca RUN_DIRECTORY
diffeoforge reference-pca-verify `
  RUN_DIRECTORY/analysis/reference-result-analysis-v0.3 `
  --source-run RUN_DIRECTORY
```

Neither command edits the completed run outputs. The default destination is a
new, non-replacing directory at
`RUN_DIRECTORY/analysis/reference-result-analysis-v0.3`. An existing
destination is refused. Legacy `reference-momenta-pca` snapshots remain
readable and are never upgraded in place. Version 0.2 Cartesian snapshots also
remain verifiable.

When a new PCA exceeds the memory estimate limit or has no measurable
sample variance, the desktop keeps the verified visual review open and
explains why PCA is unavailable. You can inspect the saved decisions and
retry preparation. Revise decisions only on scientific grounds. The results
remain locked until the selected cohort produces a verified PCA. A damaged
or unverifiable saved analysis still stops loading.

## Accepted source contract

The importer first runs the complete terminal-run verifier. Its output
inventory must list exactly one filename ending in
`__EstimatedParameters__Momenta.txt` and exactly one ending in
`__EstimatedParameters__ControlPoints.txt`. Every output file must still match
its inventoried path, byte count, and SHA-256, and no unlisted output file may
be present.

The momenta parser then requires Deformetrica's three-integer header:

```text
subject_count control_point_count dimension
```

Only dimension three is accepted. The remaining finite numeric rows must match
`subject_count * control_point_count` exactly. Blank separator lines are
allowed; missing, extra, nonnumeric, or non-finite rows fail. The separate
control-point file must contain exactly the declared number of finite XYZ rows.

## Prospective PC deformation Shooting

Deformetrica Shooting produces the reference PCA deformation meshes.
First, prepare the design without running the solver.

```powershell
diffeoforge reference-pca-deformation-design RUN_DIRECTORY `
  --output C:\path\to\new-shooting-design `
  --components 3 `
  --standard-deviations 2

diffeoforge reference-pca-deformation-design-verify `
  C:\path\to\new-shooting-design `
  --source-run RUN_DIRECTORY

diffeoforge reference-pca-deformation-run `
  C:\path\to\new-shooting-design

diffeoforge reference-pca-deformation-verify `
  RUN_DIRECTORY\analysis\reference-pca-deformations-v0.2-result `
  --source-run RUN_DIRECTORY
```

The prospective design copies and binds the estimated Deformetrica template
and control points, derives exact mean and ±PC momenta from the verified PCA,
changes only the source model type to `Shooting`, preserves the source
deformation and integration settings, and records the exact source runtime.
Its status is `prospective_not_executed`: creating or verifying it starts no
process and makes no endpoint-mesh claim. The separate execution command uses
the exact source launcher/thread/device contract for one `deformetrica compute`
operation, captures stdout and stderr, refuses an existing destination, and
publishes only after every final-timepoint surface has the source template's
point and triangle counts. Its verifier rechecks the nested prospective design,
source hashes, exact inventory, endpoint identities, file hashes, and VTK
topology. Runtime completion remains engineering evidence, not biological
validation. The default result location is detected by the desktop, which then
adds the verified mean and ±PC surfaces to the existing native 3D viewer.

Shooting uses the same host working-directory policy as atlas execution. Native
launchers retain their run directory; WSL and container launchers select it with
`--cd` and `--workdir` respectively, without redundantly passing a long project
path to Windows process creation. This avoids Windows error 267 at launch for
deeply nested saved runs. Existing verified designs can be retried explicitly
without recalculating the atlas or PCA; failed executions publish no result.

For a completed Deformetrica result, the source desktop also exposes this as
`Generate verified PC shape meshes…`. The action first reuses and verifies an
existing default design or creates a new immutable design for at most PC1–PC3 at
±2 standard deviations, then runs the exact source runtime on a background
worker. The window reports elapsed time, remains open until the subprocess has
stopped, and reloads the complete result only after the new result inventory,
hashes, endpoint identities, and VTK topology pass verification. Failure leaves
the previously verified result loaded and never restarts automatically. The CLI
remains the explicit interface for other component counts or endpoint distances.

Subject identity and order come from the immutable run manifest's subject input
records. This is the same order used when DiffeoForge wrote Deformetrica's
dataset XML. Features are flattened in this declared order:

1. subject;
2. shared control point;
3. Cartesian X, Y, Z.

## Analysis method

The default is deterministic tangent-momenta PCA in the fitted Deformetrica
deformation-kernel metric. For control points `q` and deformation width `w`,
DiffeoForge uses Deformetrica's Gaussian convention
`K(q_i,q_j) = exp(-||q_i-q_j||² / w²)` and the vector-valued metric
`K tensor I3`. PCA is performed in a numerically whitened representation, while
the stored inverse components reconstruct exact momenta that can be passed to
Deformetrica Shooting. The bundle records the source width, kernel convention,
and control-point hash.

The maximum retained component count is `min(subjects - 1, metric rank)`;
`--components` can request a smaller explicit count. The stored sign convention
makes the largest-absolute reconstructed momenta loading positive, with the
lowest feature index used for ties. Component signs remain conventional.

Legacy Cartesian momenta PCA remains an explicit option:

```powershell
diffeoforge reference-pca RUN_DIRECTORY --method cartesian_momenta_pca `
  --output C:\path\to\new-cartesian-comparison
```

Generic RBF KernelPCA is not the default. It changes with its bandwidth and has
no automatic inverse to shootable momenta. DiffeoForge exposes it only inside a
named sensitivity comparison alongside PCoA, Isomap, and diffusion maps:

```powershell
diffeoforge reference-shape-space-comparison RUN_DIRECTORY
diffeoforge reference-shape-space-comparison-verify `
  RUN_DIRECTORY/analysis/reference-shape-space-comparison-v0.4
```

The comparison tests RBF gamma at 0.5, 1, and 2 times the median-distance
heuristic, records distance fidelity, optimally scaled stress, centered-kernel
alignment, and outlier overlap, and exports method scores. Version 0.4 also
calculates every selected method pair at 2, 3, 10, and the maximum exported
dimensions where available. The pairwise evidence includes specimen-distance
correlation, orthogonal Procrustes correlation, centered-kernel alignment,
five-nearest-neighbor overlap, and top-outlier overlap. These are descriptive
agreement measures rather than p-values or biological equivalence tests.

The version 0.4 bundle opens a static `comparison-report.html` and stores an
aligned two-axis score overview, a method-by-metric profile, low- and
higher-dimensional agreement heatmaps, exact pairwise CSV values, and the
unchanged original score coordinates. The overview removes translation,
uniform scale, rotation, and reflection only for visual comparison; it never
overwrites `scores.csv`. LDDMM tangent PCoA is an independent distance-based
cross-check. Isomap and diffusion maps are exploratory views. Exact geodesic
PGA is documented as not executed because it requires additional fitting or
shooting rather than cost-free post-processing. Version 0.3 selection bundles
remain verifiable.

The desktop additionally writes a printable PDF directly into the DiffeoForge
project folder after the selected comparison passes full verification. Its
stable filename includes the source run ID and method-selection fingerprint.
The PDF is a project-level derivative rather than a mutation of the immutable
comparison bundle: adjacent provenance JSON and SHA-256 sidecar files bind its
bytes to the exact comparison manifest, run, selection, and creation record.
An existing complete export is regenerated and hash-verified before reuse;
partial, changed, or colliding files are never silently overwritten. The result
view exposes separate actions for the PDF report and the local HTML evidence.

Verification keeps source identities, score values, document contents, artifact
sizes, and SHA-256 hashes exact. Score-derived agreement statistics are recomputed
with relative tolerance `1e-12` and absolute tolerance `1e-15` so that harmless
last-bit NumPy/BLAS differences do not reject the same exported scores; structural
changes and larger numerical drift still fail verification.

Version 0.2 also exports a named **Roberts et al. (2026) compatibility preset**:
RBF KernelPCA on flattened Cartesian momenta with the published fixed
`gamma = 0.00000025`. It is present to reproduce and compare that workflow, not to
replace the model-aligned default. The manifest records that the paper's scikit-learn
call requested inverse fitting while DiffeoForge does not claim or export a shootable
preimage from this generic kernel embedding. Version 0.1 comparison bundles remain
verifiable.

## Paired stability and principal angles

`reference-pca-stability` and `atlas-compare` compare loading subspaces in
the fitted PCA metric. For reconstruction rows `C₁` and `C₂`, the cosines
of the principal angles are the singular values of `C₁ M C₂ᵀ`. The fitted
projection rows already contain `C₁ M`, so comparison needs no dense
deformation kernel. Cartesian PCA retains the ordinary Euclidean product.

Metric angles require the same method, ordered features, control coordinates,
kernel convention and width, and equal selected dimensions. Verified bundle
comparisons also require identical control-file hashes. Atlas comparisons
check the units in each verified run. Standalone PCA bundles lack a unit
field, so confirm common units and coordinate frame independently. Paired
score statistics can still be available when loading angles are withheld.

The score comparison scales each score matrix by a single power of two
before computing linear CKA and pairwise distances. Distance ranks use the
largest distance in their own matrix as the unit for tie detection. This
preserves the relative weights of the axes when two fits have different
overall scales. Nonfinite scores, constant scores and all-tied distances
cannot support a stability claim. If a previous comparison at extreme scales
fails exact verification, keep it and recompute the comparison in a new
directory from the verified bundles.

Metric stability evidence now uses version 0.2. Earlier metric comparisons
used a Euclidean product on reconstruction rows and could report a nonzero
angle even for identical subspaces. Exact verification rejects those old
reports. Keep them intact and generate a new comparison in a separate
directory from the original verified PCA bundles. No atlas refit is needed.

## Published evidence

The atomic bundle contains:

- byte-for-byte copies of raw Deformetrica momenta and control points;
- byte-for-byte copies of the objective-history CSV and terminal log;
- normalized open CSV tables with subject and control-point identity;
- a deterministic convergence SVG with the last logged iteration, configured
  maximum, runtime, and bounded terminal stop evidence;
- PCA summary, scores, loadings, and mean as JSON/CSV;
- static script-free scree, PC1/PC2, and, when available, PC2/PC3 SVGs;
- a complete artifact inventory with byte counts and SHA-256 hashes;
- source run manifest, result, and output-inventory hashes; and
- a versioned manifest plus its own SHA-256 sidecar.

Verification checks the exact inventory, raw parameter hashes and dimensions,
recomputes the PCA from the copied raw values, regenerates the convergence SVG,
and compares the resulting statistics and tables. Supplying `--source-run`
additionally requires the current source run to match the recorded hashes,
objective history, terminal log, and subject order.

Deformetrica 4.3 applies an accepted step before testing its internal
objective-change tolerance, but does not print that final accepted step when
the test triggers. Consequently, a tolerance-stopped curve ends at the
preceding logged state. DiffeoForge records this explicitly and does not turn
the internal stop signal into a claim of adequate registration or scientific
convergence.

### Reading PCA table labels

New `analysis/pca-summary.json` files declare `csv_text_encoding` as
`apostrophe-v2`. Scores, loadings, means and the momenta table use this
encoding. Formula prefixes and literal leading apostrophes receive one
extra apostrophe, even if spaces precede them. For example, `-A.vtk`
becomes `'-A.vtk` and `'-A.vtk` becomes `''-A.vtk`. Use a CSV reader with UTF-8
and `newline=""`. Apply
`diffeoforge.scientific_csv.decode_csv_text_cell` only to text fields.
Negative numeric values remain numbers. JSON labels and the R handoff's
specimen names retain the original spelling.

Older summaries lack the encoding field. Their CSV labels alone can be
ambiguous. Use the verified summary's ordered labels to recover identities.
Verification preserves the original files.

## Scientific boundary

This PCA is an exploratory coordinate summary. It does not prove adequate atlas
registration, optimizer convergence, group separation, taxonomic structure,
biological effect, or causality. The current reference result viewer
exposes executed mean/positive/negative PC deformation meshes only when their
separate Shooting result exists at the default location and passes full
verification. Covariate-aware plots and inferential statistics likewise
require separate methods and validation decisions.

New v0.2 axis exports verify the actual native integration grid and physical t=1.
Legacy v0.1 evidence remains readable and unchanged, with its unverified endpoint
time labeled. See [v129 scope](V129_PILOT_AND_VISUALIZATION.md).
