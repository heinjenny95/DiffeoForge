# DiffeoForge desktop guide

This guide describes the source interface. Check [source status](DEVELOPMENT_CONTINUITY.md)
and your installed application version separately.

## Existing results

From v256, all new fits and atlases use Deformetrica 4.3. Use **Open results**
for a completed atlas. DiffeoForge can still verify supported results from the
retired Modern engine and display their saved meshes and PCA. Keep the full
run folder together, including its manifests, inputs and result bundle.
A Modern checkpoint cannot initialize a Deformetrica run. To refit such a
dataset, start a separate Deformetrica project from the original surfaces.

## Prepare and align

Choose a mesh folder, initial template, project folder and known units. Preserve
received originals. Mesh validation checks structure, not anatomical completeness.

**Initial template:** choose a complete, clean, broadly representative surface.
Avoid an extreme specialization or damaged specimen merely because it has more
vertices. **Analyze meshes & suggest template** compares geometric descriptors
and quality warnings in the background without fitting. Preview the suggestion
and alternatives, then explicitly choose **Use selected template**. Before
applying a choice, the ranking's complete source cohort is checked in the
background without parsing the meshes again. You can cancel this check. A new
analysis retires the previous suggestion immediately, and changed files require
a fresh recommendation. Changing the file pattern or project retires the old
recommendation too. Unreadable inputs remain visible as unresolved warnings.
This is starting guidance, not anatomical approval or a promised best final atlas.

**Landmarks:** use the same identifiable anatomical locations in the same order
on every mesh, including the template. Use at least three well-spread points
which do not lie on one line. Suitable junctions, attachment boundaries or tips
depend on the organ and question. Do not guess missing features or substitute a
nearby projection. The editor's **Where should I place landmarks?** panel provides
more guidance. These points guide alignment, not atlas attachment constraints.

**Alignment:** the description below the selector follows the current choice:

| Choice | Effect |
| --- | --- |
| Shape only, area-weighted surface scale | Removes position, orientation and surface size; scale is robust to triangle subdivision. |
| Published PAMS, vertex centroid size | Uses whole-surface vertex centroid size and its published working-size preset; vertex density can affect scale. |
| Size + shape | Removes position and orientation while retaining size differences. |
| Legacy, landmark centroid size | Landmark configuration determines scale as well as orientation. |

Enable reflections only when mirrored forms are biologically interchangeable.
Inspect the aligned cohort before approval. Changed settings invalidate the
previous preview. See [alignment contracts](PROCRUSTES_ALIGNMENT.md).

## Test the pilot

Look for the right overall shape and the projections that matter for your
study. Small surface differences can remain.

When an adaptive correction pauses after the first trial, open **Inspect fit**.
If the same areas still need work, choose **Continue with the same areas**.
The next trial starts without requiring a rating. Check the starting test
shown beside the button. The search can try different settings from an
earlier fit and run further trials within its original budget.

Choose **Edit areas** to change the marks or **Suitable fit** to approve
the fit under review. Closing the window starts no work. See
[correction areas and review](BOUNDED_ADAPTIVE_CORRECTION.md) for the
distinction between the original search and a new correction.

**Shared model** counts approvals for the active settings. Local corrections
can reuse control points, so the pilot checks the current grid first. If all
specimens pass on the same settings, proceed to the joint check. When you
select **Run shared check**, the second step starts automatically only if
the transfer passes its checks.

If a fit needs more detail, the pilot may offer a denser grid for one
specimen. Review the result and compare the two approval counts before
switching. A new model can require fresh checks on the other specimens.
All approved individual fits stay saved.

Compare methods and contrasting forms before using settings for the cohort.
Matching settled previews suffice for approving, rejecting and comparing pilot
fits; full detail is optional. Mark problem areas and explain the error, while
retaining useful earlier fits. A numerical stop and a suitable anatomical fit
are different decisions. Source-interface changes do not require restarting an
existing owner test.

Saved problem-area marks remain active until explicitly cleared. To request an
unmarked follow-up, use **Clear marked areas** in the fit inspector and save the
feedback before preparing the next trial. An already prepared trial keeps its
recorded inputs and objective.

At the joint pilot's iteration limit, a reviewed fit that passes the time
resolution check can offer two choices. **Continue saved fit** adds up to
300 iterations from the latest checkpoint on that branch. **Finish pilot
provisionally** takes the selected fit to atlas setup with the warning that
optimizer convergence is unconfirmed. Neither choice is preselected.

**Objective** shows the last 20 iterations of the selected fit, including
the first time you reach the limit. The percentage is the increase in logged
log-likelihood divided by the absolute starting value for that window. A gain
of at least 1% highlights **Continue saved fit** when it resumes that fit.
With a smaller gain, both options have equal weight. Missing or unverified
values give no recommendation. This display rule uses rounded values and
does not determine convergence or measure anatomical improvement.

After a continuation, **Median surface P95** compares the two saved
reconstructions across specimens. These distances can change very little
while the objective continues to improve.

## Understand shape-space methods

Short descriptions appear beside method choices and saved-method views. Method
IDs, presets and numerical calculations are unchanged.

| Method | Meaning |
| --- | --- |
| LDDMM-metric tangent PCA | Fitted momenta in the deformation metric; the default tangent approximation to PGA. Axis shapes use shooting. |
| Tangent-distance PCoA | Coordinates from tangent distances; a cross-check of the same tangent geometry. |
| Cartesian momenta PCA | Raw momentum coordinates without the LDDMM metric; a legacy comparison. |
| Published Cartesian RBF preset | Fixed-gamma nonlinear compatibility analysis, distinct from tangent PCA. |
| Generic RBF KernelPCA | Nonlinear tangent-distance view whose scale depends on gamma. |
| Isomap | Neighborhood-path structure; exploratory and neighborhood dependent. |
| Diffusion map | Neighborhood connectivity; axes are not PCA explained-variance percentages. |

These views do not establish groups, causation or good registration. Read the
[complete method contract](REFERENCE_PCA.md).

Opening another atlas or leaving the project requests cancellation of its
running method comparison. The current numerical step can finish safely.
Completed method caches remain available in the original run. The new view
only accepts progress, results and report links for its own comparison.
Closing the application waits for pending comparisons to stop.

## Find your results

In **Results & PCA**, choose **Open results folder**. Once visual QC permits
the PCA and the desktop has verified it, DiffeoForge puts independent copies
in **Results** at the top of the project. Each atlas has its own folder.
Its name gives the run date and time in UTC, the start method when recorded,
and the stopping reason. Only confirmed iteration counts appear in the name.

| What you need | Where to look |
| --- | --- |
| Atlas template, control points, momenta and convergence | `Atlas` |
| Final surface of an individual specimen | `Reconstructions` |
| Visual decisions, fit distances and inclusion in PCA | `Quality control.csv` |
| Scores, loadings, explained variance and plots | `PCA` |
| Figures and movies from the default gallery, once ready | `Visualizations` |

Use the **Reconstruction** column in `Quality control.csv` to match filenames
to specimen IDs. The full atlas includes specimens excluded from PCA.
`Read me.txt` summarizes the run and `Sources.txt` records file checksums.

You can edit these copies. Reopening the atlas reuses matching copies and
adds a numbered folder if the review or the copies have changed. Keep the
original project to reopen, verify or continue a run. If a copy fails, free
up space or check write access and reopen the result. The atlas stays available.

## Explore and export

Visualization separates five views of the saved PCA: **2D scores**, **PC shapes**
(mean and ±2 SD), **Maps** (endpoint movement), **Movies** (PC deformation in six
views), and **3D scores** (rotatable PC1–PC3). These tabs are display choices,
not different PCA methods. Context help explains each tab. **Mesh size** applies
to 2D glyphs. With only one saved component, **PC1 scores** shows a single score
line without inventing PC2. Unavailable PC pairs and missing media tabs are
disabled with explanations. A 3D export waits for its display geometry to load.
The current-view export names its medium; **Export all media (ZIP)**
saves the gallery. Exporting does not refit an atlas or recompute PCA.

**Export data for R / geomorph** identifies each data source: a reviewed result
enables saved PCA export; selected complete landmark inputs enable a separate
geomorph handoff. See [R export contents and interpretation](R_EXPORT.md).

For help, use the [issue chooser](https://github.com/heinjenny95/DiffeoForge/issues/new/choose)
with a version and synthetic or licensed public reproduction. Keep private
specimen data and checkpoints out of public reports.
