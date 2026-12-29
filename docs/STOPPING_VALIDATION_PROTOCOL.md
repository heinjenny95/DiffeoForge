# Independent stopping and snapshots • prospective protocol 1

Registered before running the comparisons on the Phase 11.5 branch. The anchor
is ba2304f8359177e26545db1fdbd4d11bccb569ad, whose executable tree matches
9b1f86b13cf798793af13d22f892ab41064cc435. Keep its artifacts read-only.
Use only synthetic surfaces. Do not tune a threshold to reproduce a reported
iteration. Do not relax these requirements in response to results.

## Comparisons

* Reconstruct the historical relative-change crossings from accepted gains
  and check against retained objectives. Label any reconstruction uncertainty.
  Verify the expression, timing and defaults in the installed 4.3.0 source.
* Use the Phase 11 paired four-specimen direct atlas, Current and Varifold,
  with the same template, data, integration, arithmetic, smoothing and initial
  step. Assess CPU and CUDA separately with one host math thread. Test joint
  origin after individual initialization separately. No paired CPU vs GPU
  identity requirement.
* A uses the frozen tree or its verified retained output. B uses the new tree
  with passive tracking off, stopped independently. C tracks all criteria,
  running past earlier stops by a fixed budget where feasible. Compare A to B
  at a common supported stop (use fixed accepted counts for rules absent in A).
  Compare B finals to C first hits, including off-cadence hits and the joint
  origin. Exercise the standard gradient rule on an exactly stationary control
  if unreached on the nontrivial cases, plus a nonzero custom crossing. A cap,
  failed search or unresolved step does not demonstrate convergence.
* Record all accepted gains, trials, scales and rejected probes available in
  the native traces, and compare retained parameter blocks, gradients, steps,
  objective components and observations. Compare direct runs with separate
  continuations and interrupted runs. Exercise the directed policy transitions,
  multiple hits, transient and absent hits, cancelled and killed writers,
  corruption, missing and conflicting files, repeated analysis, legacy reads
  and recovery. No invented measurements or duplicated qualifying states.
* Compare lazily regenerated geometry, reconstructions, PCA, distances,
  neighbours, pointwise and aggregated QC and analysis exports to those from
  direct termination. Reject partial or stale results and inherited review
  decisions. Run the full host suites on Windows and Ubuntu and the pinned
  native numerical tests.

## Decision and numerical acceptance

* Exact discrete decisions, first eligible accepted indices, true terminal
  reasons, nearest-neighbour sets (including ties), labels and measurement
  availability. At binary64 boundaries use the specified operation order.
  Test below, equal and above, zero and nonfinite inputs. Deformetrica compares
  absolute differences strictly by multiplication. The Phase 11 gradient uses
  max over scalar coordinates of abs(g) times max(1, abs(x)), inclusive at
  tolerance times max(1, abs(F − F0)). Evaluate independently from raw data.
* Recompute Gaussian pair distances directly from momentum differences in
  each saved basis. Independently evaluate upper-triangle and per-row relative
  Euclidean norms at lags 200 and 400 every 25 accepted steps. Both strict
  limits (1 and 2 percent) must hold for both windows. Zero baseline norms
  are unavailable. For independent reductions require absolute differences at
  most 1e-10 times max(1, absolute reference), including percentage points.
  This allows reordered kernel contractions over the 36-control synthetic
  basis and subtraction in the diagnostic ratios. Decisions must still agree.
* In the same deterministic environment require identical binary64 values
  for native trajectories and serialized numeric states. Compare arrays by
  shape, dtype and bytes. Compare deterministic scientific files by bytes
  wherever possible. Separate serialization, paths, timestamps, identifiers,
  checksums of containers and policy metadata from scientific content.
  For independently re-evaluated derived quantities allow 1e-10 times
  max(1, absolute reference) for changes of reduction order, with exact
  comparisons reported first. Require identical reconstructed coordinates
  when using the same native writer. For PCA align signs. Group eigenvalues
  within 1e-10 times max(1, spectral radius), compare invariant score Gram
  matrices for tied groups at the same scaled tolerance and exclude arbitrary
  null directions. Report discrepancies and conditioning explicitly.
* No tolerance for a silently missing, overwritten, misattributed or
  scientifically different first hit. A technical failure must be visible.
  Report incomplete comparisons separately. Never infer equivalence outside
  the tested profile, hardware, cohort or reached portion of the trajectory.

## Resource observations

Pair equal-length enabled and disabled runs on each device. Record total
elapsed time, accepted iterations, time inside the optimizer, observer and
writes, individual snapshot costs, analysis cost, host high-water usage,
available device-memory observations and file bytes. Report raw paired
deltas, sampling granularity and competing load. Timing and allocation
differences are observations, without a post hoc pass threshold. Keep
short-run initialization and final reporting distinct from steady-state cost.
