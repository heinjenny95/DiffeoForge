# PCA of atlas-derived subject features

The current atlas workflow uses [Deformetrica momenta](REFERENCE_PCA.md).
The analysis requires independent scientific validation.

Core PCA is tracked by
[scientific-change issue #19](https://github.com/heinjenny95/DiffeoForge/issues/19);
plot and deformation-product work is tracked by
[issue #30](https://github.com/heinjenny95/DiffeoForge/issues/30).

## Feature space is part of the result

"PCA of shape" is incomplete unless the input representation is named. PCA of
raw vertices, Procrustes coordinates, deformed template endpoints, Cartesian
initial momenta, and kernel-metric tangent vectors are different analyses.

The first DiffeoForge helper implements PCA of per-subject initial momenta in
this fixed flattening order:

1. specimen order supplied by the atlas run;
2. shared control-point order;
3. Cartesian `x`, `y`, `z` within each control point.

Its result declares the feature space as
`subject_initial_momenta_cartesian` and stores every sample and feature label.
This representation is meaningful only when all subjects use the same atlas
template, control points, coordinate frame, kernel convention, and units.

## Mathematical contract

`diffeoforge.analysis.principal_component_analysis` centers a float64
sample-by-feature matrix and computes its singular value decomposition. For
`n` samples, explained variance is `singular_value^2 / (n - 1)`. The reported
total variance includes the complete centered matrix even when only a subset of
components is retained.

SVD component signs are arbitrary. DiffeoForge makes the stored result
repeatable by requiring the loading with greatest absolute value to be
positive; an exact tie uses the lowest feature index. Exact or tolerance-level
tied singular values are reported as component-index groups because individual
axes within a tied subspace are not scientifically identifiable. Numerically
zero retained components and the numerical rank are also explicit.

The result provides projection, inverse projection, and training-data
reconstruction. Arrays are read-only evidence copies. At full centered rank,
the training feature matrix reconstructs within floating-point tolerance.

Identical values in a feature column retain their exact common value as
the mean. This avoids creating apparent variance by repeatedly summing a
rounded decimal. For nearly constant columns with a large shared offset,
the software checks that a stored Float64 mean can represent the centre
to within the centring tolerance. If it cannot, PCA is unavailable.
Check the source units and offsets before interpreting scores.

## Validation

Tests compare explained variances to covariance-matrix eigenvalues, verify full
reconstruction and new-sample projection, separate retained from total
variance, freeze momenta feature ordering, detect tied/zero-variance
components, enforce the sign convention, and verify deterministic non-mutating
behavior. Invalid shapes, dtypes, labels, component counts, non-finite values,
and zero total variance fail explicitly.

The [Deformetrica reference importer](REFERENCE_PCA.md) strictly reads the
engine's estimated momenta header and subject blocks, binds specimen order to
the immutable run manifest, copies the raw parameter files, writes the same
open PCA tables and plots, and recomputes them during bundle verification.

The bundle writes dependency-light static SVGs for the scree plot and the two
standard subject-score views: PC1 versus PC2 and PC2 versus PC3. Every score
axis includes its explained-variance percentage, and both score views preserve
the exact same score matrix and subject ordering. If fewer than three
components are mathematically available, the valid PC1/PC2 view remains and
the manifest records why PC2/PC3 is unavailable; an axis is never invented.
If only PC1 is retained, the first view becomes an explicit one-dimensional
PC1 strip. Subject identifiers are stored as escaped SVG text/tooltips, and the
files contain no scripts or external resources. Bundle verification checks the
declared axes and subject order in addition to static-SVG safety.

For geometric inspection, the workflow reconstructs the endpoint of the mean
momenta and both directions of selected nonzero components. For component
`i`, its two initial-momenta vectors are exactly

```text
mean ± k * sqrt(explained_variance_i) * component_loading_i
```

Choose the amplitude `k` and the number of components explicitly in the
[Deformetrica Shooting design](REFERENCE_PCA.md#prospective-pc-deformation-shooting).
The design records the selected endpoints before execution. Archived
[Modern bundles](MODERN_ATLAS_BUNDLE.md) retain their original settings,
feature order and sign convention.

## Remaining gates

The Deformetrica desktop computes PCA after the required quality review.
Scientific validation still requires missing-subject handling, loading-focused
views, mesh rendering/quality evidence, and validation on predeclared
biological data. The paper must state the feature space, centering, component
retention, deformation amplitude, scaling/alignment policy, and treatment of
tied or rank-deficient directions. PC signs are conventional; ± endpoints are
not observed specimens, confidence intervals, or biological effects.
