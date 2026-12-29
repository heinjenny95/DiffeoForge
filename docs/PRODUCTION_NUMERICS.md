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
