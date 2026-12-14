# Fixed coordinates for protected regional optimization

New protected single-form objectives prepare a fixed positive-definite coordinate
map from their explicit controls, movement width, focus scale and dense fixed
points. The native coefficients are `x = x0 + B z`; native objective/gradient
values are evaluated at `x`, and the chain-rule gradient is `B.T g`. Native
L-BFGS-B, likelihood equations and physical accepted states remain in use. This
addresses stiff mixed local-fit/preservation scales that can make useful steps
very small. It does not guarantee a fit or a speedup on a new anatomy.

The matrix and control identities are hash-bound, staged with the engine and
recorded in its guard policy. Nonfinite, nonsymmetric or non-positive matrices,
unknown preimported optimizer aliases and changed controls fail closed. Cold and
warm native imports are supported through their exact known aliases. The finite
accepted-state guard still sees the physical objective, gradient, parameters and
callbacks. Final physical gradients are returned from the exact native cache.

The transformed gradient stopping threshold is conservatively scaled by
`lambda_min(B) / sqrt(3N)`. Thus satisfying it cannot weaken the original native
physical infinity-gradient threshold. The original function-change tolerance,
iteration/review budgets and geometry/Retain approval bounds are unchanged.
Coordinate trajectories and stopping behavior can differ; this is not a claim of
identity with the previous unconditioned optimization path.

## Physical scale of the first comparison step

For new `stable-local-v2` adaptive fits, the number and spacing of control
points enter the initial step scale. Nearby controls can add their effects
even when the optimizer takes a unit step. Let K be the Gaussian Gram matrix
of the declared controls at the movement width. Let B be the fixed coordinate
map above, or the identity when there is no explicit fixed patch.

For a unit change in optimizer coordinates, the induced change in initial
velocity at any position has norm at most
`sqrt(lambda_max(B.T K B))`. The bound follows from the kernel norm of the
coefficient change and the unit diagonal of the Gaussian kernel. The pilot
uniformly scales B down where necessary so this bound does not exceed the
smaller of one quarter of the narrowest focus width and one eighth of the
movement width. These fractions are an engineering choice for the initial
scale. They do not measure anatomical error or bound a whole trajectory.
Later line searches can still choose other step lengths.

The resulting matrix stays fixed for the trial. Its hash, ordered controls,
native gradients, transformed stopping test and finite-state checks have the
same verification requirements as before. Same-objective successors reuse
the saved matrix. This leaves the native likelihood and protection weights
unchanged. It does not guarantee convergence.

## Original coordinate protocol

Automatic preparation is confined to newly prepared, frozen regional plans with
explicit fixed protection and the current material-selection contract. Ordinary
cohort staging clears the complete coordinate marker. Existing plans are not
upgraded by reading/rendering them. Numerical extensions preserve their existing
coordinate contract; legacy extensions retain their old coordinates. No saved
owner field or run is changed.

Verification: 55 targeted source cases pass, including seven new preparation,
positive-basis/identity, budget, legacy/successor, chain-rule/callback/physical
result and alias-rejection cases. Lint passes. New exact-source public native
CPU trials with a 20-iteration cold cap and a two-iteration warm cap returned zero,
preserved the strict fixed patch and exported finite guard-bound fields. The warm
seed differed from its saved guard vector only by about 1.2e-16 of native text
serialization roundoff. These controlled cases qualify the implementation, not
anatomical suitability or prospective speed. Installed runtime remains dev175
until verified delivery.
