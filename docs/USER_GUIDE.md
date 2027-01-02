# DiffeoForge desktop guide

For a first session, [try the seven steps with five synthetic subjects](PUBLIC_REFERENCE_WALKTHROUGH.md).
This guide covers the current [source interface](DEVELOPMENT_CONTINUITY.md).
An older desktop build can have different controls.

## Existing results

Start on **Data & engine**. Keep the original project, including its inputs,
manifests and run folders. The readable copies in `Results` lack the
checkpoints and verification records needed for recovery.

Only resume checkpoints from a trusted source. The numerical backend can
load Python pickle data when it restores a run. File checks can identify a
change since the files were recorded but cannot establish who created them.

| What you want to do | Where to start |
| --- | --- |
| Return to a pilot | Select the project from **Recent projects** or set **Project folder** to the existing project. Use **Resume existing project**, then **Open saved pilot**. |
| Inspect a completed atlas | **Open results**. If the atlas is missing, add the original project folder. |
| Continue a completed atlas | Open the result and choose **Continue from this checkpoint** when available. Choose the next stopping rule and enter the new **total** iteration limit if applicable. |
| Resume after a recorded interruption | **Resume interrupted run**. Select the original project or exact run folder. A verified checkpoint is required. |
| Recover after an unrecorded stop | First confirm that the app and backend have stopped writing to the run. Use **Recover after crash** on the project or exact run folder. If already recorded as interrupted, use **Resume interrupted run**. |
| Export a supported stopped state without more fitting | **Recover final export**. |

For an atlas created after a guided pilot, start with the original project
folder. DiffeoForge also looks under the selected pilot model. If several
runs have the same name, use the displayed relative paths to tell them apart.
Choose the exact run folder if you have moved a run out of that layout.

**Atlas incomplete · Line search exhausted** means that the optimizer could
not find another acceptable update within its trial budget. The exported
surfaces and PCA describe the last accepted step and are useful for diagnosis.
The export alone cannot establish morphospace stability. Raising the overall
iteration limit does not give the search more trials per step.

For a run prepared before v303, reopen the saved pilot and start a **new
atlas** from the approved setup to use the revised search. You can reuse the
pilot, including its template and approvals. Continuing an older checkpoint
keeps its original optimizer and can reproduce the stop. Retain the old run
for comparison and check the new run's stopping reason before using the results.

When moving a completed desktop atlas, keep the full project together,
including the run's `analysis` directory and the project's `visualizations`
directory. Preserve the folder names inside the run. The desktop checks
the selected PCA cohort and deformation files against their recorded
hashes. When the path changes, it can reuse the saved media by creating
one verified copy at the new location. Allow space for this copy on first
open. The original media and the atlas remain unchanged.

[Checkpoint continuation](ATLAS_MORPHOSPACE_STOP.md#continue-a-saved-atlas-in-stages)
and [resuming an interruption](RESUME_AND_RECOVERY.md) create new runs.
New fits use Deformetrica 4.3. The desktop can still display supported
saved meshes and PCA from the retired Modern engine. To refit those data,
start a separate Deformetrica project from the original surfaces.

## Prepare and align

Choose a **Mesh folder**, **Template**, empty **Project folder** and known
**Coordinate unit**. **File pattern** selects the subjects within that folder.
For example, `subject-*.vtk` matches `subject-01.vtk`. The template file is
excluded from the subjects. Check the count with **Run deep mesh validation**.
After the first check, **Revalidate meshes** repeats the inspection without
reusing a cached result. A new selection requires its own check.
Resolve blockers on documented working copies and revalidate. Inspect
warnings for missing or damaged structures even when the files pass.

**Initial template:** choose a complete, clean, broadly representative surface.
Avoid an extreme specialization or damaged specimen merely because it has more
vertices. **Suggest template** compares geometric descriptors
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
more guidance. Landmarks guide alignment only. They do not constrain the
atlas fit.

- **Select file** loads a single landmark CSV covering the entire cohort.
- **Import folder** converts a tagged TXT, Slicer FCSV or Markups JSON file
  for each mesh. Match filenames exactly before the extension.
- **Place landmarks** opens the editor for [new points](FIRST_RUN.md#desktop-intake-before-landmarks-exist).
  **Edit landmarks** saves corrections in a separate CSV.

**Alignment:** the description below the selector follows the current choice:

| Choice | Effect |
| --- | --- |
| Shape only, area-weighted surface scale | Removes position, orientation and surface size; scale is robust to triangle subdivision. |
| Published PAMS, vertex centroid size | Uses whole-surface vertex centroid size and its published working-size preset; vertex density can affect scale. |
| Size + shape | Removes position and orientation while retaining size differences. |
| Legacy, landmark centroid size | Landmark configuration determines scale as well as orientation. |

Enable reflections only when mirrored forms are biologically interchangeable.
Select **Preview alignment**, then **Open visual GPA review**. Inspect the
overlay and individual meshes, complete the review and approve the alignment
in the main window if appropriate. **Show alignment approval** takes you to
that checkbox and leaves the decision to you. Changed settings require a fresh preview.
Use **I confirm that these meshes are already aligned** only for coordinates
whose alignment you have independently checked. See [alignment contracts](PROCRUSTES_ALIGNMENT.md).

## Test the pilot

On **Parameter setting**, specify the detail, expected differences and
deformation scale. **Analyze aligned meshes** proposes starting values.
Review the suggested pilot subjects and include contrasting forms. Build
the plan and prepare the pilot. Check backend readiness before starting it.

In the first comparison, rotate the views to check the overall outline and
important projections. Choose **Use Current** or **Use Varifold** once both
previews settle. This selects the method. Judge each reconstruction against
the original. Small surface differences can remain. Matching settled previews
are sufficient for visual decisions. Full detail is optional.

After method selection or **Needs improvement**, eligible fits offer two
ways to choose areas. **Automatic** finds surface differences. Use **Show
detected areas** to check their locations. **Interactive** opens the
marking editor. From **Inspect fit**, **show where this needs improvement**
also opens the editor.

For a local correction, use red surface brushes. Each brush must reach
both the original and the reconstruction. Enlarge or reposition any brush
that misses one surface. Save the areas, choose **Prepare interactive
correction** and check the starting fit and **Interactive · local fit**
label before launching. Green constraints, boxes and positional guides
require a different correction that also fits the whole surface.

When an adaptive correction pauses after the first trial, open **Inspect fit**.
If the same areas still need work, choose **Continue with the same areas**.
The next trial starts without requiring a rating. Check the starting test
shown beside the button. The search can try different settings from an
earlier fit and run further trials within its original budget.

Choose **Edit areas** to change the marks or **Suitable fit** to approve
the fit under review. Closing the window starts no work. See
[correction areas and review](BOUNDED_ADAPTIVE_CORRECTION.md) for the
distinction between the original search and a new correction.

Saved marks stay active until cleared. For an unmarked follow-up, use
**Clear marked areas** in the fit inspector and save the feedback before
preparing a new trial. An already prepared trial keeps its recorded inputs
and objective.

**Shared model** counts approvals for the active settings. Local corrections
can reuse control points, so the pilot checks the current grid first. If all
specimens pass on the same settings, proceed to the joint check. When you
select **Run shared check**, the second step starts automatically only if
the transfer passes its checks.

If the fit to the original finished but its checks were interrupted, reopen
the pilot. Choose **Resume checks on saved fit** or, after an abrupt exit,
**Recover saved fit and resume checks**. First confirm that the previous
process has stopped. Review the verified reconstruction before approval.
If the pilot cannot verify the saved fit, keep the project intact and
check the previous process and the project files before retrying.

If a fit needs more detail, the pilot may offer a denser grid for one
specimen. Review the result and compare the two approval counts before
switching. A new model can require fresh checks on the other specimens.
All approved individual fits stay saved.

In **Joint pilot**, inspect the reconstructions produced by fitting the
pilot subjects together. A suitable individual fit can lose detail in a
shared model. Numerical convergence alone cannot establish anatomical fit.

### Read the live preview

**Live preview** is on by default for supported new runs. Drag either
surface to rotate the linked views. The iteration above the meshes is the
one displayed. The optimizer may already be further ahead.

- **Shared model** keeps the approved individual fit on the left when the
  corresponding review is available. On the right, orange shows the target
  of the current step. During transfer this is the approved reconstruction.
  During the shared check it is the original specimen.
- **Joint pilot** shows the shared template above the reconstructions
  from the same accepted iteration. Up to four specimens appear side by
  side with their originals in orange. Use **Enlarge** to inspect one
  specimen and **Back to overview** to return. Larger pilots use the same
  selection rules as the atlas. Older saved trials may still show a selector.
- **Compute atlas** follows the active specimen during individual
  initialization. During joint fitting, all specimens contribute to the
  template at the top. Below it, the preview shows up to four examples
  from the same accepted iteration. For larger cohorts, it looks for
  contrasting shapes and keeps those specimens in view. Hover over the
  iteration to see how it chose them. Use **Enlarge** and **Back to
  overview** to inspect a pair, or clear **Overlay originals** to see
  the blue reconstructions alone. The latest logged iteration and objective
  below the preview may already describe a later step.
- **Check time resolution** shows the same saved fit on three time grids.
  Each surface appears as its calculation finishes. Select **Overlay first
  grid** to see the coarsest result in orange over the finer results.
  The header shows which grids are being compared. The results show the
  largest RMS, 95th percentile and maximum displacement of corresponding
  mesh points across the specimens and both grid comparisons. Each value
  is a percentage of the diagonal of that specimen's bounding box.

If drawing is slow, use **Light** when available or turn off **Live preview**. This changes
only the display. Snapshots can be more than 20 seconds apart. A short fit
may finish before the first image arrives. Previously prepared fits keep
their original preview capabilities. See [live display details](PILOT_LIVE_RESOLUTION.md).

### Decide whether to continue

Choose **Finish pilot → atlas setup** when the selected fit has passed the
required checks and you have approved the anatomy. You can finish at the
iteration limit. The record retains the stop reason and unconfirmed
optimizer convergence. The full atlas starts from the selected template,
control points and pilot deformations. It evaluates its own stopping rule.

Use **Refine fit (optional)** for a remaining anatomical problem. Refinement
can add up to 300 iterations from the indicated checkpoint. Review the
new fit before using it. If you interrupt refinement, you can still finish
with the earlier approved fit if its checks remain valid.

**Objective** shows the last 20 iterations of the selected fit, including
the first time you reach the limit. The percentage is the increase in logged
log-likelihood divided by the absolute starting value for that window.
The percentage uses rounded log values. It cannot establish convergence
or tell you whether an anatomical feature improved.

After a continuation, **Median surface P95** compares the two saved
reconstructions across specimens. These distances can change very little
while the objective continues to improve.

## Review and compute the atlas

If you deliberately omit calibration, choose **Skip pilot with current
settings** after the mesh analysis. If matching is still set to **Automatic**,
choose **Current** or **Varifold** explicitly. Cancel to keep the analyzed
settings and return to pilot preparation. Skipping the pilot records manual
parameters. It gives you no pilot evidence of fit quality.

On **Review parameters**, check the initialization, stopping rule and
iteration budget. With a completed pilot, both initializations reuse the
approved pilot fits. **Direct start** begins the remaining subjects at the
undeformed pilot template. **Start from individual fits** fits each of those
subjects to the fixed pilot template before joint optimization.

| Rule | When fitting stops |
| --- | --- |
| Deformetrica convergence | The latest objective gain falls strictly below the selected fraction of total progress since the joint start. Choose the 4.3 default `1e-4` or the stricter `1e-6`. This applies the original test on the current production solver. |
| Gradient convergence | The largest scaled raw derivative meets the gradient tolerance. Its default is `1e-6`. This can happen at the starting state. Equal numbers on these two rules answer different questions. |
| Morphospace stability | Every 25 accepted joint iterations the software checks distances between specimens. **Both complete windows of 200 and 400 iterations** must show less than 1% change for the cohort and less than 2% for every specimen. Earlier assessments are provisional. A joint limit is optional. |
| Fixed iteration limit | Fitting targets the reviewed count of accepted joint iterations even if the other criteria are met earlier. |

[Morphospace stability](ATLAS_MORPHOSPACE_STOP.md) is recommended and
preselected with **No joint iteration limit** for new joint production atlases.
This tests the stability of pairwise shape distances. It cannot certify
an optimum, reconstruction quality or biological validity. A budget
reached first is reported as an iteration limit. Stability is not guaranteed.
Clear the checkbox to impose a limit. Saved choices stay in effect.
Check the changes with
**Review atlas choices** if prompted. On **Compute atlas**, choose **Start
reviewed Deformetrica atlas**. A time estimate to the iteration limit depends
on the observed pace. It cannot predict convergence. To interrupt, choose
**Cancel safely** and wait for the recorded stop. Any run can also stop for
technical reasons.

For **Deformetrica convergence** or **Gradient convergence**, select
**No joint iteration limit** to let the chosen test determine when to
finish. These two rules start with a limit unless you choose otherwise.
Check the rule, tolerance and limit together before starting or continuing.
An open-ended fit can take a long time. Keep **Fixed iteration limit** for
experiments that must reach a specific count. The pilot and individual
initialization fits keep their own budgets.

To see which other rules have already been met, expand **Stopping criteria**. A secondary
hit saves the exact accepted state and leaves the primary decision unchanged.
Look in the run's `output/Stopping criteria summary.csv` for the first hits
and their measured values. An unavailable value is marked `NA`. Reaching a
limit or a stable distance matrix does not imply gradient convergence.

Keep the whole run folder. To reconstruct a saved state, follow
[Analyse a saved joint atlas state](SNAPSHOT_ANALYSIS.md). Inspect the
reconstructions for that state separately. The final atlas's visual decisions
apply only to the final atlas. For older projects, read the recorded numerical
profile and rule before comparing thresholds.

## Review the reconstructions

In **Visual quality review**, inspect the flagged reconstructions and any
additional specimens relevant to your question. A case without a flag can
still have a local mismatch. Rotate the overlay and record the actual
decision.

- **Plausible** retains the specimen in PCA.
- **Uncertain** retains it with a warning.
- **Implausible** excludes it from PCA. The fitted atlas still contains it.

Choose **Finish review & compute PCA** when all required cases have been
reviewed. At least two included subjects are needed. To investigate a
problem in a separate pilot, use **Recalibrate QC concerns** when offered.

## Understand shape-space methods

In **Results & PCA**, review the included subjects before comparing methods.
Short descriptions appear beside method choices and saved-method views.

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

For a separate export such as **Export scores (CSV)**, you can type a name
without its extension. If adding the extension would replace an existing file,
choose a new name or explicitly select the existing file in the save dialog.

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
