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
