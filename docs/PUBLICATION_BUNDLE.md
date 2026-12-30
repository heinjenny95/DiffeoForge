# Verified publication bundle

Status: **implemented immutable export; no automatic raster or video claims**

`publication-export` operates on a saved, independently verified Deformetrica
atlas or archived Modern result. It does not run optimization,
refit PCA, modify a source result, or edit a presentation graphic.

The bundle can document an incomplete atlas. In that case the index, README,
figure captions and scientific report identify the stop and label the results
as diagnostic. File verification alone does not establish convergence.

The default destination is an absent sibling named `<run>-publication`. The
export contains:

- a newly composed and verified scientific atlas report;
- every verified source SVG exposed by result review;
- open CSV, JSON, and text tables/evidence exposed by result review;
- the estimated template and available mean/positive/negative PCA endpoint VTKs;
- a figure-caption CSV, a script-free HTML index, and a plain-text boundary note;
- a recursive exact-file inventory with byte counts and SHA-256 hashes.

Subject reconstructions remain in the verified source run by default because a
large cohort can make a handoff unnecessarily large. The CLI flag
`--include-reconstructions` explicitly includes their verified VTK copies.

The mean shape and PC endpoints must come from the exact PCA bundle selected
for the report. This also applies to the shared Shooting output directory in
runs without a QC-selected cohort. If the source differs, export stops before
copying any files. Keep separate Shooting results for different analyses.

```powershell
diffeoforge publication-export C:\study\runs\atlas-v50
diffeoforge publication-verify C:\study\runs\atlas-v50-publication
```

Optional sensitivity, template-robustness, fixed-template holdout, PCA-stability,
and researcher-decision evidence can be supplied with the same paths accepted by
`scientific-report`. The nested report binds those sources by hash and marks
missing evidence as unassessed.

## Before sharing files

Keep the verified bundle with the study. It contains local paths used to
locate the original evidence. Check these files in particular.

- `publication-manifest.json`
- `scientific-report/scientific-report-manifest.json`
- `scientific-report/scientific-report.json`

The preflight and terminal HTML reports can also show account names in
absolute paths and the saved configuration. Offline reports can still
contain private information.

Copy only the files cleared for distribution into a separate directory.
Check project and specimen names in tables, plots, mesh headers, filenames
and supplementary material. Confirm data permissions separately. Editing
the evidence in place invalidates its hashes. A selection of files cannot
be verified as the complete original bundle.

## Why SVG remains canonical

The verified plots are copied byte-for-byte as open, resolution-independent SVG.
DiffeoForge does not silently choose journal DPI, physical dimensions, font
substitution, colour profile, or a background when rasterizing. Those are
publication decisions, so automatic transparent PNG export remains deliberately
unclaimed until an explicit, reproducible raster profile is implemented.

Likewise, positive and negative PCA endpoint meshes do not constitute a sampled
diffeomorphic path. DiffeoForge therefore does not interpolate them into a video
and label that result a deformation animation. A future video export must consume
an inventoried time-resolved Shooting/flow artifact.

## Verification

`publication-verify` rejects symbolic paths, missing or additional files, changed
bytes, an altered manifest/sidecar, a changed nested scientific report, or changed
source evidence. It then reverifies the source atlas and its analysis bundle. A
successful check is reproducibility evidence, not biological validation.
