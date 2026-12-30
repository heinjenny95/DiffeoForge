# Reconstruction error in DiffeoForge

The term P95 identifies a percentile. Reproducing a value also requires the
two geometries, the sampling measure, the distance function, the order of
aggregation and the units. The following inventory covers the geometric
checks in the reference workflow. Module paths are relative to
[`src/diffeoforge`](../src/diffeoforge/).

## Whole-surface registration

| Use | Implementation and meaning | Recommendation |
| --- | --- | --- |
| Current versus Varifold and new atlas registration QC | `reference_attachment_comparison.compare_geometry` and `atlas_surface_qc` use `reference_fit_search.surface_samples` and `independent_surface_distances`. Both measure area-sampled points against the full opposing triangle surface. The two directions and two 8,192-point repeats remain separate until the worst P95 is taken. | Use the same statistic for whole-specimen geometric fidelity. The pilot also keeps repeat ranges, P99, spatial tails and area or volume diagnostics for separate purposes. |
| Historical reference atlas QC | `reference_calibration_metrics.symmetric_nearest_vertex_distances` takes up to 5,000 evenly indexed vertices from each mesh, searches among the selected opposite vertices, concatenates both directions and takes the linear P95 per specimen. | Preserve this proxy for historical replay. Sampling density, indexing and vertex placement can produce positive distances even on coincident surfaces. |
| Calibration runs and staged screening | `reference_calibration_metrics.collect_reference_calibration_run_metrics` also pools all sampled vertex distances across specimens. The median, P95 and interleaved-half sensitivity use that pool. `reference_calibration_study`, `reference_calibration`, `reference_adaptive_calibration` and `reference_stage_screening` can use these fields in candidate selection or resampling. | Changing the base metric here could change which settings are selected. Version and evaluate any change to the calibration policy independently of atlas QC. |
| Fit search and control density | `reference_fit_search.surface_fit` and `reference_control_density.measure_fit` use one 2,048-point sample per surface with seed 20261001 and the higher directional P95. The original-surface measurements can coexist with pooled calibration metrics in the same trial. | This is a lower-cost screen. The full protocol could be used for final whole-shape comparisons after evaluating its effect on selection and runtime. |
| Mesh-resolution comparisons | `mesh_resolution_study` uses the nearest-vertex proxy for surface comparisons and changes in subject residuals. | A strong candidate for a separate, versioned change because resolution is itself varied. Re-evaluate the reference and every resolution at the same time and revisit any decision margins. |

New point-to-triangle queries use the bounded Float64 search in
`_surface_distance`. Existing atlas reviews with an
`atlas-point-to-surface-v1` tag replay their original PyMeshLab distances.
The distinction is recorded in [the QC protocol](ATLAS_SURFACE_QC.md).

Point-to-surface sampling reduces dependence on vertex placement. Sampling
variation, face order and differences in the represented piecewise-planar
geometry can still affect the estimate. A small affected region can escape a
global 95th percentile. Anatomical inspection therefore remains essential.

## Validation Lab

`reference_validation_metrics` version 0.3 uses the absolute specimen P95
from [atlas QC](ATLAS_SURFACE_QC.md) for new studies. For a cohort of
*m* specimens, each direction and repeat contributes a separate group of
8,192 × *m* point-to-surface distances. The run-level external P95 is the
maximum of the four linear P95 values for these groups. Every specimen
has equal weight within each group. A percentile of specimen P95 values
would answer a different question.

Earlier studies retain version 0.2. It measures each direction from up to
3,000 source vertices to up to 5,000 target triangles, selected at evenly
spaced row indices. The distance is exact for the retained triangle set.
Omitting a nearby triangle can inflate it. Both directions are concatenated for
the specimen P95. The run-level external P95 is computed from all distances
pooled across specimens, so specimens with more sampled vertices can carry
more weight.

The collector also calls the calibration collector for run status, validity,
distortion, timing and atlas provenance. It computes the external residual
separately. In `reference_validation` the run-level residual determines
which finalists fall within the fit margin before distortion and tie-breakers
are considered. `reference_holdout_study`, `reference_sensitivity_assessment`
and `reference_template_robustness` also use pooled or per-specimen evidence
for their own comparisons.

Holdouts and width extensions keep their parent's metric. A change of metric
can change rankings and held-out support even if the fitted geometries are
identical. Use a separate [Validation Lab](VALIDATION_LAB.md) study for a
comparison under a different protocol.

## Local and numerical diagnostics

| Modules | What the diagnostic measures and why it stays separate |
| --- | --- |
| `pilot_regions`, `anatomy_retention`, `pilot_common_diagnosis`, `pilot_adaptive_native` | Whole-shape checks can reuse the attachment comparison. Marked-area checks draw 2,048 points on each available marked patch for each of two seeds and query the complete opposing mesh. Missing reverse samples remain unknown. Patch size and placement determine the population being measured. |
| `pilot_auto_regions`, `desktop/reference_holdout_review` | Spatial clusters of large errors suggest places to inspect. The holdout overlay uses 2,048 sampled points per direction and a frozen margin. These local flags serve a different purpose from a relative screen across specimens. |
| `regional_quality`, `regional_joint_surface`, `regional_protected_capture`, `regional_fit` | Patch-specific comparisons, guide checks and protection outside a marked region use restricted support, directions or tolerances. Substituting a global P95 could hide local damage. |
| `anatomy_retention_material`, `regional_warm_support`, `reference_fixed_shooting`, `ordinary_field_quality`, `cohort_field_quality` | Displacements of corresponding material points check preservation or numerical integration. Sliding along a surface can move corresponding points while keeping closest-surface distances small. |
| `reference_validation_synthetic`, `reference_sensitivity_assessment` | Ordered vertex displacements test recovery of known correspondences or changes between homologous atlas templates. Replacing these with closest-point distances would discard the known correspondence. |
| `reference_calibration_metrics`, `screening_detail`, `mesh_quality` | Absolute log triangle-area ratios measure distortion. Screening proxies are checked at vertices and face centres, including the maximum deviation. Mesh validity and self-intersection checks address additional failure modes. |

Two stand-alone tools also report reconstruction errors. The retrospective
[`compare_pilot_strategies.py`](../tools/compare_pilot_strategies.py) uses
8,192 points per surface, two independent evaluation seeds (2026121501 and
2026121502) and the largest directional P95 across repeats as a percentage of
the original diagonal. Its regional masks select subsets of the whole-surface
samples, with a minimum of 32 points per direction and repeat. Keep this
held-out evaluation independent of the pilot's selection samples.
[`probe_reference_multiresolution.py`](../tools/probe_reference_multiresolution.py)
uses separate directional point-to-triangle P95s alongside known synthetic
correspondence and peak errors. Its benchmark tests a different hypothesis.

## Screening, records and comparisons

* `registration_screening.inspection_threshold` and `desktop/registration_release`
  use the absolute specimen residuals across the complete atlas cohort. The
  screen flags values strictly above Q3 + 1.5 × IQR using linear quartiles.
  Below four specimens there is no fence and all require inspection. A
  recorded concern can also require review. An unflagged specimen can still
  be unreviewed. Percentages of the target diagonal are additional outputs.
* `desktop/atlas_qc` and `desktop/reference_result_review` distinguish saved
  nearest-vertex evidence from the new metric. `desktop/qc_recalibration`
  also selects up to two low-residual specimens rated plausible as controls
  for recalibration. These choices can differ between protocols.
* `scientific_report` records the metric, absolute values and decisions for
  the full atlas cohort, including any specimens excluded from a later PCA.
  `atlas_comparison` reports a median and P95 **across specimen residuals**.
  Its highest-decile overlap is descriptive and uses a separate rule from
  the Tukey fence. New exports omit paired residual arithmetic and overlap
  when the metric definitions differ. For matching protocols, check units,
  scaling and target identities before interpreting differences.
* Archived Modern Engine results report their original attachment residuals.
  The Deformetrica attachment objective, optimizer stopping tests and
  morphospace stability checks retain their own definitions and units.
  Registration QC alone cannot establish convergence or validate anatomy.
