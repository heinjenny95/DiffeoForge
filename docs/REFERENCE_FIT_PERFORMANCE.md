# Reference single-fit performance qualification

## Regional checks in dev284

Windows regional qualification can keep one supervised WSL process for
successive singleton Float64 RK2 evaluations with CUDA and KeOps. Each
request runs the original compute command with fresh model inputs and its
own output directory. A launcher or configuration change affecting that
command starts another process. Acknowledgements identify the request.
The host still verifies the inputs, grid and endpoint. Cancellation closes
the parent pipe. The process ends with the qualification.

Successive adaptive trials in one dispatch can reuse a matching fixed
surface prefix. Reuse requires the exact input and field identities, grid,
integration settings and verified artifact bytes. The child receives its
own copies and a reuse receipt. New material points and the candidate field
are evaluated separately. Returning to the reviewer ends this shared scope.

The checker also reuses immutable parsed surfaces after rereading and hashing
the file bytes. Split-edge membership is checked while reconstructing the
conforming children. The spatial and temporal limits, original material
lineage, whole-surface distances and intersection checks still apply.
Timing depends on the number of grids, field depth, mesh size and hardware.

## Automatic local residuals

The `local-residual-varifold-f64-v2` profile changes the optimization target
for [eligible automatic searches](BOUNDED_ADAPTIVE_CORRECTION.md#local-residual-in-dev273).
All objects follow the full-resolution flow. Only the regional attachments
enter the optimizer's weighted distance. The worker verifies object order,
weights, frozen source and plan identity, then records use of the local
objective. Native export still computes distances for every object.
Measure preparation, optimization, export and independent qualification
separately. A faster optimizer alone does not establish a faster review
or an anatomically adequate result.

The reduced live view is a display proxy. It does not replace scientific fitting
geometry. A local correction may still include the complete original-surface
attachment, a focus patch, preserved material and repeated deformation integration.
The actual prepared contract determines its time grid and effort; a generic recipe
does not describe every saved run.

Deformetrica 4.3's legacy `GpuMode.KERNEL` keeps model tensors on the CPU while
KeOps reductions can run on the GPU with host arrays. The model XML's
`kernel-device=cpu` therefore does not establish CPU-only computation. The native
target-self attachment norm and target triangle centres/normals are already
cached. After that first self term, complete source-self and source-target
reductions remain in every attachment evaluation. Avoiding a dense pair matrix
does not remove the underlying pair interactions.

## Offline measurements

### Adaptive CUDA Current

New iterative Current corrections on the reference CUDA/KeOps runtime seal
`fused-current-f64-v1` in the adaptive contract and generated worker. The
existing Varifold adapter also handles the local Varifold terms. Previously
prepared comparisons and continuations keep their recorded profiles.
The fixed target norm uses the native cache. The full surface, mark weights,
control grid, RK2 integration, iteration budget and QC remain in force.

For moving centres x with oriented area normals u and target centres y
with normals v, one reduction sums K v and K (u·v) (x−y), where
K = exp(−g‖x−y‖²). The first sum gives both the normal derivative and,
after a dot product with u, the scalar product. Multiply the second sum
by −2g for the centre derivative. The self term doubles both derivatives.
Torch propagates these derivatives through the triangles.

Large surfaces are traversed in spatial order. Only the traversal uses
quantized coordinates. Bounds use the actual binary64 triangle centres.
Pairs of boxes whose minimum g‖x−y‖² exceeds 81 are considered last.
The magnitude of the remaining normal sum per component is bounded by
exp(−80) sum |v|, with slack for rounding. The moment bound uses the
dot product of |u| with that bound times the largest possible coordinate
difference. Each component must have a bound below one eighth of machine
epsilon times its partial sum magnitude. Otherwise the worker recomputes
the entire row densely. This test preserves contributions that can affect
the rounded result in this summation order. A different summation order
can still change rounding and subsequent optimizer decisions.

For the Current profile on GPUs with at least 8 GiB, the existing two-
dimensional Gaussian flow reduction can use up to 160 MiB of estimated
scratch space. The same point and control count restrictions apply.
Other profiles retain the original limit.

Use `tools/probe_reference_varifold.py --current --large` for repeated
native comparisons of distances and gradients. The command needs the
qualified reference GPU environment and cached kernels, or the explicit
`--allow-compile` option. Timings for this operation exclude other parts
of an iteration, line searches, export and qualification.

### Adaptive CUDA Varifold

The `fused-varifold-f64-v1` worker targets guarded, first-order L-BFGS
with fixed template and controls. It keeps all triangles, the physical
objective, native RK2 integration, optimizer tolerances and QC. It does
not change the installed reference engine. CPU, Current, ordinary atlas
and previously prepared runs keep their existing code paths.

For centre x, unit normal u and area a on the moving surface, each target
triangle contributes a weight w = b exp(−g‖x−y‖²) and a dot product d = u·v.
One KeOps reduction returns the sums of w d², w d² (x−y) and w d v.
The first is the scalar contribution before multiplying by a. The three
sums give the derivatives with respect to a, x and u with factors 1, −2ga
and 2a. Both sides of the symmetric self term move, so its derivatives
count twice. Only the moving side of the cross term varies. The target norm
stays cached. Torch differentiates through triangle geometry and normalization.
This reduces nine full pair traversals to two per evaluation after warmup.

For large point sets and small control grids the Gaussian flow uses
KeOps GPU_2D. This spreads the reverse sums across blocks even when there
are few controls. The selector bounds temporary storage and excludes
large square attachments. Both paths use Float64 throughout. The result
is a separately identified evaluation order. Floating-point rounding can
change gradients and later optimizer choices. Never substitute a field
from one profile into the other's continuation or result cache.

Run `tools/probe_reference_varifold.py --large` in the qualified CUDA
environment. It checks which reductions executed, repeated values and
gradients, and paired wall times on synthetic inputs. On the tested GPU
the 32,768-face comparison took about 0.35 s versus 1.17 s, with identical
distances and a relative gradient difference below 2 × 10⁻¹⁴. Gaussian
outputs and gradients agreed byte for byte on both tested grids.
These are component measurements. A line search can evaluate several
fields per accepted update. Setup, first compilation, export and surface
checks add wall time. This test does not establish identical trajectories
or anatomical quality.

### Fixed target preparation

`tools/probe_reference_target_preparation.py` uses generated public octahedra,
one CPU thread and the actual native RK2 flow, varifold attachment and backward
pass. It compares four identical bounded gradient steps and hashes their fields,
endpoints and gradients. It also separates integration, attachment/regularity and
backward time. Its optional KeOps route explicitly selects CPU operations and an
isolated compilation cache. This tool is never imported by scientific dispatch.

An isolated target-area/unit-normal cache saves the remaining fixed target
normalisation work in a microbenchmark. In the tested native Torch CPU flow,
however, exact gradient-path identity did not pass: gradient differences reached
approximately `1.33e-15`, while endpoint differences were approximately
`2.17e-19`. These tiny differences do not demonstrate worse anatomical fitting;
they do fail the stricter exact-reuse requirement. The cache is consequently
**not enabled in production**. Target-only microbenchmark timings must not be
reported as complete-fit acceleration. The attempted additional native KeOps CPU
probe encountered a host-compiler qualification failure and does not provide a
KeOps result.

## Scientific multiresolution feasibility

`tools/probe_reference_multiresolution.py` performs a separate actual SciPy
L-BFGS-B experiment using native Deformetrica RK2 flow, attachment and gradients.
It compares full-only fitting against explicit coarse-to-full fitting on generated
nested sphere meshes. A narrow known projection has doses zero, 0.10 and 0.20.
The same frozen controls, zero initial momenta, five timepoints, Float64, kernel
widths, noise, tolerance and eight-iteration total allowance apply to both arms.
The full arm gets eight iterations; the candidate gets four coarse then four
full iterations, with an explicitly restarted optimizer history at the transition.

Both arms finish on the complete material grid. Measurements include total wall
time, working-geometry preparation, integration, attachment, backward, objective
evaluation counts during line search, final full-material flow and QC. QC uses
512 deterministic area samples in each direction with exact point-to-triangle
queries on the complete surfaces, plus known material-coordinate and projection
errors. These synthetic checks are separate from the normal scientific QC and
independent anatomical review. A capped optimizer remains capped.

The 512/128-triangle, 66-control CPU comparison rejected the shortcut. At nonzero
doses, observed complete-arm times were approximately 0.295/0.267 seconds for the
full route and 0.218/0.200 seconds for coarse-to-full. But local projection errors
increased from 0.0363/0.0680 to 0.0418/0.0801, and surface-distance tails worsened.
Material-coordinate RMS improved, so that one summary alone would have hidden
the lost local signal. The unchanged control passed the declared synthetic gate.
The smaller 128/32-triangle feasibility comparison also rejected the candidate.
These short CPU timings are not a speed prediction for skulls or GPU execution.

`prepare_resolution_comparison` records the protocol for future separately copied
real surfaces: original and candidate hashes, the common initial control/momentum
field and the entire unchanged numerical contract. It requires complete-original
evaluation, fine-structure and preservation checks, and independent anatomical
review. Preparing a contract starts nothing and qualifies nothing.

For a bounded replay on a copied regional fit, keep the same verified starting
field, full focus and preservation objects, controls, time grid, precision and
optimizer tolerance in both arms. Count accepted updates and objective/gradient
evaluations separately, including the extra evaluations after restarting on the
full mesh. Time integration, attachment and backward calculation within each
evaluation, and record geometry preparation and final surface checks separately.
Re-evaluating the same field can test reproducibility, but only repeated calls
at the *same* field in a real optimization represent possible result-cache hits.

A short paired GPU replay tests where time goes and how early changes affect
the marked material. Prospective long-run comparisons and independent review of
fine anatomy are still required before enabling a different fitting resolution.
Schedule a local benchmark for a time when the owner's GPU is idle.
