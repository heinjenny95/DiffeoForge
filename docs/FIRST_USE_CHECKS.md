# First-use checks for the 1.0.0 candidate

Start with the [illustrated walkthrough](PUBLIC_REFERENCE_WALKTHROUGH.md)
and the [public example](../examples/synthetic/README.md). Use a new project
and a clean application profile for each route. Keep the example inputs
unchanged. Record the source commit, package hash, operating system,
backend version and whether the run used CPU or GPU.

## Independent first-use session

Give the reviewer the installer, the example and the walkthrough. Have them
work unaided. Use one copy of this record per route. An observer can take
notes. If anyone intervenes, record the help and the last step completed
independently. Keep private paths and personal details out of shared logs.

| Record | What to capture |
| --- | --- |
| Session | Date, reviewer, platform, build, commit, package SHA-256, backend and device |
| Route | Guided pilot or manual Current, example folder, fresh project label |
| Setup | Five subjects, separate template, four landmarks per surface. Record any mismatch before fitting. |
| Review | First unclear step, expected action, actual message and any help needed |
| Atlas | Run ID, start method, iteration limit, stopping rule, last accepted iteration and reported stop reason |
| Results | QC decisions, IDs included in PCA, location of the per-run results and any export discrepancies |
| Reopening | Run ID after reopening, saved decisions, any missing files or unexpected recomputation |
| Outcome | Completed unaided, completed with help, blocked or untested. Link evidence and assign follow-up. |

If the guided pilot stalls, retain that project's record. A separate manual
run can test the remaining steps. It cannot establish guided completion.
Use a disposable project for interruption checks and preserve the original
run when comparing a resumed run.

### Shared fit and model changes

Use a separate four-specimen pilot for this exercise. Ask the reviewer
to identify the current specimen, the target of the fit and the next
decision without opening technical details.

- During transfer, distinguish the approved individual shape from the
  original specimen used in the second step. Check that the progress bar
  follows the current step and gives way to surface checks before review.
- When a denser model starts from an earlier fit, identify the starting
  test and the approved comparison in the preview. For example, 113 of
  120 new iterations after 120 previous iterations gives 233 total.
- With 2/4 specimens approved on the active model, test a denser model.
  The active count stays at 2/4 during the trial. If the reviewer adopts
  settings with only one matching approval, reopen the next specimen.
  Ask why the count now reads 1/4 and verify that the four individual
  approvals remain saved.

## Internal rehearsal on the v300 review branch

The Windows source check at `c82937a` used an isolated Qt profile and
disposable copies of the teaching example. These were separate exercises.

- A fresh project recognised four landmarks and displayed all six surfaces.
  Closing the alignment dialog without confirming left approval pending.
- A CPU run of the previously prepared Current example under WSL rejected
  a duplicate run ID. After interruption at iteration 13, the successor
  retained the iteration-zero objective and rebuilt its gradient and step
  sizes. It reached tolerance at 39 and produced five reconstructions for
  review. The 32 original run files and 16 project inputs retained their
  hashes.
- With the same settings, the uninterrupted control reached tolerance at
  iteration 47. The five reconstructions differed from the resumed results
  by an RMS distance of 0.00202 across 810 corresponding vertices in the
  aligned coordinates.
- A planned limit at 13 produced a compact checkpoint. Continuing to a
  total limit of 100 at the same tolerance restored the gradient, next step
  sizes and original objective reference. The fit stopped at 47. All nine
  scientific exports matched the uninterrupted control byte for byte,
  including the five reconstructions. The checkpoint files themselves
  differed. This comparison covers one CPU Current example.
  [Check which optimizer state was saved](RESUME_AND_RECOVERY.md#which-parts-of-the-fit-continue)
  before comparing other resumed runs with uninterrupted controls.
- A relocated, previously reviewed example opened all five visualization
  tabs in both themes. Verification covered 200 media files and 17 local
  sources. The original 416 files were unchanged. Reopening can add a
  separate media cache for the new path.

The session left the guided route, independent human review and a clean
installation of the final candidate open.

### Joint optimizer recovery after the interruption fix

The follow-up used five synthetic surfaces, Deformetrica 4.3.0 under WSL,
one CPU thread, Float32, a tolerance of 10⁻⁴ and a save interval of five.
Each comparison used an uninterrupted control with the same attachment.

| Attachment and event | Restored iteration | Tolerance stop in both runs |
| --- | ---: | ---: |
| Current, cancel at 13 | 13 | 47 |
| Current, force-kill the worker at 13 | 10 | 47 |
| Current, recover a frozen copy of an unfinished run | 10 | 47 |
| Varifold, cancel at 13 | 13 | 39 |
| Varifold, force-kill the worker at 13 | 10 | 39 |

Across these five comparisons the nine scientific exports matched their
controls byte for byte. All 810 corresponding vertices agreed exactly.
The checkpoint files had different hashes, but every stored parameter,
gradient, next step size and objective term agreed. The forced termination
tests killed only their disposable workers. The separate recovery test used
a frozen copy with the matching launch's shutdown record. These tests
cover the CPU teaching example. They leave GPU reproducibility, physical
power loss and previous research runs untested.

## Stress checks on dev299

These are internal development checks with disposable projects. They
leave independent first use and clean-machine installation open.

- Interrupt the second shared fit after native completion. Reopen, resume
  checks, and verify that the native result stays intact and approval
  remains pending. Retry with stale state and an active writer.
- Add two projects with identical run names. Verify the selected path.
  Add an empty folder. Check that the old atlas is no longer selected.
  Change the review during an export and verify that stale scores and
  galleries cannot replace the destination.
- Check all seven pages in both themes at five window sizes, including
  scaled displays. Inspect the footer, current project path and preview
  after switching projects.

On the synthetic example with Deformetrica 4.3 on a WSL CPU backend, a
desktop-policy run stopped after accepted iteration 13, before storage of
the next gradient. Resuming kept the verified objective at iteration 0.
The successor reached tolerance at 39 and the uninterrupted example at 46.
The reconstructed files differed. All 32 files in the interrupted run and
16 project inputs retained their original hashes. A separate regression
interrupts the successor again before its first local step.

See the [preview timing checks](PILOT_LIVE_RESOLUTION.md) for GPU results.

A separate desktop walkthrough ran the five synthetic subjects from
input validation through alignment, direct atlas fitting and visual QC.
For Results and Visualization, a copy of the previously reviewed teaching
project was opened at a different path. The checks covered all five
visualization tabs in both themes and verified the original 416 file
hashes. Additional tests rejected a different PCA directory, a changed
manifest and a different atlas. Cancelling during media preparation left
the original cache intact.

## What was exercised on dev297

The development check used the Windows Qt application in an isolated
session with offscreen windows and Deformetrica 4.3 on a WSL CPU backend.
The stages below include separate runs and a reopened example. The example
contains five synthetic ellipsoids and an initial template.

| Check | Observation |
| --- | --- |
| New project | Input checks recognised four landmarks. All six surfaces appeared in alignment review. Approval remained explicit. |
| Guided pilot | Current and Varifold both ran for the first selected specimen. Reopening showed the comparison awaiting review. Later pilot decisions were covered by regression tests. |
| Manual route | Skipping the pilot required a specific method. The desktop ran a direct Current atlas with a limit of 100 and tolerance of `1e-4` through to visual review. |
| Native comparison | For a separate single-thread example, running the same staged XML directly reproduced the control points, momenta, residuals, template and five reconstructions byte for byte. |
| Reopened results | All five reconstructions were inspected in two views. The example produced PCA scores and a three-component gallery. File checks covered 63 result copies and 53 ZIP entries. |
| Recovery and export | Regression tests exercised cancellation, interrupted runs, guided project discovery, duplicate run names, and export destinations with missing extensions or existing files. |

These observations apply to the example and configuration above. They do
not establish anatomical validity or performance on research meshes.

## Repeat before the freeze

- [ ] Install the integrated build on each supported clean system. Record
  backend setup, diagnostics and the first action that fails, if any.
- [ ] Ask a new user to follow the walkthrough unaided. Record where they
  hesitate, the control they expect, and whether they can find the outputs.
- [ ] Complete the guided route with a reviewer. Check individual decisions,
  shared settings, joint review, time resolution and the handoff to the atlas.
  Reopen between stages and verify the saved decisions and active model.
- [ ] Repeat the manual route. Check the recorded stop reason, inspect all
  required surfaces and compare the exported subject list with PCA inclusion.
- [ ] On disposable examples, cancel safely, resume a saved run and test
  recovery from a known stopped fixture. Verify that prior results survive.
- [ ] Repeat relevant backend and GPU checks on supported hardware. Record
  differences and investigate their effect before accepting the build.
- [ ] Attach the review record and final package inventory to the
  [release checklist](RELEASE_CHECKLIST.md). Keep independent first-use
  review, scientific validation and distribution approval separate.
