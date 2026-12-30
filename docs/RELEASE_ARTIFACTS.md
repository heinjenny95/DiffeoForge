# Retaining the preprint and journal packages

Keep the commit and the actual files together. A version string alone cannot
identify a local build. Work in a fresh checkout of the reviewed commit with an
empty distribution directory. Use Python 3.11 or later with Git, the project
and its `dev` dependencies. Record the OS, interpreter and build tools.

## First build

Run these commands at the root of the trusted checkout. Replace the wheel
placeholder with the one file produced. Store the JSON outside the checkout.

```text
git status --porcelain
git rev-parse HEAD
python -m build
python tools/verify_wheel.py dist/<wheel>.whl
python tools/verify_release.py dist --save ../release-files.json
```

Start only with empty status output. Run both verifiers before installing
or unpacking. The second compares the source distribution with the committed
Git tree, including public test and reference data. Only the repository files
listed in `REPO_ONLY` are omitted. It also checks the wheel against the source
files, verifies every RECORD entry, checks dependencies, extras and entry
points and compares the package version with the citation. Preserve the JSON
separately. The verifier refuses to replace an existing record.

For a reproducibility check, repeat in another clean checkout. Use the same
build tools. Compare the extracted files separately if the archives differ.
The ZIP host field can make a Windows wheel differ from one built on Linux
even with identical files. Keep the original distributed bytes and digest.
Rebuilding does not replace retaining the files.

## Citation and run provenance

Retain the candidate's `CITATION.cff` with the source archive. Check the
author list with the maintainers and confirm the exact version against
the installed application. Cite the Deformetrica version used for the fit
separately. Include a release DOI only after it resolves to the retained
version. A DOI for the paper identifies a different work.

Record which build computed each run, its backend, the run ID and the
input, configuration and output hashes. If a later build renders an HTML
report for that run, record the generator separately. Keep the original
run directory and manifests intact. Review a separate selection of files
[before sharing](PUBLICATION_BUNDLE.md#before-sharing-files).

## Before submission

Retrieve the same reviewed checkout, the retained JSON and the original
source archive and wheel. Put the pair alone in a directory and run

```text
python tools/verify_release.py dist --match ../release-files.json
```

A different commit or a changed archive fails this check, even if all extracted
files match. Investigate the discrepancy and record any approved correction
with its affected tests. Do not regenerate the receipt to silence a mismatch.

This check covers the Python artifacts. It does not authenticate the provenance
of the retained JSON or validate the numerical results. Check the installed
desktop packages separately using the [platform procedure](PLATFORM_REHEARSAL.md)
and [desktop inventory](DESKTOP_NOTICE_RECONCILIATION.md). Retain the approved
installer hashes, signatures, test results and [release record](RELEASE_CHECKLIST.md)
alongside the Python files.
