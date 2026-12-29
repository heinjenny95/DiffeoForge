# GradientAscent production qualification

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
   terms. It is not a bound on integration or kernel quadrature error.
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
