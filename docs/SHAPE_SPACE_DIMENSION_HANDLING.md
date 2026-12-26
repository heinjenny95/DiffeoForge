# Method-specific score dimensions

The v83 public Reference workflow exposed a cache/export defect: Isomap returned
three positive axes for five subjects, but cache and CSV verification required
four axes for every method. A method's positive spectral rank can be smaller
than `subjects - 1`; an export component setting is an upper limit, not a reason
to invent extra coordinates.

The cache, resumed comparison and CSV reader now require exactly
`min(exported_score_dimensions, available_dimensions)` axes for each method.
The method document is validated first. Hashes, source identity, finite numbers,
specimen/component order and equality with the source-bound cache remain required.
New cache payloads are checked before publication. Existing valid artifacts and
their schemas are preserved; scientific embeddings and eigenvalue thresholds do
not change, and no missing axes are padded into scientific score files.

Reports also tolerate a one-axis shared comparison. Pairwise metrics use the
declared shared dimension. Existing method caches contain 2D/3D/full-rank fidelity
and need not contain separate 1D fidelity. Where absent, the 1D profile explicitly
shows `n/a`, with an explanation in HTML/PDF, rather than relabeling 2D values or
mutating a completed cache. Recorded per-method fidelity remains in the metrics
CSV. The two-axis visual overview can place a one-axis embedding on a line;
its display-only zero ordinate is not an exported scientific component.

Regression coverage uses genuinely computed rank-one and rank-two momenta cases,
Isomap with one/three axes, export caps of one/two/four, all nine methods,
cache reuse, HTML/SVG/PDF generation and deterministic re-verification. Missing
cache columns and CSV rows still fail even when their file hashes are updated.
The actual public five-subject engine output now also completes all nine methods.

Local verification: 74 Reference PCA/comparison, shape-space and PCA-stability
tests passed; repository lint passed. The nine-page public comparison PDF was
rendered and visually checked. The pre-fix full-rank comparison/PDF remains
deterministically verifiable with the corrected code.

This corrects software handling; it does not validate a biological interpretation
or make agreement between methods a parameter-selection oracle.

## Multiple exports from one run

The effective export limit is the smaller of `--exported-components` and
`subjects - 1`. For five subjects, requests for four and ten axes share a
cache entry. A request for two axes uses a separate entry, even for a method
that returns only one axis. A non-default effective limit adds `-kN` to the
automatic comparison directory and the PDF stem. Explicit destinations remain
immutable.

New v0.4 comparisons record `analysis.method_cache_version` and use the v0.4
method cache. Each entry is keyed by method, effective limit and a fingerprint
of the input manifest, result and inventory hashes. Every read checks the full
source record and parameters. If two writers publish the same key, the second
can reuse the first entry only after its method and scores match exactly.

Existing v0.3 and v0.4 comparisons without the new field still verify against
their original v0.3 cache. Keep that cache alongside those comparisons. New
exports compute their own entries on first use and leave the old files intact.

## Linear and nonlinear dimensions

Each control point contributes three momentum features. With `n` subjects and
`p` control points, both linear PCA methods can retain at most
`min(n - 1, 3 * p)` axes. The deformation kernel can reduce the metric rank
further when control points coincide. The comparison fits the full available
metric space for its reference checks, even when only a few axes are exported.
It evaluates each method at its own available dimension.

For eight subjects and two control points the linear limit is six. An RBF
kernel embedding can still provide seven axes. The comparison keeps the
overall limit of seven and validates each method separately. Agreement metrics
use row-major scores on first computation and on reload so array layout cannot
change the ordering of tied pairs. The numerical tolerances are unchanged.
