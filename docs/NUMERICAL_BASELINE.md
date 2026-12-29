# CPU Current reference experiments

These are historical controls. Newly initialized reference projects use
[production numerics](PRODUCTION_NUMERICS.md). Prepare a separate historical
experiment configuration to replay these controls. Combining the experiment
and production markers in the same configuration is invalid.

Use `current-cpu-baseline-v1` to replay a known synthetic joint atlas
from its original inputs. The profile keeps Deformetrica 4.3.0's Float32
arithmetic and historical Euler or RK2 behavior. Passing these checks
establishes reproducibility of the baseline. Numerical qualification and
visual review remain separate.

## Opt in for a new run

Add the following fields to the existing `runtime` section of a **new**
atlas configuration. Replace the illustrative objective with the exact
initial log likelihood from an independent evaluation of the same starting
parameters, subject order, model and time grid. A rounded log entry is
insufficient.

```yaml
numerical_profile:
  version: current-cpu-baseline-v1
  initial_log_likelihood: -1.125
```

Use CPU Torch, Float32, one thread and one process with Current attachment.
Use joint GradientAscent, unfrozen template and control points, 100 iterations,
ten search rounds and a convergence tolerance of 0.0001. Keep the compact
final export schedule. The profile requires a verifiable launcher and the
pinned CPU package versions and Python sources in
`reference_numerical_profile.py`. Use an absolute executable for native
launch. A successful package probe alone cannot establish compatibility.

The regular preparation plan and prepared run include the same
`engine/numerical-profile.json`. This protected file identifies the solver,
time grid, precision, seed, optimizer settings, reference objective, ordered
inputs, initialization files when used, configuration and engine assets.
Check the plan and the source identities against the experiment before
launch. The run verifies the backend source digest before launch and
again inside the estimator. The first native evaluation must match the
declared value exactly before the optimizer can propose a step. Success
also requires an inventory entry for `output/numerical-start.json` binding
that value to the contract.

Use a separate directory for each replay. An interrupted or failed
experiment must restart from its original inputs. This profile does not
permit checkpoint continuation, promotion or downstream Shooting. The
first evaluation of a resumed estimator could otherwise silently reset
the reference for convergence. Runs without an explicit declaration
retain their original preparation and resume behavior.

## Float64 Current experiment

For a separate CPU precision trial, use the same joint setup and budget
with the following runtime fields. Replace the example value with the
exact first objective for this precision and these inputs. The Float32
start belongs to the historical profile.

```yaml
precision: float64
numerical_profile:
  version: current-cpu-f64-v1
  initial_log_likelihood: -1.125
```

The template and every subject must declare `POINTS <count> double`.
VTK can round ASCII coordinates during parsing even if the solver later
requests double tensors. Preserve the originals. If needed, export separate
double files from the original full-precision coordinates and record their
hashes. Promoting values that already lost digits cannot recover them.

The protected contract records the run-local adapter hash. In the verified
estimator process the adapter rebuilds both sets of centers and oriented
area normals from the coordinates at every evaluation. Recomputing the
target self-product costs one extra kernel evaluation per surface and
avoids stale values after changes to geometry, precision or kernel width.
The source remains connected to autograd.

For each subject the log likelihood includes the negative Current squared
distance divided by the noise variance and the negative initial momentum
energy `pᵀ K(q,q) p`. Both terms and their sums use Float64. The adapter
checks raw gradients and the gradients returned to the optimizer, including
any configured Sobolev smoothing. A nonfinite result aborts the experiment.
GradientAscent still requires strictly positive improvement and compares
the latest change against the change since the verified first evaluation.
Euler and the historical RK2 final interval are unchanged. This experiment
has the same fresh-run and downstream restrictions as the baseline.

## Corrected RK2 endpoint

Select one of these versions for a new RK2 experiment. Use the same
budget and exact start check as above. Set `model.deformation.use_rk2`
to `true` with at least two timepoints.

| Version | Runtime precision | Current arithmetic | Landmark transport |
|---|---|---|---|
| `current-cpu-baseline-v1` | `float32` | Historical | Historical Euler or RK2 |
| `current-cpu-f64-v1` | `float64` | Float64 | Historical Euler or RK2 |
| `current-cpu-rk2-v1` | `float32` | Historical | Corrected RK2 |
| `current-cpu-f64-rk2-v1` | `float64` | Float64 | Corrected RK2 |

Shooting already stores the control points and momenta at every grid
time, including the endpoint. The historical landmark flow advances the
last field once more to `1 + dt`. The two corrected profiles evaluate
the second Heun velocity at the predicted position using the stored
field at the end of each interval. Shooting itself stays unchanged.
The corrected profiles require a fresh initial objective even when the
inputs match an older trial.

The combined profile also writes the template, flow meshes and
reconstructions with a `double` VTK point declaration and 17 significant
digits. The native VTK reader can then recover the stored Float64 points
exactly. Historical trials retain their original file formats.

The experiment contract binds the transport adapter by SHA-256. The
run-local interpreter uses it for the objective, gradients, repeated
shooting of the same parameters and final flow export. The fresh-run
restriction also applies to recovery from a checkpoint and independent
downstream Shooting. A field from an experimental run cannot be replayed
through a historical solver by selecting a different configuration.
Compare fixed-state endpoints separately from optimization results.
Agreement with the discrete equations still permits time discretization
error relative to a continuous solution.

## Diagnose a grid-sensitive GradientAscent step

Use `analysis.reference_grid_sensitivity.compare_step` with the original
initial state, the actual predecessor and one proposed state. Pass a pure
log-likelihood evaluator taking a state and a timepoint count. Keep the
input meshes, model, solver, precision and parameter arrays fixed. Supply
unrounded values, including the initial value on each grid. Printed native
history can omit the last accepted step and cannot supply those values.

The diagnostic uses n, 2n−1 and 4n−3 timepoints. It rejects a nonpositive
gain. A strictly positive gain triggers the tolerance stop only when it is
strictly smaller than the configured tolerance times the absolute difference
between the proposed and initial objectives. Equality means continue.
The synthetic controls cover a reversal of the gain and a change of decision
only on the third grid. Agreement on a few grids cannot certify convergence.
The diagnostic never changes the native decision, budget or pilot criteria.

## Read qualification evidence

Independent qualification receipts in version 2 record the checkpoint's
optimizer stop signal. Only an explicit native tolerance confirms the
optimizer check. A limit, exhausted line search, requested review and
unknown stop have distinct explanations. Verification preserves the exact
failure text of version 1 receipts. The current assessment derives the
stop explanation from the bound checkpoint metrics even for those receipts.
Fixed-state integration, agreement between separate fits and visual review
remain independent requirements in their respective protocols.

## Regression controls

Run the public synthetic tests with the ordinary development environment.

```sh
python -m pytest -q tests/test_reference_numerical_profile.py tests/test_numerical_reference_cases.py tests/test_reference_current_precision.py tests/test_reference_current_gradients.py
python -m pytest -q tests/test_reference_rk2.py tests/test_reference_rk2_profile.py
```

Set `DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON` to the absolute path of the
tested CPU backend's Python interpreter for additional subprocess tests.
The small triangle isolates Current cancellation and the translation
derivative. The co-moving point isolates the historical last RK2 interval
on five grids. Corrected transport also covers a single interval, zero
momenta and a multi-control field. The analytical solution and observed legacy outputs are
separate assertions. The two-subject control compares unsmoothed gradients
with independent complex-step derivatives and central differences for
Euler and both RK2 variants. Native checks also exercise precision changes, in-place
geometry edits, orientation, multiple variances and optimizer boundaries.
Keep larger validation inputs, reference
vectors, checkpoints and run logs in private storage.
