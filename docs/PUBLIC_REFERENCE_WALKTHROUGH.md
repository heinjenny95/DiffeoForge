# A small, public Reference workflow

Try the seven desktop steps with [five synthetic subjects and a separate
template](../examples/synthetic/README.md). Each surface has 162 vertices and
320 triangles. The meshes and landmarks are public-domain examples (CC0).
They have no biological interpretation.

The screenshots show two routes through the same example. The guided pilot
compares Current with Varifold. The separate atlas example uses Current,
direct initialization and a tolerance of `1e-4`. Its plots illustrate how
to read the output. Your scores and flagged specimens can differ.

To practise the full pilot, follow the guided steps. To go straight from
input checks to atlas preparation, use the manual route in step 2. If you
try both, use a different empty project folder for each run.

## Before starting

Follow the [desktop setup checks for Windows or macOS](DESKTOP_INSTALLATION.md).
Download or extract the whole `examples/synthetic` folder. Make a separate,
empty local project folder, for example `Ellipsoid trial`. Choose somewhere
writable outside the input folder.

You can check the inputs and alignment before running a fit. To compute the
pilot or atlas, the desktop must also verify a working Deformetrica 4.3
backend. On Windows this includes the managed WSL environment. If readiness
fails, keep the diagnostic message and resolve it before launching a fit.

## Seven steps

### 1. Data & engine

| Field | What to select |
| --- | --- |
| Mesh folder | `examples/synthetic/meshes` |
| File pattern | `subject-*.vtk` |
| Template | Browse to `examples/synthetic/meshes/template.vtk` |
| Project folder | Your empty `Ellipsoid trial` folder |
| Coordinate unit | **Unitless** |
| Landmarks | **Select file** → `examples/synthetic/landmarks.csv`, one level above the meshes |

Choose **Run deep mesh validation**. Expect five subjects and one template.
If no subjects match, check that **Mesh folder** points to `meshes` and
that **File pattern** contains just the pattern, without a folder path.

![Data and engine after validation, showing the file pattern, four landmarks and the alignment action](images/first-use-inputs.png)

Keep **Apply generalized Procrustes before atlas computation** checked,
**Shape only — surface scale, resolution-independent** selected and
**Allow reflections** off. Choose **Preview alignment**, then **Open visual
GPA review**. The four matching points on each mesh guide the alignment.

Inspect the overlay. To isolate one surface, enable **Show selected shaded
surface** and turn off **Show all meshes simultaneously**. Use **Next** to
inspect the individual meshes. Check that the long axes align and that
no surface has flipped.
Only after inspection, tick the review acknowledgement and choose
**Complete visual GPA review**. Back in the main window, choose **Show
alignment approval** to find the checkbox. Tick **I approve
the visually reviewed alignment** if satisfied. Choose **Continue to
parameter setting**.

![Six aligned surfaces in the visual GPA review with four consensus landmarks](images/first-use-alignment.png)

### 2. Parameter setting

Keep the starting choices for this example.

| Field | Choice |
| --- | --- |
| Matching resolution | Balance small features and overall form |
| Expected shape disparity | Moderate differences are expected |
| Deformation reach | Mix local changes and broad coordinated movement |

Choose **Analyze aligned meshes**. Keep **Recommend size from form diversity**
on and review which subjects the plan selects. Use **Build pilot calibration
plan**, then **Prepare pilot calibration** and **Run pilot calibration** as
the main action changes.

![Parameter setting after the analysis with the suggested pilot specimens](images/first-use-plan.png)

The first comparison shows the same specimen on both sides. The orange
lines show the input surface and the blue surface shows each reconstruction.

![Current and Varifold side by side for the same synthetic specimen before choosing a method](images/first-use-methods.png)

- **Individual fits** — Compare the orange original and blue reconstruction.
  Rotate both views. Choose **Use Current** or **Use Varifold** based on how
  well the ends, bends and bulges match. Review each pilot subject. Choose
  **Suitable fit** only if the reconstruction captures the features you need.
  For a mismatch, see [how to correct a fit](USER_GUIDE.md#test-the-pilot).
- **Shared model** — Check whether the same settings preserve each approved
  shape. The count here tracks approvals for those settings.
- **Joint pilot** — Inspect the shapes fitted together. An individual fit
  can look better than its joint reconstruction.
- **Atlas setup** — Review the time grids, measured shifts and limits.
  Once all checks pass and you approve the anatomy, choose **Finish pilot
  → atlas setup**. At the iteration limit the report still records that
  convergence is unconfirmed. **Refine fit (optional)** allows another
  300 iterations if a feature still needs work.

If a check fails or the pilot cannot produce a suitable fit, stop here and
record which check failed. A small synthetic dataset can expose limits in
the fitting procedure. The remaining steps apply once you finish the
pilot. To practise the atlas
steps separately, use a fresh project. After **Analyze aligned meshes**,
choose **Skip pilot with current settings**, select **Current**, then
**Generate parameter review**. This route uses manual parameters.

### 3. Review parameters

Choose **Apply completed pilot calibration** if prompted, then **Continue
to review parameters**.
Check the five subjects, settings and joint iteration limit. The short
manual example used a limit of 100. With a completed pilot, choose
**Direct start** for this exercise. Without a
pilot, check the start method in **Details**. Select **Optimizer convergence**
with **1e-4 (Deformetrica 4.3 default)** for the short example. DiffeoForge
defaults to `1e-6`. If prompted, select **Review atlas
choices** to apply your changes. Choose **Continue to supervised
Deformetrica execution**.

![Review of the direct start and optimizer stopping rule before execution](images/first-use-review.png)

### 4. Compute atlas

Select **Start reviewed Deformetrica atlas** when ready. Check the stage,
iteration count and objective. In **Live preview**, select **Enlarge** for
one of the examples, then **Back to overview**. The template and all shown
reconstructions share one accepted iteration. The earlier single-specimen
view pictured below illustrates why the counters can differ. The shapes come from iteration 39 and
the optimizer has reached iteration 42. A fast run may finish before the
next snapshot. Any time estimate to the iteration limit
can change as the run progresses. At completion, read the stopping reason
and choose **Continue to visual quality review**.

![Running atlas with its template and the fourth subject’s reconstruction against the original](images/first-use-compute.png)

### 5. Visual quality review

Inspect each flagged reconstruction against the original. With only five
subjects, consider inspecting all five. Record **Plausible**, **Uncertain**
or **Implausible**. Uncertain subjects stay in PCA with a warning.
Implausible subjects stay in the atlas but are excluded from PCA. Choose
**Finish review & compute PCA** when the required reviews are complete
and at least two subjects remain included.

![Visual quality review with one required inspection and five subjects available](images/first-use-qc.png)

### 6. Results & PCA

Check the included subjects and the scores from the default LDDMM-metric
tangent PCA. Choose **Open results folder** and compare the IDs in
`Quality control.csv` with the files in `Reconstructions`. Match
**Specimen** to **subject_label** in `PCA/Scores.csv` for rows marked
**Yes** under **Included in PCA**. The two tables can list specimens in
different orders. Keep the whole
project for [reopening or continuing the run](USER_GUIDE.md#existing-results).

![Five example subjects in the PC1 and PC2 score plot with one subject selected](images/first-use-results.png)

### 7. Visualization

Start with **2D scores**. Find a subject near either end of PC1 and switch
to **PC shapes** to see how shape changes along that axis. The endpoints
are modelled shapes and can lie beyond the observed scores. Use **Export
all media (ZIP)** for a copy of the gallery when ready.

![PC1 shapes at minus two standard deviations, the mean and plus two standard deviations](images/first-use-visualization.png)

## Reopen the example

After saving, note the run ID. In **Data & engine**, choose **Open results**
and select the same run. If it is missing, add the project folder that
contains `runs`. Match one specimen ID in the QC table to its
reconstruction and, if included, its PCA score. Use identifiers even if
the rows appear in the same order. Keep the whole project for reopening.
Use `Results` for inspection and [check what you share](PUBLICATION_BUNDLE.md#before-sharing-files).

If you cancelled a run and have a saved checkpoint, use **Resume interrupted
run**. Check the last saved iteration. If the optimizer has to rebuild its
gradient or step sizes, the result can differ from an uninterrupted fit.
For a known crash, first verify that the backend has stopped. See
[existing results](USER_GUIDE.md#existing-results) for recovery choices.

## A reviewer should record

- Platform, desktop version or commit, verified backend and settings.
- Each pause, failure or unclear action, including what was visible.
- Whether safe cancellation and reopening preserve completed work.
- Run ID, stopping reason, actual visual decisions and any differences
  between the review, PCA and exported files.

Use the [first-use record](FIRST_USE_CHECKS.md#independent-first-use-session)
to report the session. See the [earlier engineering observation](PUBLIC_REFERENCE_OBSERVATION.md)
for one worked example. Independent first-use review and scientific
validation remain separate checks.
