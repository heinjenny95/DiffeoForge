# v115 — compact reference checkpoints

New reference preparations and immutable resume successors default to
`output.checkpoint_mode: compact_final_export` (backend contract 0.5).
The protected run-local Python adapter uses the existing reference interpreter;
the installed Deformetrica environment is unchanged. Legacy saved evidence is
read without rewriting it. An explicit `native_full_outputs` schedule remains
available for comparison.

During optimization, the configured save cadence serializes the native optimizer
state without shooting and exporting every subject's complete mesh trajectory.
State replacement uses a temporary file, synchronization and atomic rename, so
a failed serialization leaves the preceding checkpoint intact. After the native
optimizer returns normally, the adapter saves a checkpoint before calling the
unchanged final output writer once. All retained flows, final reconstructions,
estimated template, controls, momenta and residuals remain available after a
successful export. Export progress reports completed subjects.

Neither attachment, gradients, optimization steps, convergence criteria,
integration, timepoint count, geometry nor anatomical decisions are changed.
The final export can still be expensive and requires the existing storage reserve.
Interrupted runs may contain only checkpoints; final mesh outputs are not promised
until export completes. A failed final export retains a resumable state.

## Recovery during individual atlas initialization

New fixed-basis initialization runs publish a checkpoint and its version 0.2
progress record together under `output/atlas-initializers/`. Each generation
number counts completed rows, including any preserved pilot rows. The adapter
verifies both files before renaming their staging directory. It retains the
two latest generations. Recovery ignores pending directories, verifies the
cohort, completed rows, inventory and checkpoint digest, and stages the most
recent intact pair in a new run. An unfinished row can require recomputation.
Existing version 0.1 records retain their original checkpoint checks.

Once joint optimization starts, the canonical joint checkpoint takes
precedence. The successor preserves the original pre-joint comparisons for
an enabled early review. If the optimizer stops before the scheduled review
iteration, a pending receipt binds that stop to its checkpoint before mesh
export. Reopening an interrupted export can finish the review evidence
without running more iterations. A required starting-fit screen still runs
if it was interrupted. Only a separate researcher decision can grant approval.

## Native resume semantics

Resume continues through a new hash-bound successor, including migration of a
legacy interrupted run to the compact output schedule. Source inputs, checkpoint,
manifest, inventory, results and decisions are preserved. Native Deformetrica 4.3
restores parameters and iteration but reinitializes objective baseline, gradient
and line-search state; resume is not an identical optimizer trajectory guarantee.

For eligible legacy regional L-BFGS fits, new starts and successors install
the SciPy message adapter before importing any Deformetrica model. Otherwise
the estimator can bind the original optimizer and fail to decode a text
message after convergence. A synthetic quadratic test with Deformetrica
4.3.0 and SciPy 1.10.1 restored iteration 2 and converged with and without
the singleton momentum adapter. Guarded trials retain their separate
policy that excludes automatic resume. Existing prepared files stay unchanged.

Verification includes failed checkpoint replacement, final-export failure,
GradientAscent output scheduling, plan/manifest protection, launcher,
resume and production-readiness regressions. A real reference-runtime synthetic
comparison produced exactly equal learned arrays and byte-identical final VTKs
with the original and compact schedules. Four compact periodic saves performed
no mesh export; one final export retained the same nine VTKs. A synthetic resume
restored iteration 4 and completed iteration 5. These are engineering checks,
not scientific validation or a completion-time guarantee for a private cohort.

The v114 desktop responsiveness correction is included in installed v115.
Ninety-two scoped regressions and frozen packaging/installation checks passed;
see [verified local delivery](V115_DELIVERY.md).
