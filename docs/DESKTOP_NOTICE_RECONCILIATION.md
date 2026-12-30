# Desktop notice reconciliation

Run this offline check on the trusted PyInstaller build host before discarding the
work directory, package overlay, source tree or virtual environment. Preserve the
inputs read-only and use the exact packaging interpreter. The tool reads archive
metadata and build paths. Never use downloaded or otherwise untrusted build trees.
It does not launch the frozen application.

## Run

From the checkout with DiffeoForge importable, supply the one-folder application
directory, the corresponding evidence folder and the PyInstaller work folder
containing `COLLECT-00.toc`, `PYZ-*.pyz` and their tables. Use the three SHA-256
values from the separately retained build record. Set the output to a new file
outside the bundle. Omit the overlay argument only for builds without an overlay.

```powershell
$env:PYTHONPATH = "$PWD/src"
python -B tools/reconcile_desktop_notices.py $bundle $evidence $work `
    --overlay $overlay --freeze-sha256 $freezeSha `
    --dependency-sha256 $dependencySha --sbom-sha256 $sbomSha `
    --output $report
```

A nonzero exit indicates a failed check. Retain the diagnostics and resolve
inconsistent evidence before using a report. A zero exit means an inventory is
available for review. Every report leaves `release_authorized` false.

## Review

1. Confirm the commit, input hashes, file count and embedded archive counts.
   The freeze and SBOM verifiers check their original scopes. Each collected
   source must match the corresponding frozen bytes. Every embedded PYZ must
   match a retained archive by digest and its source table by module names.
   Python source ownership uses the retained paths and available wheel RECORD
   hashes. The tool cannot reconstruct the compiled bytecode from those hashes.
2. Investigate `outside_sbom`, `declared_without_direct_match`, `unassigned`,
   `shared_records` and `missing_record_digest`. Shared paths can appear under
   multiple distributions. Namespace packages can lack a source path.
   A module or file count alone cannot identify a library's upstream authors.
   Additional package versions come from the retained environment.
3. Inspect `without_source_text`, `observed_without_exact_text` and
   `bundled_notice_candidates`. The search uses filenames and exact content
   digests. Missing files listed as notice candidates in a wheel RECORD cause
   failure. A wheel without any such entries is a review gap. Verify the
   contents, upstream version and coverage of each candidate manually.
4. Review the interpreter, bootloader, native and vendored libraries, fonts,
   installer, backend and platform-specific packages separately. Record the
   evidence and review decision for each artifact. Repeat for every new build.

Check both `observed_without_exact_text` and `partially_matched_texts`.
The latter lists unmatched paths for packages with some matching texts.
A bundled font notice can match while the library's own licence is absent.

Keep the JSON in private build evidence. The report inventories names, module
paths and hashes without copying the candidate texts or editing the SBOM.
