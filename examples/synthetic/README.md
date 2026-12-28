# Synthetic ellipsoid cohort

This directory contains the reproducible, openly licensed miniature surface
dataset used by the DiffeoForge example configuration and automated tests.

## Open in the desktop

The files are ready to use. Keep this folder together and choose a separate
empty project folder for the [seven-step walkthrough](../../docs/PUBLIC_REFERENCE_WALKTHROUGH.md).

| Data & engine | Select |
| --- | --- |
| Mesh folder | `meshes` |
| File pattern | `subject-*.vtk` |
| Template | `meshes/template.vtk` |
| Coordinate unit | Unitless |
| Landmarks → Select file | `landmarks.csv` in this directory |

Expect five subjects, one template and four corresponding points on each
of the six surfaces. Use the supplied landmark file to preview alignment.

## Dataset

The cohort consists of one template and five subjects. Every surface is a
closed triangular mesh with 162 points and 320 faces. The meshes share an
icosphere base topology, then receive different deterministic smooth scaling,
bending, twisting, bulging, and translation transforms. Coordinates are
unitless.

`landmarks.csv` contains four known corresponding mesh vertices per surface,
labeled `a` to `d` (zero-based vertex indices 0, 40, 80, 100). These are artificial
generator correspondences, not anatomical landmarks. Coordinates exactly match
the committed VTK files; a regression test checks their identity and successful
GPA preview. This table is also dedicated to the public domain under CC0 1.0.

## Verify the meshes

To check the committed meshes and manifest without writing files, run this
from the repository root.

```bash
python examples/synthetic/generate_dataset.py --check
```

`meshes/dataset-manifest.json` records the construction parameters and SHA-256
digest of every VTK file. No random values, external data, or third-party
geometry libraries are used.

For a fresh copy, run `python examples/synthetic/generate_dataset.py --output new-meshes`
with an unused output folder. The generator writes meshes and a manifest.
The landmark CSV is supplied separately.

The dataset is intended for installation checks, preflight tests, integration
tests, tutorials, and future numerical regression fixtures. It is deliberately
small and biologically meaningless; it must not be presented as evidence of
scientific validity or performance on empirical anatomy.

The generated dataset is dedicated to the public domain under CC0 1.0. See
[LICENSE.md](LICENSE.md).
