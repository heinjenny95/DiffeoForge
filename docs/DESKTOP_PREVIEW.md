# Desktop setup, review and computation

The seven-step application uses Deformetrica 4.3 for pilot and atlas runs.
See the [desktop guide](USER_GUIDE.md) for the current workflow.

Tracked by [engineering issue #75](https://github.com/heinjenny95/DiffeoForge/issues/75)
and [engineering issue #77](https://github.com/heinjenny95/DiffeoForge/issues/77),
with the compute screen tracked by
[engineering issue #83](https://github.com/heinjenny95/DiffeoForge/issues/83)
and result review tracked by
[engineering issue #85](https://github.com/heinjenny95/DiffeoForge/issues/85).
The read-only reference-environment card is tracked by
[engineering issue #95](https://github.com/heinjenny95/DiffeoForge/issues/95).
The approval-bound read-only preparation-status card is tracked by
[engineering issue #133](https://github.com/heinjenny95/DiffeoForge/issues/133).
The native template projection preview is tracked by
[engineering issue #97](https://github.com/heinjenny95/DiffeoForge/issues/97).
The English alpha-smoke follow-up, confirmed atomic overwrite, explicit
convergence status, and 10,000-face planning contract are tracked by
[engineering issue #177](https://github.com/heinjenny95/DiffeoForge/issues/177).
The distribution architecture and its stricter release gates remain in
[Desktop executable and installer architecture](DESKTOP_DISTRIBUTION.md).

## Pilot display proxy fidelity

The desktop's bounded display reducer uses volume-preserving quadric edge
collapse so nearby sides of a thin feature are not merged solely because they
occupy one spatial cell. The 8,000-face limit, exact source identity and immutable
scientific geometry remain unchanged. Reduction observes cancellation through
native progress callbacks; a cancelled result cannot become a settled frame.
The NumPy-only headless fallback retains bounded vertex clustering.

These remain approximate display meshes. A settled matching preview is sufficient
for visual review, and loading original detail is an explicit optional action.
Better display fidelity does not establish anatomical suitability, optimizer
convergence or a change to the saved deformation.

## What works now

Steps 4–7 are **Compute atlas → Visual quality review → Results & PCA → Visualization**.
After completion and technical verification, Step 5 opens only the flagged cases
in descending registration-discrepancy order. **All specimens (optional)** remains
available for additional checks. The blue original is the verified
input in atlas coordinates; the orange surface is its reconstruction. Users rotate,
zoom and toggle the meshes, explicitly acknowledge visual inspection, and record
Plausible / Uncertain / Implausible. Decisions advance once through the queue and
are autosaved with the identities of both displayed meshes.

In the Deformetrica workflow, a verified visual decision on every flagged
reconstruction is required before fitting PCA. **Finish review & compute PCA**
fits the morphospace after excluding any specimens rated Implausible. Uncertain
specimens stay included with a QC warning. Every specimen stays in the atlas,
and the PCA cohort is recorded with the finalized visual review. An empty
flagged queue starts PCA automatically and uninspected cases stay unreviewed.

The screen uses a descriptive upper Tukey fence. It flags residuals greater than
`Q3 + 1.5 × IQR`, using linear quartiles over the full cohort. The threshold and
individual reasons are shown and saved. For fewer than four specimens, screening
is unavailable and manual review is required. This relative screen can miss
uniformly poor fits. Exports distinguish completed required review from
full-cohort manual review.

Release binds the verified run, original/reconstruction hashes and an immutable
finalized QC review. Reopening resumes the saved visual review. Changed
decisions require a fresh PCA snapshot before Deformetrica results can be used.
Review files live in the reference run's `reviews/` directory.
See [existing results](USER_GUIDE.md#existing-results) for supported archives.

The optional PySide6 application provides one complete setup path without a
terminal:

1. **Data & engine** — choose the input surfaces, units, initial template and
   destination. Inspect the meshes and any prealignment landmarks.
2. **Parameter setting** — review alignment and geometry, run the pilot with
   Current or Varifold and check the selected settings across specimens.
3. **Review parameters** — check the effective settings and resource requirements.
4. **Compute atlas** — confirm the start and
   [stopping rules](ATLAS_MORPHOSPACE_STOP.md), then monitor the run.
5. **Visual quality review** — inspect the required reconstructions and save
   each decision.
6. **Results & PCA** — inspect the verified atlas, PCA and cohort.
7. **Visualization** — explore the surfaces and export the selected views.

The left workflow rail is state-aware navigation rather than a passive progress
legend. A completed or otherwise available step can be opened directly; future
steps and all navigation during an active worker remain disabled. The fixed
bottom-right primary action also advances with the workflow: data selection
continues to parameter setting, aligned-mesh analysis becomes pilot planning,
pilot planning becomes automatic calibration, and the selected parameters
become parameter review.
Atlas launch leads to mandatory visual quality review, then released Results &
PCA. Both the saved review and released results can be reopened without rerunning
the atlas.

The reference path creates `atlas.yaml` and `atlas.preflight.html`. Its setup
screen does not expose a static “recommended” profile. Parameter values remain
inactive until an aligned-mesh analysis is complete. The guided route labels
geometry-derived values as provisional pilot centers, places candidate execution
before the final-value display, and locks the automatically applied
pilot-selected values. Advanced manual parameters explicitly skip the guided
pilot requirement. The guided route records geometry measurements,
researcher-selected surface detail and deformation scale, a recommendation
fingerprint, and explicit pilot-validation requirements. Every expandable
parameter guide uses its own bounded vertical scroll area, so its complete
explanation and example remain available at any window height. The expert panel
retains attachment type, deformation time discretization, RK2, line search,
checkpoint/log cadence, step scaling, Sobolev gradient controls, freeze flags,
CPU threads, and random seed. Values are rendered into the validated
configuration and exact Deformetrica XML; the fixed float32 reference precision
is not shown as editable. Geometry-scaled values are exploratory. The workflow
can continue through contained supervised execution, observed optimizer events,
elapsed time and a bounded estimate to the configured iteration limit, followed
by independently verified momenta PCA and result review. A passed reference
diagnostic proves only its listed host/runtime observations; it is not evidence
of a completed atlas or scientific convergence.

## Developer launch

This is a source preview, not an installation instruction for researchers:

```powershell
python -m pip install -e ".[desktop]"
diffeoforge-desktop
```

The base `diffeoforge` package and command-line workflow do not import Qt.
Without the optional desktop dependency, the launcher exits with a focused
installation message. The packaging seam can be checked without entering the
event loop:

```powershell
python -m diffeoforge.desktop --smoke
```

## Safety and privacy boundary

- Existing configurations are never silently overwritten. The setup screen asks
  for destructive confirmation and then atomically replaces only a file with
  the expected DiffeoForge generator marker; cancellation and write failure
  preserve the prior bytes. Generated review reports retain their own strict
  ownership checks.
- Review refreshes only reports that carry the expected DiffeoForge generator
  markers; researcher-owned paths are refused.
- Template preview and landmark loading check the source
  SHA-256 before and after parsing, and never rewrites or decimates the mesh.
  Projection switches reuse the same immutable model. The inspection preview's
  deterministic 20,000-edge display budget is always shown when it omits edges.
  Landmark clicks are resolved against the full triangle set, including when a
  lower-detail transient rendering is used while rotating a high-face-count mesh.
  Releasing the mouse always schedules a complete opaque surface repaint, so
  the transient triangle budget cannot remain visible as the final placement
  state.
  Landmark plans require at least three non-collinear points for GPA and have no
  arbitrary ten-point cap. The editor advances to the next label after every
  click; automatic loading of the next mesh after the last label is a visible
  option that can be changed during placement and is retained in draft recovery.
- Procrustes preview hashes the exact selected meshes and canonical landmark CSV before
  and after computation, writes nothing, and reports convergence, residual,
  scale, and fingerprint diagnostics. Project creation is disabled until the
  exact converged preview is explicitly approved. Form edits clear that
  approval immediately; in-place source changes are independently detected by
  the setup service before it creates a configuration or publishes aligned
  copies.
- The reference-environment check parses the exact reviewed configuration
  bytes, uses their configured container engine/image, and checks the file hash
  again afterward. It shows raw doctor evidence but performs no install, image
  build/pull, run preparation, backend start, resume, recovery, or repair. A
  passing result unlocks the separate supervised execution page.
- The reference preparation-status check requires the previously reviewed
  approval file plus its independently recorded complete-file SHA-256. It runs
  outside the event loop, remains bound to the completed config review, and
  discards results after any approval/config input drift. It exposes no prepare,
  publish, delete, rename, repair, resume, recovery, or execute action.
- Mesh inspection runs in the background. A separate supervised worker
  reports Deformetrica execution events to the interface.
- The launch must match the SHA-256 captured by the completed review. An edited
  configuration is refused until it is reviewed again.
- Check the destination and available storage before starting. Time to the
  iteration limit is an estimate. Convergence may occur earlier. See
  [resume and recovery](RESUME_AND_RECOVERY.md) for interruptions.
- Result review and per-artifact verification also run outside the GUI event
  loop. A close request waits for those read-only checks to finish; it never
  opens an artifact after a close was requested.
- Project files stay in the user-selected directory. Computation keeps
  specimen files local.

## Current limitations

Passing setup confirms only the checks listed in the report. It cannot
establish biological validity, parameter suitability or production capacity
for a particular cohort. Landmarks guide prealignment. They are not an
additional atlas attachment term. Older Modern checkpoints cannot resume
under Deformetrica.

## Preliminary Qt licensing boundary

The desktop extra currently installs the smaller official
`PySide6-Essentials` distribution because this slice uses only QtCore, QtGui,
and QtWidgets. It remains an optional PySide6 dependency and does not change
DiffeoForge's MIT license. Qt for Python is offered under LGPLv3/GPLv3 and
commercial terms, and contains components with additional third-party notices.
The official Qt guidance also describes distribution duties for LGPL builds,
including prominent notice, license/source availability, relinking rights, and
a complete review of the libraries actually shipped:

- [Qt for Python licensing](https://doc.qt.io/qtforpython-6/)
- [Licenses used in Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html)
- [Qt for Python package details](https://doc.qt.io/qtforpython-6/package_details.html)
- [Qt's LGPL obligations overview](https://www.qt.io/development/open-source-lgpl-obligations)

This repository does not claim that a future frozen binary is compliant merely
because this source preview launches. Before any installer is distributed, the
exact frozen Qt modules and all transitive licenses must be inventoried, notices
and corresponding-source instructions must be included, relinking constraints
must be reviewed, and the result must receive an appropriate legal review.
