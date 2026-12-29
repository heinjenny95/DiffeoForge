# CPU Current reference experiments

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

## Regression controls

Run the public synthetic tests with the ordinary development environment.

```sh
python -m pytest -q tests/test_reference_numerical_profile.py tests/test_numerical_reference_cases.py
```

Set `DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON` to the absolute path of the
tested CPU backend's Python interpreter for additional subprocess tests.
The small triangle isolates Current cancellation and the translation
derivative. The co-moving point isolates the historical last RK2 interval
on five grids. The analytical solution and observed legacy outputs are
separate assertions. A future corrected profile needs its own expectations
and a distinct identifier. Keep larger validation inputs, reference
vectors, checkpoints and run logs in private storage.
