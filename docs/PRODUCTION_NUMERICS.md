# Production numerical qualification

## Acceptance protocol before running comparisons

This protocol applies to synthetic geometry only. Keep the CPU and CUDA paths
separate. Use the actual pinned Deformetrica 4.3 process and record the KeOps
backend, not just device visibility. The CPU oracle uses direct Gaussian sums
or an independently integrated field. The independent geometry and PCA cases
have their own preregistered bounds.

* In binary64, require absolute error divided by max(1, absolute reference)
  at most 1e-10 for surface energies and replayed coordinates, 1e-7 for
  directional derivatives. Include all free components. The gradient allowance
  includes differentiation error. A negative squared norm outside a roundoff
  envelope is a failed evaluation. Within it, do not claim relative accuracy
  or infer stationarity from a small difference.
* Reopened parameters must be bitwise equivalent after a decimal round trip.
  On the same deterministic configuration, require identical saved parameters,
  gradients, rates, reference and accepted index at equivalent optimizer
  boundaries. Check measurement indices and history separately. An interrupted
  in-flight step may be recomputed. Reject incompatible optimizer identities.
* Verify that halving time intervals with smooth nonstationary trajectories
  gives first-order Euler and second-order Heun behavior in the resolved
  asymptotic range. A stationary trajectory is an exact control.
* Use the corrected uncached double calculation as the speed baseline. Time
  warmed repeated forward and backward calls at the same shapes and thread
  counts. Exclude compilation and setup. Record median, CPU peak RSS and
  available device telemetry. For an optimization require at most 1e-10
  scaled error on values, 1e-8 on full gradients, and no changed decision on
  the paired recovery cases. Use absolute error near zero. Only enable an
  accelerator when the targeted work actually gets faster. No truncation,
  reduced precision or approximation is part of this protocol.

These are software checks on manufactured cases. They are not biological
equivalence margins or promises of bitwise identity across different machines.

## Using the production profile

New Deformetrica surface projects created through project initialization and
the desktop carry `runtime.production_profile = surface-f64-v1` and
`runtime.precision = float64`. No additional method selector is needed.
The profile is distinct from the historical CPU experiment in
[NUMERICAL_BASELINE.md](NUMERICAL_BASELINE.md). Treat a configuration
without the production marker as historical, including an old hand-written
configuration requesting Float64. A precision flag on its own does not
identify the new geometry, integration, search or export algorithms.
Keep the original project for replay. To obtain production results, initialize
a separate project from the original meshes and re-estimate its fields.

### Run identity and transfer

* The staged adapter records the production identifier and SHA-256 of the
  deployed arithmetic. GradientAscent adds the search, optimizer state,
  morphospace code and report revision to the identity. The CUDA path
  includes the dense derivative implementation. The QC method is versioned.
  The effective model, optimization, runtime, atlas policy and applicable
  execution and regional settings have a separate digest. Protected manifests,
  engine files and input inventories bind the run to its actual data.
* A continuation additionally checks the ordered labels, model, method,
  runtime and search implementation. Deliberate budget, logging, save
  frequency, tolerance or stopping changes have their own provenance.
  They need not reset a compatible optimizer. A different integration model,
  precision or numerical implementation cannot silently inherit its state.
  Keep the source revision and native environment with the result. A settings
  digest alone cannot identify the hardware or every binary dependency.
* Pilot search, approved working fields, common basis, transfer, time-grid
  checks and atlas initialization retain the production identity. A field
  includes its source evidence. Its control coordinates must match the
  prescribed production basis exactly. An intended grid experiment can
  shoot a fixed field on a new grid. It cannot be used to claim that the
  original optimization ran on that grid.
* Independent calibration and resampling use their own stopping budgets.
  Pilot steps do not count as joint observations. The joint history starts
  on the shared cohort. [Initialization and stopping](ATLAS_MORPHOSPACE_STOP.md)
  and [recovery](RESUME_AND_RECOVERY.md) explain mode changes, interruptions
  and old checkpoints.
* Scientific shooting, PCA deformations and result verification check the
  source model and protected files. Production control coordinates and
  scientific VTK points use up to 17 significant decimal digits. Read
  momenta from the native parameter file. Display precision, preview meshes
  and rounded convergence logs are unsuitable as replacement state.
  Reading ASCII coordinates in binary64 preserves digits present in the
  input. It cannot recover digits discarded by an earlier writer.

### Computation and stopping

The adapter runs in the pinned native process. Surface centroids, area
vectors with an explicit cross-product axis, variances, norms, kernel
products, pKp and free gradients use binary64. Target self terms use a
single local cache with exact validation of geometry, faces, types, metric,
kernel and execution settings. Invalid geometry and nonfinite arithmetic
fail the evaluation. A tiny cancellation residual by itself provides no
evidence of a zero derivative. Both integration schemes use the same
geometry. For RK2 the corrector uses the actual next field through the last
interval. The Windows CUDA route uses the verified WSL launcher, KeOps
kernel mode and host binary64 arrays. The dense derivatives address fixed
targets and first derivatives in this model. They do not establish support
for Hessians, sparse reductions or arbitrary CUDA runtimes.

The [GradientAscent protocol](SAFEGUARDED_ASCENT.md) defines the strong Wolfe
tests, tolerances, failure reasons and reuse of the accepted derivative.
Version 3 joint policies default to open-ended morphospace stability for a new
eligible atlas. The [relative gain and gradient rules](STOPPING_NATIVE.md)
remain selectable and monitored. A separate observer digest binds restoration.
The reference
comparisons below describe the frozen Phase 11 implementation. See
[independent stopping](INDEPENDENT_STOPPING.md) for the later qualification.
L-BFGS pilot paths retain their own solver,
finite-state checks and stopping rules. The automatic morphospace stop uses
both full windows in version 2. Historical reports preserve their original
decision semantics.

### Interpreting a new analysis

Use midpoint shooting with Heun transport as the starting recommendation
and check nested grids with N and 2N−1 time points. Report time points and
intervals separately. Check fixed-field endpoints, then refit where grid
sensitivity matters. The existing project setup may start at ten time points
with Euler. That value is a setup choice with no universal accuracy guarantee.
Use 1e-4 for exploratory first-order checks and test 1e-6 for a strict
stationarity claim. Budget in stages and report the terminal reason. A budget
of 100 cannot cover the longer stability window. Zero initial distances can
also delay the first valid comparison. For studies of between-subject geometry
require both stability windows and a separate review of local anatomy.
An observed quality stop is distinct from a first-order stop.

See [independent synthetic checks](SYNTHETIC_GROUND_TRUTH.md),
[surface QC](ATLAS_SURFACE_QC.md), [PCA](REFERENCE_PCA.md) and
[manuscript methods](PRODUCTION_METHODS.md) for formulas and interpretation.

### Repeating the numerical checks

With the existing test environment and the checkout's `src` on
`PYTHONPATH`, run the full suite. Set
`DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON`,
`DIFFEOFORGE_VARIFOLD_CPU_PYTHON` and
`DIFFEOFORGE_VARIFOLD_GPU_PYTHON` to the corresponding absolute native
interpreters for the additional integration tests. On Linux use an isolated
home, a private KeOps cache and a Linux filesystem for native test work.

```sh
python -m pytest -q
python -m pytest -q tests/test_production_surface_profile.py tests/test_reference_gradient_search.py tests/test_reference_optimizer_checkpoint.py tests/test_reference_morphospace_native.py
python -m pytest -q tests/test_synthetic_shooting.py tests/test_synthetic_morphospace.py tests/test_synthetic_surface_qc.py
```

With the qualified native Python 3.8 environments use the following commands
for warmed forward and backward timing. Keep thread counts fixed.

```sh
"$DIFFEOFORGE_VARIFOLD_CPU_PYTHON" tools/benchmark_surface_production.py --cpu
"$DIFFEOFORGE_VARIFOLD_GPU_PYTHON" tools/benchmark_surface_production.py
```

Each row reports one forward evaluation and its derivatives after a warm-up,
with a median of five measurements. The workload contains one control-driven
displacement and a surface term per subject. It omits a full trajectory,
search and exports. RSS is the running process high-water mark. Input and
output bytes describe tensors at the KeOps boundary. Driver copies and
device memory need separate measurement. Faster dense reductions on large
meshes do not imply a faster full atlas on a small cohort.

## Synthetic qualification results

With the pinned CPU and RTX 4080 CUDA/KeOps environments, both metrics
passed independent two-subject, two-object derivative checks. In the CUDA
run all 9,064 recorded reductions used the GPU with double host input and
output. The largest absolute errors in the native objective terms were
below 7.11e-15 and in the 45 free derivative coordinates below 7.56e-15
across both environments. These are small, well-conditioned cases.

In ten four-subject runs, save after two accepted steps and continue to
four. Shoot again from the exported parameters. The maximum absolute
coordinate discrepancy over 40 reconstructions was zero on the original
seven-point grid. On changing from seven to thirteen time points at fixed
fields, the largest changes were below 5.28e-5 for Euler and 3.90e-7 for
RK2. Paired CPU/Torch and CUDA/KeOps endpoints on the same grid differed
by less than 6.67e-16. These observations apply to the selected fields.

A longer CPU control used the supplied synthetic template and the local
04 and 07 and mixed 01 and 08 shapes of the synthetic validation benchmark
with eight subjects per family. The template diagonal was 2.823331365603407.
The declared central attachment and deformation widths were 0.1 and 0.2
times that diagonal, with control spacing equal to the deformation width,
noise standard deviation 0.070583284, 36 generated controls, RK2 with ten
time points, a single host thread and the standard smoothed search direction.
For both metrics the short comparison passed at 475. The long comparison
was still above 1% at 900. At 925 Current and Varifold passed both windows.
The cohort changes over 400 steps were 0.99994086% and 0.98546000%.
An independent stage ending at 237 followed by a switch from iteration
target to quality stopping reproduced the scheduled observations and
terminal optimizer contents exactly for each metric.

At the same central settings, separate tolerance runs capped at 2,000
accepted iterations had scaled gradient residuals of 0.001639 and 0.001554.
Removing smoothing gave 0.000740 and 0.000842. None passed even 1e-4.
A separate Current calibration screen of 18 candidates at a cap of 100
yielded no converged candidate. A separate screen of 18 variants with deformations
attenuated by a factor of 2 to the power −30 satisfied the first-order
criterion on input. Do not equate an exhausted calibration budget with
a successful calibration. Avoid generalizing a synthetic budget to a
biological application.

In the two-subject, 384-control, 32,768-source-face benchmark the median
Current times for uncached, cached and fused CUDA arithmetic were 1,720,
1,522 and 658 ms. Varifold took 2,699, 2,451 and 814 ms. Current reductions
fell from 22 to 12 and Varifold from 28 to 12. The largest measured scaled
gradient discrepancy in the twelve paired GPU cases was below 3.96e-16.
For CPU/Torch with 2,048 faces, 96 controls and two subjects, caching
reduced the median Current time from 1,474 to 1,248 ms and Varifold from
2,008 to 1,724 ms. For the smallest single-subject CPU Current case,
the overhead instead increased the median from 11.64 to 12.34 ms.

## Verification of the final arithmetic

The regression source snapshot was `9b1f86b`. The two operating environments
ran all 543 test modules. Windows passed 6,634 tests with 14 conditional
skips. Ubuntu under WSL passed 6,619 with 29 conditional skips. The native
CPU and CUDA check passed 170 tests. The two Qt-free checks also passed.
The union of JUnit class names and test names contained 6,682 distinct
cases. Each case passed in at least one of the tested environments.

In the additional near-identity validation, the direct binary128 reference
used the stored vertices, normals recomputed from those vertices, and
separate all-pair products. The new scalar reduction gave strictly positive
results for all 32 nonidentical controls on each backend. Maximum relative
error was below 1.01e-8 against a prespecified 1e-5. Identical inputs gave
zero. Across 15,552 coordinate derivatives per backend, absolute discrepancies
against independently differentiated extended-precision sums were below
5.58e-16 for CPU and 2.95e-16 for CUDA. The scalar correction runs on the
host. CUDA products and their first derivatives were exercised separately.
The original absolute tests still apply outside these closely paired cases.

The extra CPU work for these 320-face, nearly coincident controls raised
median time with gradients from 4.12 to 12.01 ms for Current and 7.01 to
14.43 ms for Varifold. Peak RSS stayed within 383 to 385 MiB when rounded
to whole MiB. This check used separate processes in both orders under
concurrent load. The earlier speed table isolates target caching and dense
derivatives before the near-identity correction. The stable branch still
evaluates all pairs, with bounded tile memory and quadratic worst-case time.

All 36 interruption processes, the ten end-to-end runs, the independent
calibration screen, the individual fit comparisons, and the longer CPU atlas
and budget controls were repeated on the final numerical profile. None of
the original 31-step search decisions changed in any of the four paired
conditions. The synthetic validation does not establish a universal fit
budget or a stable grid for biological data.

Both paired CUDA atlas controls also first passed the two windows at
iteration 925. At this check Current had a cohort change over 400 steps of
0.999940860973% on CPU and 0.999940861006% on CUDA. For Varifold the values
were 0.985460004124% and 0.985460004128%. Across both metrics, the largest
absolute discrepancy between observed CPU and CUDA distance matrices was
below 2.35e-13. Terminal reconstructed coordinates differed by less than
6.16e-13. These results cover the two particular fields and hardware used.
