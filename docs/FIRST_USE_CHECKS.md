# First-use checks for the 1.0.0 candidate

Start with the [illustrated walkthrough](PUBLIC_REFERENCE_WALKTHROUGH.md)
and the [public example](../examples/synthetic/README.md). Use a new project
and a clean application profile for each route. Keep the example inputs
unchanged. Record the source commit, package hash, operating system,
backend version and whether the run used CPU or GPU.

## What was exercised on dev297

The development check used the Windows Qt application in an isolated
session with offscreen windows and Deformetrica 4.3 on a WSL CPU backend.
The stages below include separate runs and a reopened example. The example
contains five synthetic ellipsoids and an initial template.

| Check | Observation |
| --- | --- |
| New project | Input checks recognised four landmarks. All six surfaces appeared in alignment review. Approval remained explicit. |
| Guided pilot | Current and Varifold both ran for the first selected specimen. Reopening showed the comparison awaiting review. Later pilot decisions were covered by regression tests. |
| Manual route | Skipping the pilot required a specific method. The desktop ran a direct Current atlas with a limit of 100 and tolerance of `1e-4` through to visual review. |
| Native comparison | For a separate single-thread example, running the same staged XML directly reproduced the control points, momenta, residuals, template and five reconstructions byte for byte. |
| Reopened results | All five reconstructions were inspected in two views. The example produced PCA scores and a three-component gallery. File checks covered 63 result copies and 53 ZIP entries. |
| Recovery and export | Regression tests exercised cancellation, interrupted runs, guided project discovery, duplicate run names, and export destinations with missing extensions or existing files. |

These observations apply to the example and configuration above. They do
not establish anatomical validity or performance on research meshes.

## Repeat before the freeze

- [ ] Install the integrated build on each supported clean system. Record
  backend setup, diagnostics and the first action that fails, if any.
- [ ] Ask a new user to follow the walkthrough unaided. Record where they
  hesitate, the control they expect, and whether they can find the outputs.
- [ ] Complete the guided route with a reviewer. Check individual decisions,
  shared settings, joint review, time resolution and the handoff to the atlas.
  Reopen between stages and verify the saved decisions and active model.
- [ ] Repeat the manual route. Check the recorded stop reason, inspect all
  required surfaces and compare the exported subject list with PCA inclusion.
- [ ] On disposable examples, cancel safely, resume a saved run and test
  recovery from a known stopped fixture. Verify that prior results survive.
- [ ] Repeat relevant backend and GPU checks on supported hardware. Record
  differences and investigate their effect before accepting the build.
- [ ] Attach the review record and final package inventory to the
  [release checklist](RELEASE_CHECKLIST.md). Keep independent first-use
  review, scientific validation and distribution approval separate.
