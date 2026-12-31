# Live previews in the pilot and atlas

The shared transfer compares the approved reconstruction to the current
fit. The next step fits the original specimen. The left pane is bound to
the saved approval for that specimen. A missing or mismatched approval
cannot substitute a different fit. Turning off **Live preview** releases
the current request. The stored comparison remains available during the
two-step check.

During the joint pilot the left pane shows the current template. The
right pane shows the selected specimen's reconstruction, with the original
in orange. Both panels use the same camera and physical scale. Changing
specimens clears the previous mesh immediately. The next accepted snapshot
must match the new request and specimen. The iteration counter for each
fixed-basis initialization is separate from the joint counter.

## Full atlas

During individual initialization, the display follows the one active
specimen and its fixed template. During joint fitting, the optimizer uses
the whole cohort. The preview shows the shared template above up to four
reconstructions. All views share the same camera and physical scale.
**Enlarge** puts one reconstruction beside the template. **Back to overview**
restores the other tiles. Both views keep updating. **Overlay originals**
toggles the orange target meshes. These controls reuse the same data.

All specimens appear for cohorts of four or fewer. For larger cohorts,
the desktop compares aligned, size-normalized surface descriptors once
per preview request. Starting with the specimen farthest from the mean,
it repeatedly adds the specimen farthest from its nearest selected example.
Ties favour atlas order. The selected specimens stay in atlas order across
snapshots. This gives geometric contrast without assigning biological
groups or ranking reconstruction quality.

To bound work, the descriptor pass requires at most 128 specimens, 64 MiB
of meshes, one million triangles in total and 200,000 per mesh. If the pass
is unavailable, selection uses relative bounding-box dimensions, which
can miss local shape differences. If these are unavailable or identical,
the first four specimens appear. Hover over the iteration for the basis
of selection. The display samples up to 6,000 triangles per surface.

The observer collects the selected endpoints during one gradient evaluation.
Only after acceptance can the background writer publish a complete snapshot.
An incomplete or mismatched set never replaces the previous snapshot.
The iteration above the meshes identifies that snapshot. The logged iteration
and objective below it can advance independently.

## Time resolution

The time-resolution comparison uses completed integrations from the
existing check. Its three views share vertex indices and camera controls.
Select **Overlay first grid** to compare the same material surface across
time grids. Changing specimens or hiding the view never runs another
integration.

## Display quality

The pilot live fit preview offers three display budgets per surface. Choose Light
(1,600 triangles), Balanced (6,000) or Detailed (16,000). Balanced is the initial
selection for a supported new trial. The choice remains available across the
pilot's candidates. The label reports the actual triangles shown for the fit and
target, which can be below the chosen maximum.

Changing resolution prepares a new display request in the background and keeps
the last snapshot visible until the replacement arrives. That old image remains
labelled with its own accepted iteration. Each request has a distinct identity;
late frames or late cleanup from another resolution cannot replace or retire the
current view. A new resolution can display the same accepted iteration. Camera
orientation, zoom and the optional sampled control-point display are retained.

## Bounded observation

Both layers are reduced once per request. Every displayed source point retains
its exact index into the native material grid, so later snapshots sample that
same material directly from an already computed accepted endpoint. The scientific
mesh, objective, optimizer, iteration budget and numerical checks are unchanged.

The native observer still publishes at most once every 20 seconds, with one
background writer and a short viewer lease. It skips frames when busy or hidden.
Requests and frames have explicit byte/point ceilings. Higher detail increases
display preparation, sampled data transfer and rendering work; it is not a
guarantee of zero runtime overhead. Light remains available on slower machines.
This is a progress display; the separate final quality review determines fit
suitability.

## Existing runs

Supported single-specimen trials use version 2. Already declared version 1
trials keep their exact original protected publisher and their Light budget.
The selector explains this limitation and disables the unsupported choices for
that run. A preferred higher setting is restored for a subsequent version 2
trial. No saved or running manifest, engine script or numerical contract is
upgraded in place to enable a display setting.

New joint pilot trials use version 4 and newly prepared desktop atlases use
version 5 with the supported single-process Deformetrica 4.3 gradient-ascent
backend. Existing version 3 and 4 atlases retain their single-specimen
observers, including on resume. The observer
samples the selected endpoint and template from the same accepted gradient
evaluation. Rejected line-search proposals do not enter the preview.
The run checks the backend source, ordered subject IDs, geometry and
request identity. If the observer is unavailable, numerical work proceeds.
The resume hook requires the same protected observer. Previously
prepared runs without it, final-export-only recovery and unsupported
optimizers cannot supply a new joint preview.

## Verification

Tests cover exact source-index sampling, bounded geometry and frame decoding at
each tier, protocol and generation mismatch rejection, protected input changes,
legacy publisher identity, active-request leases, and nonblocking accepted-state
observation. Qt journeys cover same-iteration resolution changes, retained last
snapshot and camera, late-frame rejection, local control-point toggling and
explicit legacy limits.

Two version 5 checks used five synthetic ellipsoids, six iterations, one
CPU thread and Torch kernels in Deformetrica 4.3. Each pair used the same
settings with the observer on and off. All exported model and flow files
matched byte for byte within each pair. The table also compares each first
accepted snapshot with a separate one-step export, using all 810 points
of the template and four displayed reconstructions.

| Test | Matching export files | Largest absolute coordinate difference in model units |
| --- | ---: | ---: |
| Current, float32, 10 time points | 59 of 59 | < 6 × 10⁻⁸ |
| Varifold, float64, RK2, 13 time points | 74 of 74 | 0 |

These short CPU tests do not measure overhead on a large GPU run.

## Timing checks

The dev298 timings below predate the four-specimen display and measure
the earlier single-specimen display. The comparison used public synthetic ellipsoids (320 triangles
each), the Windows Qt renderer with windows kept off screen and a
single CPU thread in Deformetrica 4.3 under WSL. Each pair used the same
inputs. Pair order alternated to reduce the effect of startup and system
load. The table gives mean wall times in seconds.

| Work measured | Pairs | Without preview | With preview |
| --- | ---: | ---: | ---: |
| Joint atlas, five specimens, tolerance 10⁻⁴ | 4 | 28.724 | 28.794 |
| Joint atlas, same specimens, tolerance 10⁻⁶ | 2 | 57.597 | 56.954 |
| Fixed-template fit with a saved comparison surface | 4 | 7.768 | 7.720 |
| Five specimens on three time grids | 2 | 6.072 | 5.883 |

Fit timings include native launch through final export. They exclude run
preparation and subsequent review. The atlas control had no publisher.
The fixed-template control had no viewer request. This second test measures
the two-pane display for a single fit within the shared workflow. The grid
test includes integrations at 10, 19 and 37 time points and distance checks.

The eight runs at 10⁻⁴ stopped at iteration 46. The mean changed by
+0.24% and individual pairs ranged from −0.25% to +1.17%. The four runs
at 10⁻⁶ reached the 100-iteration test cap. Both enabled runs at this
tolerance showed Balanced snapshots at iterations 1, 41 and 79. The
shorter fits each displayed one snapshot. All nine atlas output files
matched byte for byte within each tolerance. The single-fit runs matched
on five files and the grid checks returned identical values for all 15
measurements. The variation between runs precludes a speedup claim.

### GPU stress check on dev299

Eight WSL CUDA runs on an RTX 4080 used five synthetic surfaces and a
template, each with 5,120 triangles after two subdivisions and a small
sinusoidal perturbation. Each series ran off, on, on, off with Varifold.
The Windows Qt panel switched from specimen 1 to 4 after the first frame.
Times are mean execution seconds for two runs per setting, excluding
preparation. Other CPU tests ran concurrently.

| Tolerance | Stop iteration | Preview off | Preview on | Frames per enabled run |
| --- | ---: | ---: | ---: | ---: |
| 10⁻⁶ | 24 | 25.59 s | 26.69 s | 1 |
| 10⁻⁸ | 82 | 92.69 s | 85.54 s | 4 |

Within each series the nine checked atlas artifacts matched byte for byte.
The two series differ in the direction of their timing changes. This sample
cannot establish a general overhead or speedup. Larger meshes, active camera
movement and competing GPU jobs need separate measurements.
