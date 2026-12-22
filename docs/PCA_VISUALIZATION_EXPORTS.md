# PCA mesh plots, endpoint heatmaps and axis movies

v129 implements the integrated source route described in [its scope](V129_PILOT_AND_VISUALIZATION.md).
Frozen/installed verification remains separate. The requirements below retain the
original media/interpretation contract. Atlas/PCA verification and human
anatomical review remain separate. Keep
private study files, specimen identifiers and local paths outside this public
repository. Deliver media alongside the original project, with a private source
manifest and file hashes.

## Mesh plots

v141 adds independent, named specimen views for Stage 7 PCA glyphs, including a
large preview and view-aware exports. The PCA camera rotates score positions
without turning the selected surface away. See [implementation and remaining
media scope](V141_MESH_VIEWS.md).

Place each reconstruction at its saved PCA score coordinates. Use the same mesh
orientation, camera and world-to-image scale across specimens; do not jitter
coordinates or resize each specimen independently. State the explained variance
on each axis. Keep a specimen key and provide zoom or glyph-size controls when
meshes overlap. Topology-preserving display proxies are acceptable when explicitly
labelled and bound to their full-resolution sources.

For a requested component-pair figure, inspect the chosen surface view across
representative shapes before rendering the whole cohort. Use full source
surfaces for static exports when practical. If an overview remains crowded,
show a clearly marked zoom of the same score region and retain a common glyph
scale; never spread the score coordinates to make room. An optional offline
viewer can highlight one specimen and show a larger surface preview beside the
plot. Record the camera, bounds, score identity and unchanged source hashes
with the project-local delivery, preserving the earlier media and results.

## Group colours and direct specimen labels

For a requested annotated export, join group membership and display identifiers
to the exact saved PCA subject IDs. Reject missing, duplicate or ambiguous joins;
do not infer groups from point positions or row order. Keep one recorded colour
map across component pairs, point plots and mesh glyphs, with a labelled group
legend and optional marker shapes for point plots.

Place the requested identifier above each saved score position. If labels collide,
move only the labels vertically and use leader lines; never jitter the PCA scores.
Keep glyph cameras and scales common. Include all requested component pairs,
explained variance, PNG/PDF/SVG files and a private identifier/score/colour key.
An offline interactive view may offer zoom, pan, group filters and a common glyph
size control. Filtering must preserve axis limits, and ordinary page scrolling
must not change the plotted ranges accidentally.

Verify exact score preservation, complete identifier coverage in every figure,
consistent group colours, readable output, local HTML links and unchanged source
hashes. Keep private data, identity-labelled media and rendering receipts alongside
the owner's project. This is a media derivative, not a new PCA fit, a new approval
or a claim that grouping establishes a biological difference. The annotation
contract does not imply an installed UI control for importing study metadata.

## PC shapes and native integration

For score coordinate `s`, shoot `mean_momenta + s * sqrt(variance) * PC_loading`
from the saved template and control points. The mean shape is the shape shot at
the mean momenta, not the arithmetic mean of reconstructed surface vertices.
The +/-2 SD shapes are model-derived PC-axis examples, not observed specimens
or biological limits. Preserve the fitted atlas, PCA, original exports and reviews.

The PC Shapes tab plots the saved specimen scores and marks any ±2 SD example
outside their range. The observed-range view shoots the same fitted model at the
exact minimum and maximum saved score of that PC. Both views include the shape
shot from mean momenta. A PC-axis shape at a specimen's score uses the mean on
the remaining axes. The separate specimen comparison shows the original and
reconstructed surfaces for that specimen.

Version 4 visualization media include the additional native samples, score
extrema and per-sample grid receipts. Earlier media remain readable. Preparing
visualizations from a completed result creates a separate cache. Camera changes
reuse its saved native samples.

Verify the *effective* native integration grid and the exported physical time,
not just an XML setting or an output filename. A local inspection of the native
Deformetrica 4.3.0 Shooting route found that `number_of_timepoints` did not set the
Geodesic concentration used by that route. Its default produced 11 points over
`[0,1]`; choosing `tp_9` from a declaration of 10 therefore selected `t=0.9`.
An endpoint export must establish `t=1` explicitly and record the actual grid,
native precision and initial momenta. A run-scoped display adapter can do this
without changing native equations or existing runtime files. Existing application
endpoint selection is repaired in v129 source with v0.2 native grid receipts;
legacy exports remain unchanged and installed checks are tracked separately.

At publication and on reopening, each Shooting endpoint, including the mean,
must preserve the estimated atlas template's point count and ordered triangle
indices. Coordinates may change. Reordering faces or reversing their winding
breaks the correspondence check. The execution copy of the template must
match the verified design's source hash. The same topology check applies to
native display samples against their own display proxy.

## Heatmaps

Measure corresponding-vertex displacement from the shot mean on verified shared
topology. Export the displacement vector, its magnitude, and optionally its signed
component along the consistently oriented mean-surface normal. Label the latter
as a normal component, not volume change. Use a shared scale across PC axes and
signs, with fixed cameras and no unreported registration. Report normalized units
when preprocessing removed physical scale; do not label normalized coordinates as
micrometres. State whether summary statistics use vertex or surface-area weights.

## Heatmap clarity and all-maps view — pending

Owner feedback, 20 October 2026: the six-view `PC3 · −2 SD · normal-displacement`
plate is unclear, and the installed interface still does not let the owner see
all heatmaps together. These are open follow-ups to v143, not implemented fixes.
The reason the overview is unavailable in the owner's session is not yet known.

- [ ] **Clarify the static heatmap.** Use a short title identifying the PC, SD
  endpoint and reference mean. Explain signed normal displacement in plain
  language: zero means no normal displacement; the two color directions indicate
  movement along or against the mean-surface normal. Keep magnitude distinct
  from signed normal displacement and retain the correct units/shared scale.
  Label the six panels as different views of the same endpoint, with directions
  relative to the chosen view. Remove the `−2 SD → Mean → +2 SD` path caption
  from static endpoints; reserve score-path wording for movies. Put detailed
  definitions in optional help/provenance, keeping the visible explanation short.
- [ ] **Make all heatmaps accessible together.** Reproduce the reported failure
  with the owner's completed result in the installed app before choosing a fix.
  Provide an obvious **All · side by side** control covering every available PC,
  negative/positive endpoint and map kind, with clear grouping, readable labels
  and shared scales within each kind. A six-camera plate for one endpoint alone
  does not satisfy this overview. Preserve individual selection, aspect ratios,
  chosen mesh orientation and usable scroll/zoom at normal screen size/DPI.
  Verify switching between individual/all views, reopening the result and
  exporting the overview. Check the actual installed UI with this result;
  source or frozen probes alone do not close the reported usability issue.

## Movies

Show each PC independently from -2 SD through the mean to +2 SD, with visible
axis/score labels and fixed camera, mesh scale and heatmap range. Use native
Shooting samples along the PC coordinate. If playback interpolates corresponding
vertices between adjacent samples, record the sample spacing and interpolation
policy; do not present this as an optimization trajectory. Verify display-proxy
anchors against the full-resolution endpoints, and decode the delivered videos
to check frame count, rate, dimensions and actual geometry change.

Show multiple synchronized views simultaneously so a change on the far side of
the surface is visible. A complete orthographic layout pairs the two opposing
directions for each coordinate plane: XY from +/-Z, XZ from +/-Y and YZ from
+/-X. Keep the same score in every panel and label viewing direction with an
orientation glyph. Preserve aspect ratios, match camera scale across axes and
frames, and verify opposite camera vectors and visible change in each view.
This view requirement follows owner feedback about occluded PC-axis changes;
it does not establish an anatomical interpretation or an installed UI change.

Keep scripts, dependency versions, grid receipts, source immutability checks,
measurement definitions and final hashes with the private delivery. Automatic
generation beneath the PCA plots is implemented in v129 after verified result
release; independent usability acceptance remains separate.

## Media-only sharing export

For an owner-requested colleague handoff, provide a portable offline gallery with
short English media headings and relative asset links. Include the selected
figures/PDFs, current synchronized-view movies and an optional interactive plot.
Keep detailed provenance, logs, scripts, checkpoints, raw meshes and identity keys
in the private project rather than the presentation package. Numeric plot IDs
may remain. Verify media copies, local links and every ZIP member against hashes;
retain the verification receipt alongside the original private delivery. Creating
the export does not authorize sending it or uploading it to a public service.
After explicit upload authorization, verify the complete uploaded bytes against
the local export and check the requested file-specific read-only link scope.
Keep file IDs, URLs and verification receipts in the private project; preserve
other files' permissions and the separately tracked installer distribution.

The prepared offline gallery retains up to the first three score columns.
It offers pairs of the saved, varying components. With one such component it
shows the meshes on a single axis. With none it explains why a plot is
unavailable. The gallery identifies components with numerically zero variance
and preserves the exact score rows in the archive. Media cache version 5 keeps
these pages separate from previously sealed exports.

## Deferred follow-up — 19 October 2026

The initial request was a backlog entry; the owner later authorized implementation.
v138 adds the 3D view and individual exports below. Step 6 also displays saved
comparison-method results with selectable axes, PNG/JPEG export and an optional
mesh-based 3D view when at least three dimensions were saved. Method labels retain
PC, kPC, PCo, Dim or DC as appropriate; nonlinear embeddings do not acquire invented
variance percentages or native PC deformations. See [v138](V138_DESKTOP_BACKLOG.md).
Source checks, frozen delivery and independent first use remain separate gates.

- [x] **Interactive 3D morphospace.** Show PC1, PC2 and PC3 together, placing
  miniature specimen meshes at their existing verified score coordinates.
  Support rotation, pan, zoom, reset view, specimen selection/hover with score
  values, and glyph-size adjustment for overlap. Keep axis names and explained
  variance visible. Use common mesh orientation/scale and appropriately bound
  display proxies; changing glyph size must not move the PCA positions. Handle
  results with fewer than three usable PCs explicitly. Cache/preload display
  geometry with bounded background work; no atlas refit or PCA recomputation.

- [x] **Direct export of every displayed medium.** Allow individual saves for
  mesh-PCA plots, mean/minus/plus SD panels, heatmaps and each available movie.
  Add an image snapshot of the 3D morphospace using its current camera, distinct
  from an export that retains interactivity. Use **PNG** as the default lossless
  image format, optional **JPEG**, and **MP4** for video. Keep existing **PDF**
  figures and the complete gallery **ZIP**; do not make ZIP the only save route.
  Clearly distinguish current-item export from exporting all media. Preserve
  aspect ratios, legends, score/axis labels, units and shared color scales; expose
  useful output-resolution/quality choices without adding routine technical prose.
  Reuse matching verified assets and validate the saved images/video decoding.
  Keep source scientific artifacts intact and preserve the media-only package
  boundary: no automatic inclusion of raw mesh geometry or checkpoints.

Implementation starting points:
[Step 7 panel and existing ZIP export](../src/diffeoforge/desktop/visualization_panel.py),
[prepared media/gallery pipeline](../src/diffeoforge/pca_media.py).
Interacting with mesh glyphs and maintaining responsiveness across representative
cohort sizes need explicit engineering checks; reusing PCA coordinates alone
does not establish that acceptance.

## Prepare results before converged atlas completion — pending

Owner request, 19 October 2026: point plots are available first, while the other
results still need preparation. Move that preparation into the final export and
postprocessing phase so a completed workflow has its configured results ready.
This is a new backlog item, not an implemented v138 behavior or verification of
the owner's reported completed run.

- Trigger automatic preparation only after the backend explicitly reports native
  convergence, return code zero and consistent verified terminal/export metadata.
  Reaching an iteration cap, cancelling, interruption or failure must not trigger
  it. Do not infer convergence from appearance, a flat plot or a successful export.
- Prepare results for the configured analysis scope and every supported applicable
  view: saved method results, mesh morphospace plots, display geometry for optional
  interactive 3D, mean/SD panels, endpoint heatmaps and axis movies. Preserve each
  method's existing dimensionality and deformation semantics; do not invent native
  PC deformations for methods that do not support them. Do not silently enable
  additional scientific analyses or replace prior results.
- Run bounded background work during export/postprocessing with clear progress.
  Distinguish **Optimizer converged**, **Preparing results** and **Results ready**;
  report overall completion only when the required configured assets are verified.
  Optional or failed assets need a concise availability/error state and a targeted
  retry, without relabeling numerical convergence or repeating the atlas fit.
- Reuse only verified assets bound to the same source result, subject order,
  method, settings and geometry. Seal sizes/hashes and validate image/video
  decoding before publishing readiness; preserve original scientific artifacts.
- Opening Steps 6 and 7 after completion should use the prepared results and
  caches without another expensive analysis/render preparation pass. Ordinary
  interactive camera drawing may remain on demand. Numerical convergence never
  substitutes for anatomical approval or interpretation.
- Verify the trigger/non-trigger paths, preparation failure/retry, stale-cache
  rejection, responsive progress and direct access to every applicable prepared
  result after reopening the completed project.
