# Synthetic ground truth, version 1

## Prespecified protocol

These are numerical checks on constructed data with no specimen inputs. The
criteria below precede the comparisons. Always report a failure against the
same criterion after any fix. Test the public host functions and, separately,
the pinned native CPU integration when available. Production on other devices,
optimization decisions, recovery, timing and estimation on biological samples
need their own evidence. The checks here imply no anatomical acceptance rule.

### Surface geometry and reconstruction QC

Use an octahedron with axial unit vertices, its coplanar midpoint subdivisions
and asymmetric deformations. Include identical geometry, a shift of 2⁻³⁰
orthogonal to a unit square, a rigid rotation, translation, dilation, a local
tip displacement and a severe anisotropic change. For identical or remeshed
surfaces the continuous distance is zero. For the parallel squares it is
exactly the absolute shift. Reject an entirely collapsed mesh.

Reproduce the two sets of 8,192 independently generated stratum samples per
direction from the [specified seeds and sampling law](ATLAS_SURFACE_QC.md).
Compute Euclidean distances by enumerating every opposite face, projecting
onto its plane and all three closed edges and taking the smallest admissible
distance. Sort and interpolate the 95th percentile directly. Compare both
directed quantiles for each seed, their maxima, the target diagonal and the
normalized maximum. Require absolute errors ≤ 10⁻¹⁰ in length and ≤ 10⁻⁸
percentage points. Require ≤ 10⁻¹³ for the parallel squares and ≤ 10⁻¹⁰
for remeshing. The small, well-conditioned faces and coordinates of order
one leave ample room for rounding in projections. The tighter shift test
detects pre-rounding to Float32 at unit height. Preserve repeat results
exactly on rerun in one environment. These are tests of the sampled statistic,
not a worst-case surface bound.

### Tangent geometry and PCA

Construct eight centered subjects from three mutually orthogonal integer
contrasts with squared lengths 168, 168 and 264. At two controls a unit
distance apart with Gaussian width one, let ρ = exp(−1). Use normalized
symmetric and antisymmetric x-directed modes with respective denominators
√(2(1+ρ)) and √(2(1−ρ)), and a y-directed unit vector at control one. They
are orthonormal in the deformation metric. The scaled contrasts therefore
give exact scores up to sign, sample eigenvalues are squared column lengths
divided by seven and distances equal ordinary Euclidean distances in these
three coordinates. Add a common mean. Repeat with an exactly tied leading
pair, rigid changes of coordinates, reordered subjects and coincident
controls. Test zero variance and nonfinite fields separately.

Require absolute errors ≤ 10⁻¹⁰ for distances, variances, ratios, sign-aligned
scores, score Gram matrices, metric projectors and recovered fields on this
scale. At tied eigenvalues require the full block projector and score Gram
matrix, with no identifiable individual direction. Check both the atlas
stopping metric and analysis path. The stopping percentages must agree
within 10⁻¹⁰ percentage points with scalar norm ratios. Require exact
nearest-neighbour sets (ties at 10⁻¹² of the largest distance), and exact
overlap counts for ordered, separated comparisons. Repeated deterministic
computations must agree to the same numerical bounds. These limits retain
ten decimal places on the small systems while allowing platform differences
in eigendecomposition. For pairs differing by multiples of 2⁻³⁰ around a
common unit momentum use relative error ≤ 10⁻¹⁰, zero absolute allowance.
The differences are binary fractions and the one-control metric is exactly
Euclidean. Include a distant subject so that shifting the origin alone
cannot be relied on. Repeat with more than 1,024 controls to cross the
diagnostic tile boundary. Test known zero and nonzero pairs separately.

### Temporal resolution and shooting

Integrate from 0 to 1 with Gaussian width one on nested grids of 16, 32,
64 and 128 equal intervals. Use a single control with constant momentum,
a ring of displaced vertices and a vertex on the control. Reduce the
displaced solution to scalar separation of variables, solve its elapsed-time
integral by Gauss–Legendre quadrature and bisection. Also use two interacting
controls with nonparallel momenta and an asymmetric surface. For that case
use classical fourth-order Runge–Kutta on the joint Hamiltonian and vertex
system, requiring agreement between 256 and 512 steps to 10⁻¹⁰ in every
component. Check quadrature at two orders to 10⁻¹². Include zero momentum.

Use maximum absolute endpoint error across control coordinates, momenta and
vertices. On nontrivial cases require monotonic decrease and observed orders
log₂(error coarse / error fine) between 0.8 and 1.2 for Euler, and 1.8
and 2.2 for midpoint shooting with Heun transport on the finest two grids.
At 128 intervals require error ≤ 10⁻² for Euler and ≤ 10⁻⁴ for RK2 on
the selected smooth unit-scale fields. These bounds are comparable to h
and h² respectively and test truncation error independently of roundoff.
Require preservation of the comoving solution to 10⁻¹² and zero field
exactly. Compare the stored-trajectory transport in isolation and the native
integrators separately. Never infer the integration accuracy of arbitrary
fitted fields from a fixed number of timepoints.

### Native multi-surface objectives and gradients

On the frozen CPU backend, evaluate two subjects with shared controls and two
surface objects per subject. Use different attachment widths and noise scales
for the two objects. Combine a non-binary asymmetric octahedron and a triangle.
Include targets with rigid shifts and rotations, a scaled surface, a local
displacement and a different triangulation. Evaluate both Current and Varifold
with Euler and corrected RK2 at fixed parameters. Use no Sobolev smoothing.

For each attachment form a single signed measure of the transported template
and the target. Weight the spatial Gaussian by the scalar product of area
normals for Current or the squared scalar product divided by both area norms
for Varifold. Compute the double sum, each negative attachment divided by the
respective variance, and the negative initial kernel energy once per subject.
Extend the discrete equations analytically to complex arguments without
conjugation. Perturb each template, control and momentum coordinate by
10⁻²⁰ i to obtain independent gradients. Check directional derivatives with
a centered real difference at steps 2⁻¹⁵ and 2⁻¹⁶ to within 10⁻⁷. Require
absolute errors ≤ 10⁻¹⁰ in each objective term and ≤ 10⁻⁹ per gradient
component. Repeating an unchanged CPU evaluation must agree to those same
bounds. The tolerances allow accumulation over thousands of Float64 face
products and the extra cancellation in finite differences while keeping
non-binary inputs sensitive to erroneous single precision. This is a fixed
state check and cannot establish stationarity of an optimizer.

### Follow-up audit of point-to-surface precision

The original v1 MeshLab distance worker failed the prespecified 10⁻¹⁰ length
criterion on nonuniform distances. For the replacement compare every queried
point on independently sampled, rotated and perturbed synthetic surfaces with
a plane and closed-edge enumeration. Keep the 10⁻¹⁰ length threshold and the
original P95 and replication criteria. Include translated coordinates,
degenerate edges, extreme aspect ratios and a face permutation. Compare
deterministic point batches against individual calls exactly. For engineering
context time an in-process query of 8,192 points against 512 and 8,192 faces,
before and after replacement, with warmed imports and identical points. Record
wall time, memory and maximum errors separately. The existing worker timeout
remains unchanged. Runtime cannot justify accepting a less accurate answer.

## Results of the synthetic controls

### Prespecified check for cancellation at near coincidence

The four attenuated pairs in the gradient search study have identical
triangle indexing and small centroid offsets. The first-order guard rejects
sub-resolution gains, yet even the initial Current export still contains
a negative squared residual of −4.44e-16 at 2⁻²². For those aligned inputs
re-evaluate the *same* Gaussian sum using the mixed difference of two
source offsets and expm1. Compare the 32 individual values at the original
initial and final states with the independently archived direct binary128
pair sums. Require positivity and relative agreement within 1e-5, including
at 2⁻²². This allowance covers subtraction in binary64 input features at
unit scale for displacements around 1e-9. Require exact identity to remain
zero, retain the analytic derivatives, bound temporary working space by
tiling and repeat the original derivative checks. Do not clip negative
values to manufacture a zero or relax the line-search margin.

### Stable near-identity evaluation

For equal-length face lists, let the target centroid and feature be
`y_i, v_i` and the source `y_i + d_i, v_i + h_i`. The Current feature is
the oriented area vector. The Varifold feature is the flattened outer
product of the unit normal weighted by area. This gives exactly the
squared-dot orientation kernel. For each target kernel value K, moving its
first, second or both arguments multiplies it by exp(A), exp(B) or
exp(A+B+C), respectively. In units of kernel width, with r = y_i − y_j,

```text
A = −2 r·d_i − d_i·d_i
B =  2 r·d_j − d_j·d_j
C =  2 d_i·d_j
(exp(A+B+C) − exp(A) − exp(B) + 1)
    = expm1(A) expm1(B) + exp(A+B) expm1(C).
```

Multiplying this mixed difference by the target feature product and
adding the terms involving the two feature increments avoids recovering
the result by subtraction of the full surface products. The original
analytic gradient is retained. The change only affects the scalar
evaluation. It adds no landmark constraint. Pairing is by array position
for computation only, with every pair included in both sums.

The host reduction uses 256-by-256 tiles. It is considered at absolute
discrepancies no larger than 1e-10 times the sum of the magnitudes of
the three product contributions. The largest centroid offset times the
larger of one and the target bounding-box diagonal must be at most 1/8,
with both lengths in kernel-width units. This bounds exponent changes.
Outside that scope the direct product formula and conservative decision
guard remain in force. Do not rely on relative accuracy for arbitrary
near-zero distances, particularly on differently ordered meshes.

### Reproduction

The generator [synthetic_truth_v1.py](../tests/synthetic_truth_v1.py) contains
no calls to DiffeoForge. It returns arrays in memory. The native test writes
its own temporary VTK inputs and a fresh run-local adapter. Run the following
with the repository's development environment and `src` on `PYTHONPATH`.
For native tests set `DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON` to the absolute
path of the pinned Deformetrica 4.3.0 CPU interpreter. Use one BLAS thread,
a Linux-native temporary directory under WSL and a separate empty test home.
Keep the historical PyMeshLab extra available to replay v1.

```sh
python -m pytest -q -s tests/test_synthetic_morphospace.py tests/test_synthetic_surface_qc.py tests/test_synthetic_shooting.py
```

All 39 checks passed on the Linux/WSL CPU path. Windows passed all 29 host
checks and skipped the 10 requiring the separate native interpreter.
The subsequent 123-test Windows regression subset covered the review
workflow, report verification, regional batches, mesh worker and PCA after QC.
A Linux process using a Windows-mounted temporary directory could not perform
the required atomic no-replace rename. This filesystem limitation applies to
test setup and must not be bypassed by replacing an existing directory.

### Demonstrated failures and fixes

* For a five-subject cohort with a distant observation, repeated controls
  with zero momenta and perturbations of 2⁻³⁰ at the active control,
  subtracting subject Gram products falsely returned zero on five distinct
  pairs. This occurred with one control and again with 1,025 controls.
  Both the stopping metric and shape-space analysis lost up to 2.794 × 10⁻⁹
  in length. The corrected calculation shifts the origin to the first
  field and recomputes close pairs from their actual momentum differences
  before applying the kernel. A squared distance at most 10⁻⁴ of the sum
  of the corresponding self-products triggers this recalculation. Direct
  differences also protect Euclidean score and generic RBF comparisons.
  The two corrected metric paths recovered these binary separations exactly.
  Legacy atlas and comparison calculations retain their original arithmetic.
* For the translated octahedron, all 8,192 distances in the first
  target-to-reconstruction sample matched the independent distances
  rounded to Float32. The original PyMeshLab worker failed the P95 limit
  with a maximum directed error of 1.3083 × 10⁻⁸. The replacement uses a
  Float64 bounding volume hierarchy with bounded point batches. The
  historical `atlas-point-to-surface-v1` review was reloaded and its
  exported report reverified with the original distance worker and an
  unchanged saved draft. Conflicting v1/v2 declarations were rejected.

### Independent accuracy measurements

The following measurements use absolute errors. The PCA controls include a
rigid frame change, a subject permutation and an exactly tied leading block.
The nearest-neighbour comparisons count all matching members. Moving one
subject by 0.125 along mode one retained all eight first neighbours and all
40 top-five neighbours. Moving it by 0.5 retained 6/8 and 33/40 respectively,
as predicted. The corresponding cohort changes were 12.37969% and 39.11695%.
The largest individual changes were 19.26143% and 60.86166%. Both should
fail stability. The separate [stop policy](ATLAS_MORPHOSPACE_STOP.md)
governs the required windows over accepted iterations.

| Quantity | Largest observed discrepancy, rounded up |
| --- | ---: |
| Directed P95 over eight shape pairs and two repeats | 1.12 × 10⁻¹⁶ |
| Relative P95 in percentage points | 3.56 × 10⁻¹⁵ |
| Parallel 2⁻³⁰ shift | 0 |
| Full tangent distance | 4.17 × 10⁻¹⁶ |
| Score distance | 5.56 × 10⁻¹⁶ |
| Sample covariance eigenvalue | 6.94 × 10⁻¹⁷ |
| Variance fraction | 5.56 × 10⁻¹⁶ |
| Aligned score on an identifiable axis | 2.78 × 10⁻¹⁶ |
| Gram matrix entry within an identifiable block | 3.61 × 10⁻¹⁶ |
| Metric projector entry | 1.89 × 10⁻¹⁵ |
| Reconstructed momentum coordinate | 5.28 × 10⁻¹⁶ |

The native fixed-state derivative test included nine template vertices,
two controls and two subject fields, yielding 45 coordinates in each of four
settings. Repeated objective and gradient evaluations passed the same limits.

| Attachment and integrator | Maximum term error | Maximum coordinate derivative error |
| --- | ---: | ---: |
| Current, Euler | 4.67 × 10⁻¹⁵ | 4.67 × 10⁻¹⁵ |
| Current, RK2 | 6.89 × 10⁻¹⁵ | 4.00 × 10⁻¹⁵ |
| Varifold, Euler | 3.78 × 10⁻¹⁵ | 5.33 × 10⁻¹⁵ |
| Varifold, RK2 | 5.33 × 10⁻¹⁵ | 7.55 × 10⁻¹⁵ |

The 16- and 32-node quadratures agreed at the reported precision. The
256- and 512-step RK4 references agreed within 9.22 × 10⁻¹⁵ in the
independent host calculation. The native endpoint errors decrease on every
grid. Isolated Heun transport of the two-control field with independently
supplied trajectories gave order 2.0022 and final error 2.403 × 10⁻⁷.

| Native endpoint | 16 intervals | 32 | 64 | 128 | Final order |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ring, Euler | 1.277e-3 | 6.345e-4 | 3.163e-4 | 1.579e-4 | 1.0022 |
| Ring, RK2 | 3.491e-6 | 8.731e-7 | 2.183e-7 | 5.457e-8 | 2.0000 |
| Coupled, Euler | 1.434e-3 | 7.192e-4 | 3.602e-4 | 1.802e-4 | 0.9989 |
| Coupled, RK2 | 1.547e-5 | 3.844e-6 | 9.583e-7 | 2.392e-7 | 2.0021 |

### Performance boundaries

The Windows measurements below use Python 3.12.14, NumPy 2.5.1 and
PyMeshLab 2025.7.post1. To reproduce them launch
`python tools/benchmark_surface_distance.py METHOD REFINEMENTS` from the
repository root for each combination of `v1` or `v2` and 3 or 5 midpoint
refinements. Each fresh process warms the filter once and times three
8,192-point queries of known normal displacements. The table gives median
wall time, process peak working set and maximum point error. Time excludes
worker startup. Peak memory includes interpreter and imported libraries.
Decimal MB are used.

| Method | Faces | Milliseconds | Peak MB | Max error |
| --- | ---: | ---: | ---: | ---: |
| MeshLab v1 | 512 | 5.57 | 64.77 | 9.31e-10 |
| Float64 v2 | 512 | 34.19 | 49.66 | 1.53e-16 |
| MeshLab v1 | 8,192 | 15.14 | 67.46 | 9.31e-10 |
| Float64 v2 | 8,192 | 121.97 | 57.96 | 1.56e-16 |

The Float64 search costs more per in-process query. The isolated distance
worker no longer needs to load PyMeshLab for v2. Highly overlapping boxes
can require many face visits. Neither a fixed speedup nor a bound for an
arbitrary mesh follows from these examples.

For an additional single-thread check, pad the eight-subject `fields()`
array with zero momenta. Place the extra controls at (0,0,1+j/C), with
zero-based extra-control index j and total count C. Compare
`distance_matrix_legacy` with `distance_matrix` using one warm-up and the
median of three calls with Python allocation tracing enabled. At 128 controls
median time changed from 0.981 to 0.317 ms and traced peak from 0.919 to
0.601 MB. At 1,025 controls time changed from 29.64 to 20.77 ms and traced
peak from 50.33 to 34.15 MB. Maximum absolute error changed from 4.17e-16 to
2.50e-16 or less in both cases. Traced allocations exclude untracked native
memory. A large number of near-coincident subjects can trigger additional
kernel products. These timings describe one diagnostic, separate from the
cost of estimating an atlas.
