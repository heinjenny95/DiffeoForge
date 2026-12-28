# Quantitative atlas comparison

Compare two verified atlases from the same cohort. For example, compare a
direct start with initialization from individual fits. The comparison can
also read verified results from the retired Modern engine.

```powershell
diffeoforge atlas-compare C:\path\to\first-run C:\path\to\second-run `
  --first-label "Direct start" `
  --second-label "Individual fits" `
  --output C:\path\to\comparison
diffeoforge atlas-compare-verify C:\path\to\comparison
```

Both complete sources are independently verified. The immutable comparison contains:

- optimizer completion/convergence and runtime evidence for each run;
- separate residual median, p95, and maximum summaries;
- paired per-subject lower and equal counts for comparable residuals;
- Jaccard overlap of the upper 10% inspection priorities for those paired results;
- corresponding-vertex template RMS, p95, and maximum displacement when topology matches;
- paired sign/rotation-invariant PCA CKA and score-distance rank correlation;
- a tidy subject-residual CSV plus machine-readable and human HTML reports.

## Reading version 0.4 comparisons

Version 0.4 uses [reversible CSV text escaping](REFERENCE_PCA.md#reading-pca-table-labels).
If a run label duplicates a fixed heading such as `subject`, both residual
columns use `first_residual[<label>]` and `second_residual[<label>]`.
The original run labels remain in the comparison JSON. Versions 0.1–0.3
retain their original CSV format during verification.

The subject CSV sorts names case-insensitively and uses the exact spelling
to break ties. If one atlas lists `A.vtk` and the other lists `a.vtk`, the
CSV keeps both rows in that order. The names remain distinct for pairing.

The two residual columns and summaries retain their source units. Each
Deformetrica atlas uses its recorded registration metric. Newly screened
atlases use [point-to-surface P95](ATLAS_SURFACE_QC.md). Earlier screens
retain their nearest-vertex proxy. The CSV includes the metric identifier
and any available directional surface measurements, target diagonal and
percentage. The JSON records the full distance definition. Paired residuals
and overlap require matching definitions.

Archived Modern runs report an attachment residual. Pairing requires the same specimen set
and measurement. Modern pairs also require matching attachment type, kernel
width and coordinate units. If pairing is unavailable, the CSV leaves the
difference blank and gives the reason. No subject counts toward both a tie
and a lower residual.

Template displacements require matching ordered topology. These displacements
and paired distance differences use the first atlas's units, converting the
second from micrometers, millimeters, centimeters or meters where needed.
Unitless coordinates can only be compared with unitless coordinates. Unknown
units block distance comparisons. PCA stability has separate cohort and
feature-space checks. The report selects no automatic winner.

For versions 0.1 and 0.2, the verifier uses the archived row order only to
resolve ties in the case-insensitive sort. It regenerates all CSV cells from
the verified sources and checks the exact file hashes without modifying the
archive. Their original calculations can contain overlapping
tie counts or differences in incompatible units. Version 0.1 may also
compare incompatible metrics or quote negative values. Generate a new
comparison in a separate directory before interpreting those results.
