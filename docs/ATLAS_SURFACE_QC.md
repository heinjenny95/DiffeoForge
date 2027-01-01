# Atlas reconstruction QC

Protocol `atlas-point-to-surface-v2` applies to newly screened Deformetrica
atlases from dev300. The Current/Varifold pilot comparison supplies the
sampling and distance routines. This is a geometric assessment of completed
reconstructions. It leaves the attachment objective, optimizer, stopping
criteria and morphospace stability calculation unchanged.

The target is the complete specimen in the aligned atlas coordinates.
The reader checks the bytes used for QC against the staged inventory,
including on later batches and saved-state analyses. Where the pilot
handoff identifies the full cohort, the staged targets must also match
that record. Validation Lab checks its own frozen subset. A preview or
an intermediate screening reduction cannot stand in for these files.

Large meshes retain all faces. The reader packs coordinates and indices
directly into numeric arrays. Area and bounding-box calculations work in
blocks while preserving global area weights and the full triangle index.
The sample count stays fixed, so a small anatomical feature can still
escape the global statistic. Even a sampled defect affecting less than
5% of the points can leave the P95 unchanged. Inspect such regions
separately. For extremely small or large coordinates the calculation
rescales coordinates by a power of two and conditions triangle normals
individually as needed. Distances retain the input units. A mixture of
scales beyond the squared-distance range can stop the calculation.

## Methods

We assessed each atlas reconstruction against its corresponding target mesh
in atlas coordinates. For each of two replicate samples, we drew 8,192
area-stratified points on each mesh and measured the unsigned Euclidean
distance from each point to the closest point on the complete opposing
triangulated surface. We used double precision throughout the search.
We calculated the 95th percentile of these distances
separately for each direction and replicate. For each direction we retained
the larger of the two replicate percentiles. We defined the symmetric
surface error (P95) as the larger of the two directional values and also
expressed it as a percentage of the diagonal of the target mesh's
axis-aligned bounding box. We flagged specimens for visual inspection when
their absolute P95 exceeded the upper quartile of the cohort by more than
1.5 times the interquartile range. For cohorts of fewer than four specimens,
all reconstructions required inspection. For new reviews we also screened
the estimated template and each reconstruction for transverse crossings.
Every reconstruction containing such a crossing required visual review.
Flags determined the need for inspection and did not exclude specimens
automatically.

## Exact definition

Let $T$ denote the target surface and $R$ the reconstruction. Both consist
of all triangles of their respective meshes. For $S$ in $\{T,R\}$, let
$A_j$ be the area of its $j$th triangle in input order and $A=\sum_j A_j>0$.
For $N=8192$ and $i=1,\ldots,N$, choose the first triangle $j$ for which

$$
\sum_{k=1}^{j} A_k \ge (i-\tfrac12) A/N .
$$

For a selected triangle with ordered vertices $a,b,c$, take

$$
x_{S,r,i}=(1-\sqrt{u_i})a+\sqrt{u_i}(1-v_i)b+\sqrt{u_i}v_i c .
$$

For each surface, reset NumPy's `default_rng` to seed 20261021 for
replicate 1 and 20261022 for replicate 2. Draw an array of independent
uniform variates on $[0,1)$ of shape $(2,N)$, with $u_i$ in the first
row and $v_i$ in the second. The stratum midpoints are fixed across
replicates. Within-triangle locations change with the seed. Both surfaces
use the same seed within a replicate.

For each ordered pair $(S,U)$ in $\{(T,R),(R,T)\}$, calculate

$$
d_{S\to U,r,i}=\min_{y\in U}\|x_{S,r,i}-y\|_2, \qquad
q_{S\to U,r}=Q_{0.95}\bigl(\{d_{S\to U,r,i}\}_{i=1}^{N}\bigr).
$$

The minimization includes triangle interiors, edges and vertices. A
bounding volume hierarchy groups triangles by a spatial key. This key
affects only traversal order. Full Float64 coordinates determine every
bounding box and point-to-triangle calculation. A distance to an actual
triangle supplies an upper bound. Branches whose boxes already lie farther
away can be discarded. Signed subareas distinguish interior, edge and
vertex projections. There is no search radius or reduced proxy mesh.
See the [independent comparison](SYNTHETIC_GROUND_TRUTH.md).

For ordered values $z_{(1)}\le\ldots\le z_{(n)}$, set $h=1+(n-1)p$,
$j=\lfloor h\rfloor$ and $g=h-j$. The linear sample quantile is
$Q_p=(1-g)z_{(j)}+g z_{(\min(j+1,n))}$ (type 7).

$$
P_{S\to U}=\max_{r=1,2} q_{S\to U,r}, \qquad
P=\max(P_{T\to R},P_{R\to T}), \qquad
P_{\%}=100P/D_T .
$$

Here $D_T=\|\max(T)-\min(T)\|_2>0$, with coordinate-wise extrema taken
over all target vertices. The denominator is fixed to the target, so
swapping the meshes preserves $P$ but may change $P_{\%}$. The four
distance samples remain separate until their percentiles have been
computed. In particular, a one-sided defect does not get diluted by
pooling the two directions.

For a cohort of $m\ge4$ specimens, compute $Q_1=Q_{0.25}$ and
$Q_3=Q_{0.75}$ across its $m$ **absolute** values of $P$. The distance flag for
specimen $s$ is

$$
\mathbf{1}\{P_s>Q_3+1.5(Q_3-Q_1)\}.
$$

Equality does not trigger a flag. Percentages are descriptive. Researcher
concerns can require inspection even below the fence. An unflagged case
can remain unreviewed. A cohort-relative screen can miss uniformly poor
fits, and a small local defect may have little impact on a global P95.
Sampling reduces sensitivity to vertex placement. The estimate can still
depend on face order, the sampled locations and differences in the
piecewise-planar geometry.

## Local geometry

The `atlas-transverse-crossings-v1` check runs on full-resolution material
triangles independently of P95. The estimated template and each reconstruction
must share the same ordered triangle indices. A crossing requires the two
triangles to straddle each other's plane strictly and their plane cuts to
overlap along a segment of positive length. Point or edge touches, coplanar
overlaps and adjacency alone do not count. A shared vertex can coexist with
a true crossing elsewhere in those triangles.

Closed bounding boxes prune disjoint triangle pairs. A conservative plane-side
test rejects clear noncrossings. For the remaining pairs, convert the six
binary64 points to integers on a common power-of-two scale and compare the
line intervals with rational arithmetic. The check concerns the coordinates
as stored. Rounding during mesh export can change the classification of nearly
touching surfaces. This check cannot establish anatomical correspondence or
certify a diffeomorphism.

Compare sets of face pairs against the **estimated** template. A fit can lose
one crossing and gain another while the total stays constant. The review
records both counts, added and lost pairs, faces involved in additions, up to
eight examples of added zero-based pairs and hashes of the complete pair sets
and source meshes. Several crossing pairs can describe a single region.
Look at the fit and its surroundings before recording your decision.

If a measurement fails, the required review stays incomplete. Limits per
surface are the larger of one million or 500 times the face count for child
box tests, two million exact pair tests and 500,000 retained crossings.
The screen never reports a partial count as complete. Closing the window requests
cooperative cancellation of mesh checks. Allow an active file read or atomic
publication to finish before exiting.

## Files and compatibility

* The v3 review workflow marker binds the additional crossing rule to the
  existing v2 distance definition. Older v2 reviews retain their distance-only
  scope. Their results cannot establish that a crossing check was performed.
  Both marker versions store the distance definition, full
  screening plan, both directional percentiles, replicate values and seeds,
  target diagonal, symmetric distance, percentage, threshold and flags.
  Drafts, finalized reviews, release records and report exports retain the
  protocol. Comparisons keep summaries separate for unlike metrics.
* Historical `atlas-point-to-surface-v1` screens from dev288 retain the
  PyMeshLab distance worker. Its scalar values showed single-precision
  rounding in synthetic controls. Historical reports and comparisons
  continue to use their declared calculation. Version 2 changes only the
  distance arithmetic. The sample design, aggregation and flag rule are
  unchanged. A review workflow version alone cannot distinguish the two
  distance implementations.
* Review evidence predating both protocols keeps the original nearest-vertex
  proxy. It selects up to 5,000 evenly indexed vertices per mesh, measures
  distances to the selected vertices of the other mesh in both directions
  and takes a single linear P95 after concatenation. Historical verification
  reproduces that definition. A PCA directory alone does not establish
  which registration metric was used.
* On an unavailable measurement or conflicting records the visual review
  cannot be released. The application does not substitute a vertex proxy
  for a failed surface calculation. Install the desktop or analysis extra
  for PyMeshLab when verifying v1. Batches hold at most four mesh pairs and use
  the existing isolated worker. Each query retains its own opposing surface.
* A retrospective remeasurement must identify the original files, keep
  original decisions under their original protocol and report the proposed
  flags separately. Use the Methods paragraph above for the new calculation
  only. Describe the original screen separately if it governed the actual
  review or selection for PCA.

[Validation Lab](VALIDATION_LAB.md) metric 0.3 uses this protocol's absolute
P95 for each specimen. Its cohort comparison pools the distances within
each direction and repeat before taking percentiles. The visual-review
flag rule above applies only to atlas QC. See the
[metric inventory](RECONSTRUCTION_METRICS.md) for the earlier lab metric
and region-specific pilot checks.
