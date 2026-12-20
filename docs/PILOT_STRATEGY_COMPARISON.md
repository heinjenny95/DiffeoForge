# Comparing pilot strategies on the same evaluation targets

`tools/compare_pilot_strategies.py` measures saved, full-surface reconstructions from
three declared strategies. The question is whether the final model chosen with a
pilot improves the fit on a fixed evaluation cohort. A separate cohort can test how
each frozen model performs on previously unseen specimens. The tool reads local
DiffeoForge run directories and prints JSON. It never submits a fit, updates a run
or grants anatomical approval.

## Plan the comparison

Use a DiffeoForge source environment with NumPy and the PyMeshLab worker available.
Keep both the plan and the output private. They contain specimen names, paths or
hashes. Choose new report filenames outside the run trees.

1. Select the same aligned, full-resolution VTK targets and coordinate units for
   each strategy. Freeze the assessment regions on the originals before reviewing
   any outcomes. Keep an independent record of exclusions and strategy selection.
2. Use `defaults` for the unchanged settings, `global` for the model selected
   without regional feedback, and `marked` for the model selected after adaptive
   marked-area correction. Supply each strategy's **final evaluation run** on the
   original surfaces. Intermediate regional objectives and working meshes cannot
   answer this question. Check that the staged hashes match your full originals.
3. For an independent check, reserve disjoint specimens before any tuning.
   Exclude all pilot, alignment-training and template sources. Keep the template
   and controls fixed within each arm and fit only the held-out momenta from zero.
   Each arm must use its own recorded model and exact template and control file
   hashes from development, either the frozen input pair or the exported pair.
   An omitted held-out split is reported as `null`.
4. Generate a plan from the prepared default run or its completed directory.
   Leave out `--held-out` if you have no independent evaluation. The PowerShell
   example assumes the source environment is active.

```powershell
python tools/compare_pilot_strategies.py --draft ./runs/default-dev --held-out ./runs/default-check |
    Set-Content -Encoding utf8 ./strategy-plan.json
```

The draft binds the target names, their SHA-256 digests and each split's iteration
cap. Fill in the `global` and `marked` directory paths in both `runs` objects.
Relative paths are resolved from the plan directory. Use `null` to record a
missing run. For each specimen edit its `regions` object, for example

```json
{
  "tip": {"shape": "sphere", "center": [0.1, 0.3, 0.4], "radius": 0.04},
  "base": {"shape": "box", "bounds": [-0.5, 0, -0.3, 0.2, 0.1, 0.4]}
}
```

These example coordinates have no scientific meaning. Supply coordinates in
the original staged frame. Bounds are minimum and maximum for x, y and z in
order. Reuse a label only for comparable regions across specimens. An empty
object requests whole-surface assessment only. Keep the finalized plan and its
hash with your private protocol. Run the measurement after all evaluations end.

```powershell
python tools/compare_pilot_strategies.py ./strategy-plan.json |
    Set-Content -Encoding utf8 ./strategy-comparison.json
```

## Interpretation

- **Eligibility.** The tool verifies terminal reports, protected inputs and output
  inventories. Each split requires three distinct manifests with the same targets
  by name and digest, finite iteration cap, optimizer settings, stopping policy,
  units and recorded execution settings. Resumes, warm momenta, individual
  initialization and regional objectives are excluded. Template and control
  choices can differ across strategies. The cap applies to each final evaluation.
  Realized iteration counts, termination descriptions and durations in seconds
  are reported separately. Pilot exploration cost and human review time are out
  of scope. Different hardware or workload can affect elapsed time.
- **Failures.** Missing, failed, interrupted and incomparable evidence stays
  visible per arm. Any such arm or a contract mismatch prevents all pairwise
  summaries for that split. Exit codes are 0 for a draft or paired evaluations,
  1 for an unpaired split, and 2 for invalid plans or command errors. A paired
  split may still contain regions with inadequate coverage.
- **Distances.** Two seeded sets of 8,192 area-stratified points in each direction
  are compared to triangles on the complete opposite surface. The same spatial
  masks select samples on each side. `outside` excludes the union of all regions.
  Each repeat reports sample count, mean and P95 as percentages of the original
  bounding-box diagonal. Fewer than 32 samples in any direction or repeat leaves
  the combined score unavailable. Inspect one-way measurements, especially if a
  projection is absent on the reconstruction. These fixed windows cannot establish
  correspondence or material preservation.
- **Contrasts.** `worst_p95` takes the largest of the four directional P95 values.
  For each pair, the second value minus the first is expressed in percentage
  points. A negative change means smaller sampled distances. Read the individual
  changes, median, maximum, counts and paired versus planned coverage together.
  A regional median includes only specimens assigned that label with sufficient
  support on both sides. Overlapping regions share samples. Repeated samples
  show sensitivity to sampling and provide no confidence interval.
- **Geometry.** Check original and reconstructed topology, degenerate faces and
  MeshLab self-intersection flags alongside the distance summaries. A closer fit
  may still be anatomically wrong. Verify the full-resolution overlays, field
  and integration accuracy separately under the
  [offline protocol](PILOT_OFFLINE_EXPERIMENT_PROTOCOL.md).

Strategy assignment and blinding are investigator declarations. Repeated
filenames or byte-identical targets across splits are rejected. Relabeled or
re-exported duplicates and prior use outside the supplied runs require independent
auditing. The tool makes no claim of generalization or biological validity.
