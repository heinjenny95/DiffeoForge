# Post-PCA subject metadata

The metadata join accepts verified Deformetrica PCA bundles and archived
Modern PCA bundles.

DiffeoForge joins taxonomic, sex, body-size, locality, or other subject variables only
after the unsupervised atlas PCA has been verified. Metadata never enter atlas fitting,
surface attachment, or PCA-axis estimation.

```powershell
diffeoforge pca-metadata C:\path\to\pca-bundle C:\path\to\metadata.csv `
  --id-column subject `
  --output C:\path\to\pca-metadata
diffeoforge pca-metadata-verify C:\path\to\pca-metadata
```

The ID column must match every verified PCA subject label exactly and uniquely. This
fail-closed join prevents silent row shifts, filename truncation, or accidental mixing of
cohorts. Other fields may contain blank values.

DiffeoForge classifies fully numeric columns as continuous, low-cardinality text columns
as categorical, and high-cardinality text as identifiers. It exports:

- `joined-pca-metadata.csv`, a tidy score/metadata table for R or Python;
- `categorical-group-summary.csv`, group counts and per-PC mean/standard deviation;
- `continuous-pc-associations.csv`, complete-case Pearson and Spearman correlations;
- `pca-inspection-priorities.csv`, a robust upper-tail score-radius inspection aid;
- PC1–PC2 SVGs for each continuous or categorical variable when both axes exist;
- a human HTML report and machine-readable analysis with exact source hashes.

Version 0.4 records the exact CSV heading for each input column, including
the specimen ID, in `metadata.joined_csv_headers` in `metadata-analysis.json`.
Use those headings directly as keys with `csv.DictReader`. PCA scores retain
`PC1`, `PC2` and subsequent component names even when the summary is limited
to fewer components. An ID column named like a component becomes `subject_id`.
Metadata variables matching component names, `subject_id` or `subject_label`
gain a `metadata:` prefix, repeated until the name is free.

Text uses the [reversible PCA table encoding](REFERENCE_PCA.md#reading-pca-table-labels).
The join preserves whitespace in nonblank headings, specimen IDs and text
values. Whitespace-only fields still count as missing. The writer checks
header order, text and numeric values by reading the CSV back. Versions
0.1–0.3 retain their original formatting and trimming rules during verification.
To resolve ambiguities in a historical CSV, export again to a new directory
using the verified PCA and the original metadata.

Version 0.2 preserves signed numeric fields, including scores, group statistics,
continuous metadata and correlations. Blank numeric values stay empty. The
writer reads these cells back to check numeric precision. Spreadsheet formula
protection still applies to text and headings. Version 0.1 files are verified
using their original formatting. For numeric import of those older results,
generate a new export in a separate directory.

Version 0.3 keeps distinct spellings such as `A` and `a` in separate groups.
It sorts categories by Unicode casefolded text, breaking ties by the original
spelling. The tables and legends use the same order. Reordering source rows
changes the source CSV hash while preserving the subject join and plot order.
For versions 0.1 and 0.2, verification uses the recorded order only for ties
in the casefolded text and recomputes all values and files from the sources.

With one retained PCA component, the HTML report explains why a scatter plot
is unavailable. The PC1 scores, group statistics and associations remain in
the CSV tables. The metadata command's `--components` option limits the
summary tables only. A source PCA with two or more components still provides
a PC1–PC2 plot when the table limit is one.

Each linked SVG must contain a plotted point for every subject. If an older
one-component report contains empty graphics, run `pca-metadata` again with
the same PCA and metadata CSV, choosing a new output directory. This leaves
the original report intact and requires no new atlas fit.

No automatic hypothesis-test p-values or cluster labels are produced. Group summaries,
correlations, and PCA-radius flags are descriptive. The radius rule prioritizes visual
inspection; it is not a biological outlier definition or exclusion decision.

