# DiffeoForge

**From 3D surface meshes to reviewed deformation atlases and shape analysis.**

DiffeoForge helps morphology researchers prepare meshes, place homologous
landmarks, review initial alignment, test fits in a guided pilot, and explore
atlas-derived shape variation. The desktop interface and command line share
reproducible configurations and recorded scientific decisions.

> **Pre-alpha research software.** Independent scientific validation is
> pending. New fits and atlases require a separate Deformetrica 4.3.0
> backend. Completed results from the retired Modern engine remain
> available for inspection. See the [validation strategy](docs/VALIDATION_STRATEGY.md).

![Visualization using public synthetic example meshes](docs/images/visualization-synthetic.png)

*Source-interface preview with synthetic meshes and illustrative scores.
Source features and an installed package can differ.*

## Start here

**First time using DiffeoForge?** Follow the [seven-step desktop
walkthrough](docs/PUBLIC_REFERENCE_WALKTHROUGH.md) with the
[public synthetic example](examples/synthetic/README.md). Select the
`meshes` folder, enter `subject-*.vtk` as the file pattern and select
`template.vtk` separately. You should see five subjects and one template.
You can inspect the meshes and alignment before setting up the backend.

| Your goal | Where to go |
| --- | --- |
| Install and check the desktop | [Windows and macOS](docs/DESKTOP_INSTALLATION.md) |
| Learn the desktop workflow | [User guide](docs/USER_GUIDE.md) |
| Compare stopping times on one atlas trajectory | [Joint stopping rules](docs/INDEPENDENT_STOPPING.md) · [Analyse a saved state](docs/SNAPSHOT_ANALYSIS.md) |
| Set up the desktop from a checkout | [Run from source](#run-from-source) |
| Run a first command-line example | [First-run workflow](docs/FIRST_RUN.md) |
| Understand template, landmarks and alignment | [Input guidance](docs/USER_GUIDE.md#prepare-and-align) |
| Review or correct a pilot fit | [Pilot decisions](docs/USER_GUIDE.md#test-the-pilot) |
| Find saved files or reopen a run | [Results folder](docs/USER_GUIDE.md#find-your-results) · [Existing results](docs/USER_GUIDE.md#existing-results) |
| Choose a shape-space method | [Short method guide](docs/USER_GUIDE.md#understand-shape-space-methods) |
| Analyze exported data in R | [R and geomorph handoffs](docs/R_EXPORT.md) |
| Select files for a paper | [Before sharing](docs/PUBLICATION_BUNDLE.md#before-sharing-files) |
| Check implementation and qualification | [Continuity](docs/DEVELOPMENT_CONTINUITY.md) · [Roadmap](ROADMAP.md) |
| Report a problem or propose an improvement | [Issue chooser](https://github.com/heinjenny95/DiffeoForge/issues/new/choose) |

## The workflow

1. **Data & engine** — Validate the meshes, choose an initial template and
   units, then review alignment. Place or import landmarks if needed.
2. **Parameter setting** — Compare Current and Varifold on pilot specimens.
   Try automatic correction or mark areas interactively. Check how well
   the shared settings preserve the individual fits.
3. **Review parameters** — Check the cohort, starting method, stopping
   criterion and iteration limit before committing to the full run.
   New joint production atlases default to **Morphospace stability** with
   **No joint iteration limit** selected. Clear it to set a cap.
   This rule assesses changes in pairwise shape distances.
   **Deformetrica convergence** and **Gradient convergence** also offer
   **No joint iteration limit** as an explicit choice.
   Inspect the actual stopping reason and the surface fits separately.
4. **Compute atlas** — Start the reviewed run, follow progress and check
   why the optimizer stopped.
5. **Visual quality review** — Compare reconstructions with their originals
   and record which specimens to include in the analysis.
6. **Results & PCA** — Check the included specimens and scores. Choose
   **Open results folder** for the files from this run. Keep the whole
   project to reopen or continue the analysis.
7. **Visualization** — Explore scores, PC shapes, maps and movies. Export
   media or separate data packages for base R and geomorph.

## Run from source

The source package requires Python **3.11 or newer**. For the desktop, use
Python 3.12 to match the desktop CI environment. From the repository root,
create a virtual environment and activate it in your shell.

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

```bash
# macOS or Linux
python3 -m venv .venv
source .venv/bin/activate
```

In the activated environment, run these commands to install the desktop,
check the version and start the interface.

```sh
python -m pip install -e ".[desktop]"
diffeoforge --version
diffeoforge-desktop
```

Before computing a pilot or atlas, configure and verify the
[Deformetrica backend](docs/REFERENCE_BACKEND.md). The Windows desktop
workflow uses a separate WSL environment. For packaged builds, check the
[Windows distribution scope](docs/DESKTOP_DISTRIBUTION.md). A source
checkout can differ from an installed test build.

## Methods and interpretation

- **Alignment** — Homologous landmarks guide orientation. Explicit size policies
  distinguish shape-only analyses from size-and-shape analyses.
- **Surface fitting** — Current and Varifold compare surfaces. The atlas
  attachment term excludes prealignment landmarks.
- **Shape space** — The default reference analysis uses the fitted LDDMM tangent
  metric. Cartesian PCA, PCoA and nonlinear alternatives are labelled separately.
- **R handoffs** — Saved atlas scores retain their recorded metric and signs.
  geomorph receives supplied landmark coordinates for a separate analysis.

Read [production numerics](docs/PRODUCTION_NUMERICS.md),
[surface atlas methods](docs/PRODUCTION_METHODS.md),
[reference PCA methods](docs/REFERENCE_PCA.md),
[alignment policies](docs/PROCRUSTES_ALIGNMENT.md),
[scientific reporting](docs/SCIENTIFIC_ATLAS_REPORT.md) and the
[bibliography](docs/MANUSCRIPT_REFERENCES.md) before interpreting results.
Screenshots and numerical checks do not approve anatomy, inclusion or PCA.

## Citation

Use the [software citation](CITATION.cff) and report the exact version you
ran. For a source checkout, also record the commit with `git rev-parse HEAD`
and describe any local changes. Cite the Deformetrica version used for
fitting separately.

Use the citation file from the version you ran. A regenerated HTML
report identifies its own generator, which may be newer than the fit.
Keep the [original packages and receipts](docs/RELEASE_ARTIFACTS.md)
with the study record.

## Contribute

Usability reports, documentation, reproducible bugs and methodological discussion
are welcome. Start with an [issue](https://github.com/heinjenny95/DiffeoForge/issues/new/choose)
and follow the [contribution guide](CONTRIBUTING.md). Use synthetic or licensed
public reproductions.

```bash
python -m pip install -e ".[desktop,dev,sbom-builder]"
ruff check .
pytest
python -m build
```

See the [architecture](docs/ARCHITECTURE.md),
[engineering reference and documentation catalogue](docs/ENGINEERING_REFERENCE.md),
[release checklist](docs/RELEASE_CHECKLIST.md) and [AI usage](AI_USAGE.md).

## Data and license

Keep unpublished meshes, specimen-level results, checkpoints, sensitive metadata
and credentials out of issues and commits. Public test data need appropriate
provenance and redistribution rights.

The [MIT license](LICENSE) covers the DiffeoForge source. Deformetrica 4.3.0
has a [separate INRIA Non-Commercial License](docs/decisions/0008-managed-reference-runtime.md#context)
for educational, research and evaluation use. Third-party components and
datasets retain their own terms.
