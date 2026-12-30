# DiffeoForge 1.0.0 release notes — working draft

This draft covers changes under review since private build v300. The
candidate commit, platform builds and scientific scope remain open. See
the [release checklist](RELEASE_CHECKLIST.md) for the evidence required.

## What to check when opening an existing study

- Keep the original project, source meshes, calibration folders, run
  directories and manifests together. The files in `Results` are copies
  for inspection and analysis. Recovery needs the underlying project.
- When a study moves, check that the selected specimen, pilot, approval and
  reconstruction match the files in the local copy. Missing outputs or
  contradictory records can block continuation. Restore the complete
  original project before attempting a new fit. Keep older results intact.
- Check the starting fit, control points and iteration budget for each test.
  A fresh validation trial and a continuation answer different questions.
  Check both time grids and the optimizer stop before interpreting Stage 4.
  Visual approval alone does not confirm convergence.
- Record the stopping rule and any interruptions. A complete joint atlas
  checkpoint can restore the gradient and step sizes. An abrupt stop may
  require replaying work from the last complete checkpoint. Check the
  [recovery record](RESUME_AND_RECOVERY.md) for what was actually restored.
  Older checkpoints may lack this information.
- Switching from a movie comparison to one component releases the other
  movies and resets the position indicator.
- Join QC and PCA exports by specimen identifier. Row order can differ.
  See the [public example](PUBLIC_REFERENCE_WALKTHROUGH.md).
- New fits check the alignment or conversion record against the managed
  input cohort. If a recorded mesh is missing or has changed, restore it
  or prepare a separate project from the revised inputs.
- [Snapshot exports](SNAPSHOT_ANALYSIS.md) keep all tied nearest neighbours
  for identical momentum fields, including specimens initialized at zero.
- New [Validation Lab](VALIDATION_LAB.md) studies use the same point-to-surface
  measurement as [atlas QC](ATLAS_SURFACE_QC.md). Each specimen has equal
  weight in the cohort score. Earlier studies and their extensions keep
  metric 0.2. Start a separate study to compare all finalists under 0.3.
  Invalid training results block the holdout step.
- A new pre-atlas held-out check keeps the pilot template and controls
  fixed and stops at optimizer convergence or the smaller of 120 iterations
  and the configured budget. The full atlas retains its own stopping rule.
- The desktop sidebar shows the build in use. New HTML preflight and
  terminal reports identify the version that generated them. Check the
  original run record to identify the build used for fitting.
- Check for [local paths and specimen identifiers](PUBLICATION_BUNDLE.md#before-sharing-files)
  before distributing exports. A publication bundle retains source paths
  needed for verification.

## Scope to confirm at the freeze

Keep experimental CPU profiles and historical runs separately identified.
Archive the exact numerical settings and software revision with each result.
Recheck the numerical claims on the chosen production profile. The presence
of an experimental method in the source tree does not establish support.

Keep the [original packages and hashes](RELEASE_ARTIFACTS.md).
Record the final source revision, supported installation routes, package
checksums, migration constraints, validation results and known limitations
before replacing this draft. Keep a copy with the preprint and record any
subsequent corrections against the same source revision.
