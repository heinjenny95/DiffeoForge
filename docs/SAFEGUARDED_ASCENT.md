# GradientAscent production qualification

## Full-resolution surface products

New `surface-f64-v1` runs default to `full-blocks-v2` in
`runtime.surface_reduction`. The bound on each side of a product is
512 triangles on Torch or 262,144 on KeOps. Torch builds small dense
tiles. KeOps streams each block without a dense pair matrix. Both
evaluate all triangle pairs, including off-diagonal self interactions,
for Current and Varifold. Fixed target descriptors can also be constructed
in batches. The fixed target norm remains tied to the input arrays.

Version 2 computes Gaussian weights on CPU from coordinate differences
before squaring, including for a single tile. This avoids cancellation
from subtracting large squared coordinates. It cannot restore precision
already lost in the input coordinates. Near zero, the adapter can pair
exactly matching triangle centres stored in different orders. An unresolved
negative squared discrepancy stops the calculation. Prepared runs with
`full-blocks-v1` or no recorded reduction retain their original code.

The first-order adapter accumulates derivatives during the forward pass
and releases intermediate graphs between blocks. For a self product it
differentiates the left argument against a detached copy, then doubles
the derivative by symmetry. Changing the order of summation can affect
roundoff and optimizer decisions. The implementation hash binds the
adapter and block sizes. Keep any existing run on its recorded method.
Full geometry, derivatives and deformation histories still need storage.
Direct evaluation remains quadratic for a self product.

For separate grid qualification only, `reference_grid_guard` checks both
surfaces before projection. More than 20 million triangles on either side,
coordinates outside the scaled domain or a conservative combined extent
above 16 million grid sites route the pair to the full direct product.
Very small grid discrepancies (at most 10⁻⁹ of the grid target norm)
also require direct evaluation. Keep target norms separate, record the
route and reason, and propagate invalid results and device failures.
Changing the kernel width invalidates the fixed target. Both routes
require a positive finite Varifold target norm and a nonnegative finite
squared discrepancy.
CPU checks cover full direct products, analytical backward assembly and
routing. Verify native CUDA, memory use and stability trajectories in
isolation before deploying a new solver profile.

## GPU transport in the pilot and atlas initialization

For a new guided Current/Varifold pair on one specimen, the candidate
records `pilot_transport = keops-heun-2d-v1` before its configuration is
sealed. This requires the single-process Float64 KeOps path with RK2,
fixed template and controls, zero initial momenta and gradient ascent.
The marker participates in the generated adapter and optimizer signature.
Earlier candidates keep their original code on retry and resume.

The two velocities in each Heun interval use the two-dimensional KeOps
grid for 4,096 to 32,768 template vertices and 32 to 512 control points.
This distributes the long sums over vertices in the reverse pass. All
vertices participate. The shooting equations, attachment, line search,
acceptance tests and iteration budget are unchanged. Other shapes use
the native convolution. CUDA failures propagate to the caller.

Other eligible guided fits and shared-model transfers record
`keops-heun-2d-single-v1`. A serial joint pilot records
`keops-heun-2d-joint-v1` and checks the ordered pilot subjects against
the staged inputs. Warm starts must match the initial momenta to the
same subjects. Regional corrections and guarded L-BFGS retain their
existing implementations.

For eligible new handoffs that preserve pilot momenta, the initialization
plan records `keops-heun-2d-initializer-v1` and the source digest. Only
the remaining individual fits use this schedule. Each gets a private
copy of the flow. The shared atlas keeps its own grouped integration.
Direct joint starts skip the individual fits. Retries and restarts keep
the recorded choice, including the absence of a marker on older runs.

For qualification, compare
the accepted steps, reconstruction, controls, momenta and residuals on
the same hardware. Check that the restored gradient and next step agree
with an uninterrupted reference. Record device and preview settings
alongside the timing. A match on one device does not establish bitwise
reproducibility on another.

## Joint CUDA integration

New version 3 production atlases on CUDA use `loss-screened-ranges-v1`.
The proposals, loss screen and acceptance checks use the same code as
`loss-screened-proposals-v1`. Each subject retains all of its own Gaussian
interactions and none from other subjects. The native midpoint shooting
and corrected Heun flow integrate the subjects together using disjoint
KeOps ranges in both reduction directions. The original per-subject
function still computes attachment, regularity and preview capture.
The statistical model, precision, surface resolution, number of time
points and stopping thresholds remain unchanged.

The pinned KeOps 1.4.1 kernel path requires a single process, CPU-resident
Float64 tensors and both RK2 flags. It covers 2–32 subjects with at most
65,536 stacked controls, 500,000 stacked vertices and 16 million stacked
trajectory rows counting template, controls and momenta at all time points.
Other inputs use the serial path. A failure during a grouped evaluation
propagates to the caller. The native update method is restored even on
failure. The numerical identity includes the grouped implementation.
Summation order can change low bits of the accumulated gradients.
No previously prepared atlas switches paths on restart.

### Separating cost per evaluation from progress per step

The optional version 3 joint profile `optimization.line_search_profile:
block-lbfgs-v1` is for qualification. It uses the same CUDA grouping where
eligible. It replaces the fixed relative scaling of the template,
controls and momenta with independent positive secant estimates and a
limited-memory inverse-Hessian product. Curvature uses the old raw
gradient minus the new raw gradient because the objective is maximized.
Only accepted updates enter the history. The Sobolev operator applies to
the initial inverse-Hessian product. The search tests the raw derivative
along the resulting direction and retains the strong Wolfe safeguards.
This changes the trajectory, even with identical meshes and stop rules.

The checkpoint carries up to ten pairs within 64 MiB. If a pair cannot
fit, the search uses adaptive block scaling alone. Native restoration
and numeric snapshot inspection check pair counts, shapes, finiteness
and positive curvature. Missing or incompatible histories invalidate
the state. Do not inject a new optimizer into an existing checkpoint.

For comparison, prepare separate runs from one immutable handoff. Compare
the screened search with and without grouping before changing the search
direction. Record accepted trial indices, full objectives, gradients,
surfaces and distance matrices. Check both the 200- and 400-step windows
at the same accepted iteration. A short timing measurement or better
average surface error cannot establish comparable stable morphospaces.

Keep experimental grid approximations to the surface attachment separate
from this comparison. A CPU check of projected values and gradients on
small patches tests the projection arithmetic. It cannot establish the
accuracy of the compiled GPU kernels or the final full-cohort trajectory.
Verify both independently before using such results for inference.

## Acceptance criteria fixed before comparison

The candidate is `safeguarded-ascent-v1` on the production Float64 profile.
Keep the configured budgets, initial rates and two selectable tolerance values.
Compare against first-positive ascent, simple Armijo backtracking and an
analytic quadratic optimum. Use only synthetic inputs.

1. For a finite, nonstationary concave quadratic with optimum along the
   proposed ray, require the gain to be positive, above roundoff, at least
   10% of the linear prediction, and at least 75% of the exact possible
   ray gain. The accepted directional derivative must have absolute value
   at most half the initial one. Check near-double and grossly oversized
   initial lengths as well as very short ones, on quadratics with known
   scales. Allow 1e-10 relative slack for the independent quadratic check.
2. On the synthetic Current RK2 global 30-point crossing from the earlier
   study, reuse the state, direction and rates before update 13. Reject
   the first tiny positive crossing. Recover at least 95% of the measured
   half-step improvement, independently confirm a positive gain on the
   continuous DOP853 flow, and do not claim stationarity at either endpoint.
3. On all accepted trials require finite Float64 parameters, objective
   terms, raw gradients, positive rates and a resolvable objective gain.
   Treat a candidate as unresolved below 64 machine epsilons times the
   maximum of one and the absolute old and new objective terms and totals.
   This conservative floor addresses last-bit cancellation in two objective
   terms. The additional surface control below also protects the differences
   within each attachment. Neither guard bounds the integration error.
   Corrupt initial states and invalid arithmetic must not masquerade as
   convergence. Test nonfinite candidates, invalid gradients, a flat
   rounded objective, bounded exhaustion and stationarity separately.
4. For optimizer-tolerance runs, check directly that
   `max_i abs(g_i) max(1, abs(x_i)) <= tolerance max(1, abs(F - F_origin))`
   for the raw derivative of each free parameter. Exercise both 1e-4 and
   1e-6 including exact equality. Never infer this from a small gain.
   Quality and fixed-iteration modes must ignore this threshold.
5. Native CPU Current and Varifold checks require increasing accepted
   objectives and an exact split-versus-uninterrupted match of accepted
   parameters, terms, raw gradient, rates, reference and stop classification
   on a fixed deterministic execution path. Check the actual guarded
   native installation as well as profile isolation for old configurations.
   A failed predeclared check is a finding, not grounds for widening a bound.

## Method and interpretation

### Additional prespecified cancellation control

The small four-subject approach to the common template exposed a limit of
the initial two-term rule. At a deformation scale of 2⁻²², Current accepted
a total of +8.61e-14 inside the raw surface roundoff envelope. A positive
total has no physical interpretation in this model. Retain the original
acceptance conditions and test an additional scale for cancellation within
each distance. Let T be the sum of fixed target squared norms divided by
their variances. Let D be the larger absolute attachment before and after a
trial. Include (2 sqrt(T) + sqrt(D))² in the maximum multiplied by 64 eps.
This follows from the triangle inequality in the weighted direct sum of
the surface spaces. The source norm is bounded by sqrt(T) + sqrt(D).
The absolute sizes of all three product contributions therefore sum to at
most (2 sqrt(T) + sqrt(D))² by Cauchy–Schwarz. This is a conservative scale
for a roundoff guard, not a forward-error theorem for a kernel library.

On the central synthetic control in [the production protocol](PRODUCTION_NUMERICS.md),
attenuate each displacement by 2⁻¹⁶ and 2⁻²² at tolerances 1e-4 and 1e-6,
respectively. Require no accepted gain below the extended floor and no
positive accepted objective. If the slope condition is met entirely inside
the resolution band, require a numerical stop unless a reliable proposal
is found. Recheck the larger crossing, ordinary recovery decisions, and
the unattenuated trajectories. An unchanged budget may now end earlier.
Keep the raw gradient and the first-order threshold unchanged.

At 2⁻²², independent 128-bit face sums gave a final Current objective
of −8.63e-14 for the former positive result. The revised search stopped
before accepting any step for either metric. At 2⁻¹⁶, both methods stopped
after four reliable steps. The fifth gains of 5.17e-11 and 4.15e-11 had
passed the old guard. The new, deliberately conservative threshold prevents
claiming resolution even when a small improvement may be real. All four
controls reported numerical stagnation. A negative raw squared discrepancy
inside its allowed rounding interval is never silently set to zero.

### Direction and acceptance

The protected production adapter verifies the pinned native GradientAscent
entry point before installing its update. The objective remains the native
attachment plus regularity with the production arithmetic and time grid.
Collect the raw Euclidean derivative `g` before smoothing. For a free template
with Sobolev smoothing, use the configured Gaussian convolution `K(x,x)g`
only to construct the search direction. This operation is linear at a fixed
state and can be applied once to the summed derivative. Control-point and
momentum directions use their own raw derivatives. Fixed blocks are omitted.

Initialize the per-block rates as in the pinned implementation, using those
directions. Call the concatenated rate-scaled direction `d`. For
`phi(a) = F(x + a d)` the true initial derivative is `s = g^T d`.
Using a squared norm of the smoothed direction in its place would change
the derivative. Require `s > 0` and a finite positive trial length `a`.

**Acceptance.** Use the strong Wolfe conditions for maximization,

```text
phi(a) - phi(0) >= 0.1 a s
abs(phi'(a))    <= 0.5 s
```

Sum the two new and two negated original terms with `math.fsum` to avoid
an extra loss of significance when the two changes nearly cancel. Require
the gain to exceed the extended floor and the recorded total to
increase while remaining nonpositive. Reject inadmissible proposals and nonfinite gradients before
installing any state. A backend failure such as a device error propagates.

The first inequality is Armijo sufficient increase. On a concave quadratic
`phi(a) = phi(0) + s a - b a²/2` with `s,b > 0`, a positive step can
approach `2s/b` and deliver arbitrarily little progress. Armijo alone
permits arbitrarily short steps. The slope test puts `a/(s/b)` between
0.5 and 1.5, where the fraction of possible gain is
`1 - (1 - a/(s/b))² >= 0.75`. For a general nonconvex objective this
bound need not hold. The method does not promise a global maximum or
continuous-time accuracy.

**Search and work.** The original profile starts at `a=1`. A resolved sufficient increase with
a still-large positive slope moves the lower bracket up. A change below
resolution with an equally small prediction can also trigger expansion.
Use a slope secant to extrapolate by a factor in [2, 1024], or 16 for a
nondecreasing slope. With a bracket, interpolate a zero of the slope away
from its endpoints by at least 1/64 of the interval. Use a midpoint for a
finite upper endpoint without a negative slope and an eighth of the interval
for an invalid endpoint. Respect the configured trial limit. The original
and bounded profiles compute the objective and derivative together. This
avoids another backward pass at the accepted point but pays for derivatives
on rejected trials. The
new search evaluates a single ray. The historical method could evaluate a
joint proposal and several block variants in each round.

**Bounded proposals in v303.** In v303 fresh production joint atlases with a
version 3 stop policy recorded `optimization.line_search_profile = bounded-proposals-v1`
in the effective configuration. The step rates inherited from the preceding
accepted update can propose excessive motion when a block's gradient grows.
The nonpositive objective leaves at most `-F` available gain. If the unit
trial would require `0.1 s > -F` at a negative objective, start instead at
`a = 0.1 (-F) / s`. This is a starting guess. The search can still expand.

When a finite upper bracket endpoint has no larger value than the lower one,
a derivative close to zero at the upper end can keep the slope secant near
that losing endpoint. Fit a quadratic using both values and the positive lower
slope `d`. For interval width `w` and loss `L = F(lo) - F(hi)`, its maximizer
lies at fraction `0.5 / (1 + (L / w) / d)` of the interval. Clip from below
at 1/64. This contracts by at least half. Both proposal changes leave the
acceptance tests above and the trial budget intact. Exhaustion remains a
technical stop. The implementation and optimizer signatures bind these rules.
Old configurations without the marker retain the original search on replay
and resume. A new prepared atlas can follow a different trajectory.

**Screening losses after v303.** Newly prepared production joint atlases
with a version 3 stopping policy default to `loss-screened-proposals-v1`.
An explicit bounded profile stays bounded. Pilot fits and old checkpoints
keep their existing solver. No step length is inferred from earlier iterations.

The screen runs at the boundary between the forward and backward passes of
the single-process deterministic atlas. The forward pass still builds the
gradient graph, including the same dense CUDA products on the GPU route.
The screen requires a complete, finite, strictly lower objective, nonpositive
old and new components, and a negative gain larger in magnitude than 16 times
the resolution floor computed with the full new cost as a conservative bound
on the attachment magnitude. All uncertain cases use the usual gradient.

Such a loss fails the sufficient increase test and cannot supply a lower
endpoint. The bounded solver interpolates using the two values and the
lower slope alone. The solver can therefore discard the gradient graph
before backpropagation for this proposal. A separate marker distinguishes
the omitted derivative from an invalid trial. No such trial may become
an accepted point. An unexpected need for its upper derivative stops the
search with an error. Every attempt counts against the same budget.
Accepted states still carry the full derivative, rates and stopping evidence.
An error exclusive to the skipped backward pass at a discarded point
would no longer be observed. Validate device-specific timing and numerical
agreement separately before packaging.

After acceptance multiply each rate by the accepted length and, for a
positive endpoint slope, by the configured expansion factor 1.5. Rates
remain specific to each free block. No curvature pairs or consecutive
progress counters are needed. Rejected proposals restore the accepted
model and do not increment its iteration. Compact checkpoints hold
parameters, raw gradient, rates, accepted terms, original reference and
profile-bound model signature. Restored states recheck the first-order
condition before proceeding, including after a tolerance change.

**Stopping.** The scaled raw gradient is a componentwise first-order test.
It bounds the absolute first-order response to a relative perturbation
of each individual coordinate, with unit floors near zero and normalization
by the accumulated objective gain. Coordinate units and model scaling still
matter. A first-order stop cannot distinguish a saddle from a maximum or
certify any particular registration accuracy. The unchanged historical
token `native_tolerance` identifies an optimizer tolerance stop in the atlas
report. In a version 3 joint policy, read the explicit terminal criterion
to distinguish the gradient and relative-gain tests. See
[independent stopping rules](INDEPENDENT_STOPPING.md). The acceptance
protocol above describes the original Phase 11 solver qualification.

An exactly zero raw derivative in a version 3 joint run without a satisfied
primary rule produces `exact_stationarity`. No iteration is synthesized.

A zero directional slope without an enabled tolerance stop, or no
resolvable change in the finite trials, produces `numerical_stagnation`.
This also applies if a curvature-qualified trial has both absolute gain and
required Armijo gain within the floor and no reliable step can be found.
Resolved trials that fail acceptance produce `line_search_exhausted`.
An invalid starting derivative, a downhill direction or no finite trial
causes numerical failure. The accepted-iteration cap remains distinct.
Quality and iteration-target runs still respect technical stops.
Historical configurations retain their original solver and decision rule.

## Synthetic comparison

For `F(x) = -(1-x)²/2` starting at zero, entries show gain divided by
the exact ray optimum gain, with trial count in parentheses. Both
backtracking baselines halve the rejected length up to ten trials.
Armijo here uses a conventional small coefficient of 1e-4. These counts
measure proposals, not elapsed time.

| First proposed x | First positive | Armijo only | Production strong Wolfe |
| ---: | ---: | ---: | ---: |
| 1e-12 | 2e-12 (1) | 2e-12 (1) | 1 (5) |
| 0.125 | 0.234375 (1) | 0.234375 (1) | 1 (2) |
| 0.5 | 0.75 (1) | 0.75 (1) | 0.75 (1) |
| 1 | 1 (1) | 1 (1) | 1 (1) |
| 1.5 | 0.75 (1) | 0.75 (1) | 0.75 (1) |
| 1.99 | 0.0199 (1) | 0.0199 (1) | 1 (2) |
| 1.99999999 | 2e-8 (1) | 1 (2) | 1 (2) |
| 1e6 | exhausted (10) | exhausted (10) | 1 (5) |

At the archived synthetic 30-point Current crossing, the original
proposal gained 2.524e-9 and the half length gained 4.96914980e-5.
The safeguarded CPU update gained 4.96914979e-5 (99.99999974% of the
half-length gain). Independent continuous DOP853 integration gave
+4.9630584e-5. A separately implemented discrete adjoint agreed at the
predecessor to 1.61e-13 maximum absolute raw derivative error. The new
objective at the selected point agreed to 3.34e-14. Neither the old nor
the selected endpoint met the first-order tolerance. This tests that
specific failure mechanism, independent of global fit quality.

The public regression cases are in `tests/test_reference_gradient_search.py`
and `tests/test_reference_morphospace_native.py`. They exercise exact
quadratics, invalid proposals, checkpoint restoration, independent stop
modes and a long trajectory interrupted between measurement points.

## Native interruption and decision checks

The synthetic four-subject check used 162 vertices and 320 triangles per
surface, 96 control points, one host thread, six corrected RK2 time points,
Sobolev smoothing, scaled initial rate 0.01, ten search trials, tolerance
1e-6 and 31 accepted steps. Checkpoints were due every five accepted steps
and morphospace observations every 25. For each of Current and Varifold on
CPU/Torch and CUDA/KeOps, run one uninterrupted process and four pairs of
prefix and successor processes. Each process had a separate output directory.
Use the protected adapter, verified history and field staging routines, and
the real native estimator and export path.

| Event | Last complete checkpoint reused | Additional accepted observation |
| --- | ---: | --- |
| Regular stage ending at 26 | 26 | 26 |
| SIGINT in the first derivative trial after 26 | 26 | 26 |
| SIGKILL during that trial | 25 | None |
| Immediate exit after fsync before replacing checkpoint 30 | 25 | None |

All 16 restarts reproduced the corresponding uninterrupted state exactly
within each execution profile. Checks included all accepted parameters,
raw gradients, block rates, objective terms and origin, implementation and
model identity, and every completed search's trial sequence. Each resumed
run retained the field and distance arrays at 0 and 25 and reproduced the
terminal arrays at 31. The extra observation at 26 was retained where
available. Whole checkpoint files can differ due to metadata. The test
counted 36 native processes in the final matrix. It exercises native
recovery separately from GUI and supervisor lifecycle checks.

Against the pre-fusion CUDA implementation and against CPU, dense CUDA
accepted the same trial index at every step and reached the same iteration
limit. The table gives maximum absolute differences over the stored
objective sequence and final parameter blocks. These cross-implementation
comparisons are descriptive.

| Comparison | Trials over 31 steps | Objective | Final parameters |
| --- | ---: | ---: | ---: |
| Current, CUDA before and after fusion | 51 | 1.79e-13 | 4.45e-16 |
| Varifold, CUDA before and after fusion | 60 | 1.23e-13 | 8.89e-16 |
| Current, CPU and dense CUDA | 51 | 3.13e-13 | 1.17e-13 |
| Varifold, CPU and dense CUDA | 60 | 1.62e-13 | 3.94e-14 |

A separate CPU singleton check compared standalone pilot optimization with
the fixed-template, fixed-control individual initialization branch. Both
methods, both tolerance presets and Euler and RK2 were tested on identical
and deformed surfaces. All 16 pairs agreed in accepted objective history,
final momentum bytes and maximum raw derivative. Identical surfaces with
zero momentum stopped at the initial state, with maximum derivative below
7.47e-14. Nontrivial cases improved at all three tested steps. Neither
branch changed the frozen parameters. These bounded synthetic checks do
not establish the integration grid, stopping tolerance or anatomical
suitability for a biological dataset.
