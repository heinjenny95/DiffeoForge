# Analyse a saved joint atlas state

Choose a saved iteration from `Stopping criteria summary.csv` in the
run's output directory. The iteration is the accepted joint iteration,
independent of the periodic checkpoint schedule. For example, to analyse
a state saved at iteration 19, run

```console
diffeoforge analyse-snapshot RUN --iteration 19
```

Replace `RUN` with the directory containing the run manifest and result.
For a Python caller the equivalent command is

```python
from diffeoforge.reference_snapshot_analysis import analyse_snapshot

directory = analyse_snapshot(run, 19)
```

The optional keyword argument `cancelled` accepts a no-argument function
returning a Boolean. Cancellation raises `InterruptedError` without publishing
partial results. The source must have an inventoried, verifiable snapshot.
An unknown iteration, incompatible legacy state or missing checkpoint
fails explicitly. There is no interpolation or search for a nearby state.

## Reading the result

The returned directory is `RUN/snapshot-analysis/<state SHA-256>/`.
Open `report.html` for the specimen table and statistical summary.
`manifest.json` identifies this as an analysis generated from a saved state.
It records the original run ID, the containing run ID, the accepted index,
the state and checkpoint digests, the policy and measurement, the model and
numerical profile, the writer digest, and the scientific file inventory.
The writer and host versions, source revision when available, and timings
describe the analysis. The optimization time belongs to the saved state's
measurement. A containing run may have continued after the saved iteration.
Its termination information is separate from the state measurements.

The analysis always includes the full saved cohort. **No visual inspection,
anatomical approval or subject exclusion carries over.** The inspection
flags prioritize review. Scientists must inspect the registered anatomy
at this exact state before using it for biological inference.

| File or directory | Scientific content |
|---|---|
| `state.json` | Exact copy of the archived state record including the joint origin, policy, measurements, labels and retained observation references |
| `output/` | Native estimated template, control points, momenta, per-specimen residuals, every flow timepoint and final reconstructions |
| `parameters/` | Round-trippable control point and ordered momentum tables |
| `analysis/pca-summary.json` | Sample eigenvalues in `explained_variance`, proportions, numerical rank and tied component groups |
| `analysis/pca-*.csv` | Scores, loadings and means in the ordinary full-cohort PCA export format |
| `analysis/distances.csv` | Unnormalized Gaussian deformation-kernel tangent distances in the saved control-point basis |
| `analysis/nearest-neighbours.csv` | All closest other specimens, including every exact tie, in original specimen order |
| `analysis/surface-qc.csv` | Residuals, directional and symmetric P95 and P99, target diagonal, normalized percentages, mean distances and inspection flags |
| `analysis/surface-qc.json` | Sampling definition, replicate values, absolute log-area distortion P95, invalid face count and screening threshold |
| `analysis/surface/*.npy` | Individual Float64 sampling coordinates and unsigned point-to-triangle deviations |

At the start of a joint atlas, several specimens can have identical zero
momenta. Their mutual distance is zero and they are equally far from any
other specimen. The snapshot CSVs use the first identical specimen's
distances for the whole group to avoid breaking these ties through
floating-point rounding. Distinct momentum arrays keep their calculated
distances. The optimizer and stability checks use the original matrices.
When checking older exports, count every tied neighbour and inspect the
momentum table if distances differ only in the last digit.

Use each row's `local` field to find that specimen's local measurements.
The following example loads one array independently of the desktop viewer.

```python
import json
import numpy as np

qc = json.loads((directory / "analysis/surface-qc.json").read_text(encoding="utf-8"))
specimen = qc["subjects"][0]
values = np.load(directory / specimen["local"], allow_pickle=False)
xyz, distances = values[..., :3], values[..., 3]
```

The four dimensions are replicate, direction, sample and value. The
direction order is target to reconstruction, then reconstruction to
target. Each direction has 8,192 samples per replicate. Values are
x, y, z and distance in mesh units. These samples localize discrepancies
on the sampled surfaces. Equal sample indices across different surfaces
do not establish anatomical correspondence.

The [atlas QC protocol](ATLAS_SURFACE_QC.md) defines the sampler, complete
opposing triangle search, P95 and inspection threshold. P99 and the mean
use the same directed distances. For each statistic the symmetric value
is the maximum across directions and replicates. The distortion summary
pools absolute log triangle-area ratios of the atlas and reconstructions
relative to the staged initial template. The native squared residual is a
separate Current or Varifold attachment quantity.

PCA uses the same Gaussian tangent metric, component conventions and memory
checks as the ordinary result analysis. At a constant joint origin with
zero total variance the manifest reports `unavailable_zero_variance`.
No score axes or explained proportions are invented. The distance matrix,
complete nearest-neighbour ties and surface measurements remain available.
Follow the [validation protocol](STOPPING_VALIDATION_PROTOCOL.md) when
comparing signs and non-identifiable eigenspaces across hosts.

## Reconstruction and integrity

The host verifies the state and the staged inputs before export and again
before publication. The declared Deformetrica 4.3.0 runtime receives only
the saved binary64 template, control points and momenta as parameter
blocks. The run-local adapter restores them to the deterministic atlas
and calls the native model writer directly, with optimization and gradient
evaluation disabled. It checks the parameter digests before and after the
write. The host checks exported parameters, topology, residual count and
flow endpoints. No existing reconstruction, PCA, visualization or review
from a later iteration supplies data for this analysis.

The analysis runs in private staging under the selected run. Allow room
for staged surface copies, all native flows and the derived files.
Publication uses the existing exclusive directory rename mechanism.
Use a filesystem supporting that operation. For a Windows-backed WSL
project, invoke the Windows host application with its configured WSL
backend. On Linux, use a native filesystem that supports exclusive rename.

A subsequent request verifies the archived source, the analysis manifest
and the entire output inventory before reusing the result. A mismatch
raises an error and leaves the existing directory untouched. A competing
publication is reusable only after the same checks. A failed export,
PCA or surface measurement leaves the original state available for retry.
Abandoned private staging directories are never selected as results.
The immutable checkpoint remains in the source run, which must be
preserved along with its input inventory and engine records.
