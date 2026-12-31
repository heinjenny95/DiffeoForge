# Private-alpha build numbering

## v303 • joint atlas search and incomplete results

New production atlases with a version 3 stopping policy scale a trial that
would require an impossible objective gain. The search also moves away from
flat, losing trial steps. This changes possible optimization trajectories
while preserving the model, gradients, acceptance conditions, search budget
and stopping rules. The effective configuration records the proposal policy.
Previously prepared fits and their continuations retain their original search.

An exhausted line search now leaves an **Atlas incomplete** warning in the
desktop and new Results exports. Diagnostic surfaces and scores remain
available. Use a completed pilot to prepare a new atlas to use the fix.

## v302 • pilot review and progress

The final pilot screen offers **Finish pilot → atlas setup** after the selected
fit passes the required checks and visual review. A fit at the iteration limit
still records unconfirmed convergence. Refinement is optional. The previous
approved fit remains available after an interrupted refinement.

The live display identifies the current task, counts additional and total
iterations separately, and shows the time grids under comparison. It reports
the largest RMS, P95 and maximum vertex shifts across both comparisons and all
pilot specimens against the saved limits. Each shift is relative to that
specimen's bounding-box diagonal. The shared fit distinguishes active and trial
control points. The joint preview keeps the selected specimen across rejected
optimizer steps. These changes preserve the model, stopping rules and QC gates.

## v301 • integrated private build

This build combines the Phase 11.5 scientific baseline with the desktop,
packaging and reporting checks prepared for release. See the
[synthetic qualification](INDEPENDENT_STOPPING_VALIDATION.md) for the
tested source revisions and limitations. The [release checklist](RELEASE_CHECKLIST.md)
remains open. Biological validation and public distribution are separate decisions.

### Independent stopping and saved atlas states

Unreleased. New eligible joint atlases default to **Morphospace stability**
with **No joint iteration limit** selected. Users can impose a cap.
Existing bounded choices and limits for other rules remain intact.
The standard gradient threshold remains 1e-6 and is tracked in
parallel. A budget stop never certifies stability. This recommendation for
distance studies awaits biological validation.

New joint production atlases separate Deformetrica relative
gain, scaled gradient, two-window distance stability and fixed accepted
iteration counts. A passive observer retains the original joint state,
first hits and terminal state. The summary distinguishes measured hits,
incomplete histories and technical stops. The CLI can [reconstruct saved
states](SNAPSHOT_ANALYSIS.md) with separate inspection requirements.
Existing projects keep their recorded definitions. Retain the complete
run folder when moving a project. See [migration and comparison guidance](INDEPENDENT_STOPPING.md).
The [synthetic qualification](INDEPENDENT_STOPPING_VALIDATION.md) records
the tested defaults, paired endpoints and remaining operational risks.

## v149 — guided template and adaptive pilot decisions

v149 (`0.0.0.dev149`) recommends a starting template and a nonredundant pilot
subset, compares Current/Varifold on one target, handles visual ties/unfit results,
checks contrasting forms and retains the reviewed joint model for numerical
qualification. Saved comparisons are opt-in. See [scope and scientific limits](V149_GUIDED_PILOT.md).
Runtime `6df65f3` is installed; source/exact frozen/installed workflow and decoded
review-video checks pass after verified backup and idle guards. See
[delivery and remaining gates](V149_DELIVERY.md). Drive remains separately at v98.

## v146 — modal pilot review recording

v146 (`0.0.0.dev146`) clears completed comparison loading before its result
callback opens a modal fit viewer. This prevents review from being recorded at
1000× while retaining the requested 10× actions / 2× review / 1000× busy rates.
All 56 focused source cases pass, including decoded visible mesh content through
the actual asynchronous pilot opener. See [scope and cause](V146_MODAL_REVIEW_RECORDING.md).
The tested runtime is installed; exact frozen/installed callback-to-modal MP4
probes and preservation checks pass. See [delivery](V146_DELIVERY.md).

## v145 — pilot-specific review recording

v145 (`0.0.0.dev145`) restores 10× normal interaction, including paths and
landmarks, and records ready pilot fit evaluation at 2×. Calculation/loading
remain 1000×. This supersedes v144's broad 1× action rate after owner clarification.
See [scope and verification](V145_PILOT_REVIEW_RECORDING.md).
The tested Windows runtime is installed; see [delivery checks](V145_DELIVERY.md).

## v144 — real-time fit-review recording

v144 (`0.0.0.dev144`) records human review and decisions at 1× while keeping
calculation and loading phases at 1000×. Mode selection still follows workflow
tasks, and existing video/recovery timing is preserved. See
[scope and verification](V144_REAL_TIME_REVIEW_RECORDING.md).
The tested Windows runtime is installed; see [delivery checks](V144_DELIVERY.md).

## v143 — shared views and media comparison

v143 (`0.0.0.dev143`) applies named anatomical views across PCA, SD, heatmaps and
movies, reuses a warm interactive preview renderer, displays hovered specimen
IDs and adds individual/all comparison with shared movie playback and MP4 export.
Scientific results and original media are preserved. See
[scope and verification gates](V143_VISUALIZATION_VIEWS.md).
The tested Windows runtime `994e7be` is installed; see
[verified delivery](V143_DELIVERY.md).

## v142 — searchable completed results

v142 (`0.0.0.dev142`) replaces exact-folder opening with a searchable library of
recent/added projects and previously opened results. Deeply nested atlases,
optional trial fits and local display names keep folder naming out of the normal
opening path. Explicit selection retains full verification; scientific folders
are preserved. The tested Windows build is installed. See
[scope](V142_RESULT_LIBRARY.md) and [delivery checks](V142_DELIVERY.md).

## v141 — independent anatomical views for PCA glyphs

v141 (`0.0.0.dev141`) adds a large rotatable specimen preview and named shared
mesh views for Stage 7's 2D/3D PCA plots. Detailed image glyphs keep that selected
surface facing the reader as the PCA camera rotates; view-aware snapshots and
gallery exports retain exact scores and preserve original results.
See [scope and verification boundaries](V141_MESH_VIEWS.md).
The tested Windows build is installed; see [delivery checks](V141_DELIVERY.md).

## v140 — collect and check gallery PDF/SVG backends

v140 (`0.0.0.dev140`) adds explicit PDF/SVG backend collection and extends media
preflight beyond video to PNG, JPEG, PDF and SVG. The complete synthetic gallery
and 33 focused source cases pass. The exact frozen package and local installer
are verified and installed; all five existing-result gallery views and video
playback pass the installed UI check.
See [scope](V140_GALLERY_BACKENDS.md) and [delivery](V140_DELIVERY.md).

## v139 — frozen imageio metadata and media runtime checks

v139 (`0.0.0.dev139`) repairs missing imageio distribution metadata in the Windows
bundle. A frozen MP4 encode/decode build gate and early visualization preflight
exercise the actual media route. Original atlas/PCA and verified PC endpoints
remain preserved. See [scope and verification](V139_MEDIA_RUNTIME.md).
The tested runtime `32f8587` is installed with all bundle/evidence hashes, registry,
startup and MP4 encode/decode checks verified after a complete backup and fresh
idle guards. Existing scientific project contents remain unchanged.

## v138 — desktop backlog, method views and follow-up repairs

v138 (`0.0.0.dev138`) adds saved-method results and mesh-based 3D, individual media
exports, appearance settings, concise UI guidance and recent-cap advice. It also
adds supervised cancellation, measurement caching, completed-pilot refinement,
desktop export recovery and prospective mesh-resolution assessment. The follow-up
repairs stale UI state, export I/O, cancellation boundaries and small-window layout.
The exact Windows build and installer are verified; 375 desktop/v138 cases pass
with clean process exit. The build was held during the active atlas and is now
superseded by v139. See [delivery and separate gates](V138_DELIVERY.md).

## v128 — optional early atlas review

v128 (`0.0.0.dev128`) makes the ten-iteration review checkpoint optional and off
for new preserved-pilot atlas handoffs. Existing early checkpoints offer explicit
continuation without manufacturing anatomical approval. Saved pilot approvals,
actual rejections, initialized rows and final full-cohort QC remain separate.
Stopped runs replace stale live-activity text. See
[scope and continuation evidence](V128_OPTIONAL_EARLY_REVIEW.md).

## v127 — saved completed pilot access

v127 (`0.0.0.dev127`) adds a main parameter-page entry to saved pilot results and
their optional density comparison. Browsing and applying parameters remain
separate; no fit starts on open. Existing reviews and density/numerical gates are
preserved. See [scope and guards](V127_SAVED_PILOT_ACCESS.md). Source, frozen build,
local installation and optional distribution are tracked separately.
The verified local build is installed after full backup and idle checks;
see [delivery verification](V127_DELIVERY.md).

## v126 — chosen-fit control-point density

v126 (`0.0.0.dev126`) adds a separate matched-reference and two-finer-basis
comparison for one reviewed joint fit. All remaining settings stay fixed;
original approvals/results remain unchanged and each new fit requires fresh QC.
No earlier parameter screens or full-cohort jobs start automatically. See
[protocol and verification limits](V126_CONTROL_DENSITY.md). Source, tested
Windows build, local installation and optional distribution are tracked separately.
The verified Windows build is installed after a complete prior-version backup
and fresh idle checks; see [delivery evidence](V126_DELIVERY.md).

## v125 — Stage 4 saved-fit selection

v125 (`0.0.0.dev125`) refreshes the saved-fit chooser on entry to the final stage,
including its ready state. Both check buttons use the current-stage identity;
retained geometry is labeled as the saved stage-three fit. Existing reviews,
results and numerical/anatomical gates remain unchanged. See
[scope and regression boundaries](V125_SAVED_FIT_SELECTION.md).
The tested Windows build is installed after full backup and fresh idle checks;
see [delivery verification](V125_DELIVERY.md).

## v124 — one explicit joint test after early screening

v124 (`0.0.0.dev124`) adds saved-screen numerical comparison and a single-option
joint chooser. Earlier approvals and outputs remain intact; the runner persists
and enforces the selected scope. Existing joint/QC/numerical gates remain separate.
See [scope and verification](V124_SCREENING_CHOICE.md). Source, tested installer
and installed version are recorded separately; no Drive upload is implicit.
The verified Windows build is installed after complete backup and idle checks;
see [delivery evidence and limits](V124_DELIVERY.md).

## v120 — cached atlas preflight and mesh-level startup progress

v120 (`0.0.0.dev120`) reuses content-verified project checks in desktop atlas
startup and carries the exact inspected inventory into immutable preparation.
Fresh hashes, current quality gates and staged-copy verification remain intact.
The Run card shows actual mesh-check counts and whether a check is reused or
computed; cancellation is observed at mesh boundaries. 202 scoped regressions
passed with one dependency skip. See [scope and limits](V120_ATLAS_PREFLIGHT.md).
Frozen checks and installer verification passed; see [delivery](V120_DELIVERY.md).
An active owner atlas prevents installation; installed v119 remains current.

## v115 — compact reference checkpoints and deferred mesh export

v115 (`0.0.0.dev115`) saves native optimizer states without periodically exporting
the complete mesh trajectories. Atomic checkpoint replacement preserves recovery;
the unchanged final output writer runs once with subject progress. New and resumed
runs protect their adapter and declared output schedule; source runs and scientific
settings are retained. Actual reference-runtime synthetic parameter arrays and
all final VTK hashes match the native schedule exactly, including tested state
restoration. See [scope and limits](V115_COMPACT_REFERENCE_CHECKPOINTS.md).
The v114 UI responsiveness fix is included. Ninety-two scoped regressions,
frozen packaging, full prior backup, fresh idle checks, installation/startup and
all installed bundle/companion hashes passed. Recorded owner run files remain
unchanged; no private atlas was started. See [delivery](V115_DELIVERY.md).
Drive uploads remain request-only; native owner/scientific acceptance remains open.

## v114 — responsive template preview and saved-pilot status

v114 (`0.0.0.dev114`) moves full pilot status/open verification off the GUI
thread and reuses verified status for ordinary control updates. Explicit opening
still rechecks evidence; dialog construction avoids duplicate verification.
Eighty-one scoped regressions passed, with one Qt-availability skip. An offscreen
read-only owner-template harness rendered in about 2.8 seconds while the GUI timer
continued; control refreshes stayed under 24 milliseconds. See
[scope and limitations](V114_DESKTOP_RESPONSIVENESS.md). Frozen worker/startup,
bundle/dependency/SBOM and installer checks passed; the local v114 setup is ready.
Standalone installation was deferred while the owner's app/worker was active;
the correction is now included in installed v115. See historical
[delivery state](V114_DELIVERY.md) and current [v115 delivery](V115_DELIVERY.md).
No scientific run or new anatomy decision was performed. Drive retains v98.

## v113 — learned pilot seed and aligned cohort handoff

v113 (`0.0.0.dev113`) preserves the original subject cohort after applying a
learned pilot template. Original template/seed/control hashes, subject count and
GPA evidence remain checked; the template copy cannot become an extra specimen.
See [scope and verification](V113_PILOT_COHORT_HANDOFF.md). Frozen packaging,
full prior backup, fresh idle checks, installation/startup and bundle/companion
hashes passed; saved pilot files remain unchanged. See [delivery](V113_DELIVERY.md).
No pilot/atlas automatically starts; native owner/scientific acceptance remains open.

## v112 — preview QC completion and atlas-setup handoff

v112 (`0.0.0.dev112`) restores the atomic desktop preview-review journal in
final-decision verification. Verified completed studies reopen unchanged;
background completion returns directly to atlas setup, with no automatic atlas.
See [scope and verification](V112_PILOT_COMPLETION_HANDOFF.md). Frozen build,
full prior backup, fresh idle checks, installation/startup and bundle/companion
hashes passed; saved pilot files are unchanged. See [delivery](V112_DELIVERY.md).

## v111 — final pilot evidence and explicit provisional completion

v111 (`0.0.0.dev111`) checks the fixed saved state without default optimizer
continuation, preserves historical receipts, and separates convergence,
integration and anatomical decisions. Only an explicit reviewed decision permits
an integration-checked capped fit to finish provisionally. The full-cohort config
restores the original project tolerance. See [contract](V111_PILOT_COMPLETION.md).
Frozen packaging, full prior backup, fresh idle checks, installation/startup
and installed-file/companion hashes passed. Saved pilot files are unchanged.
See [delivery evidence](V111_DELIVERY.md). Scientific and native owner acceptance
remain open; Drive distribution stays request-only.

## v110 — legacy numerical queue and qualification compatibility

v110 (`0.0.0.dev110`) accepts verified independent qualification checkpoints
alongside an existing declared Stage 4 queue, preserving old tolerances/results
and exact candidate-order checks. An unfinished declaration can resume, and
viewer failures clear stale preparation status. No private fit or QC decision
is made. See [behavior and verification](V110_SAVED_PILOT_COMPATIBILITY.md).
Frozen packaging, full backup, fresh idle checks and local installation/startup
passed; all recorded pilot files are unchanged. See [delivery evidence](V110_DELIVERY.md).

## v109 — coherent pilot search and independent numerical qualification

v109 (`0.0.0.dev109`) keeps specimen feedback and approved baselines, adds a
verified complete-history export and replaces default Stage 4 refitting with
separate optimizer and fixed-state Shooting checks. Every pilot specimen and
fresh anatomical approval are required. Progress and review notifications are
integrated. See [scope and checks](PILOT_OVERHAUL_V109.md). Private research data
were not fitted. Build and installation passed their separate checks; see
[delivery evidence](V109_DELIVERY.md). Drive remains request-only at v98.

## v107 — retain approved fits with multiple historical reviews

v107 (`0.0.0.dev107`) checks only the selected result's bound review history when
retaining the preceding joint fit. Other reviewed alternatives no longer block
reuse; withdrawals, immutable evidence and provisional warnings remain enforced.
See [scope and verification](V107_RETAINED_REVIEW_HISTORY.md). Packaging and local
installation passed their separate checks; see [delivery evidence](V107_DELIVERY.md).
No private fit or stage selection was made. Drive intentionally retains v98.

## v106 — singleton screening preparation and recovery

v106 (`0.0.0.dev106`) corrects the cold singleton manifest requirement and adds
explicit technical-screen retry without resetting the pilot or changing human
decisions. See [scope and verification](V106_SCREENING_RECOVERY.md). Source,
verified local installer and installed version are tracked separately. No private
fit is run; Drive distribution remains request-only. Build and safe local
installation passed; see [delivery evidence](V106_DELIVERY.md).

## v103 — retain approved fits through pilot transitions

v103 (`0.0.0.dev103`) uses learned state between ordinary pilot stages and keeps
the exact preceding approved reconstruction as a bound baseline. An explicit
keep action for stages 2/3 also works on completed older comparisons without
repeating fitting or QC. Numerical Stage 4 remains required. See
[scope and verification](V103_PILOT_TRANSITIONS.md). No private fit was run.
Build and safe local installation passed; see
[separate delivery evidence](V103_DELIVERY.md). Drive remains v98.

## v102 — recoverable pilot review and clearer results

v102 (`0.0.0.dev102`) guarantees background-worker completion, adds persistent
Maybe / Plan B with exact restoration and fresh approval, and shows the current
specimen approval count. Alignment details are collapsed; axis shapes are beside
the morphospace; tangent-PCA/PGA terminology and endpoint contracts are clarified.
See [scope and verification](V102_PILOT_WORKFLOW.md). No private fit was run.
Build and safe installation are verified; see
[separate delivery evidence](V102_DELIVERY.md). Drive remains v98.

## v101 — progressive specimen recovery

v101 (`0.0.0.dev101`) adds verified singleton warm continuation, broad-to-fine
matching, saved-series selection and a separate denser common control basis.
Old approvals remain bound to their model; a new basis needs fresh whole-pilot
QC. No private fitting run is started by this change. See
[scope and verification](V101_PROGRESSIVE_SPECIMEN_FIT.md). Drive remains v98
under the explicit-request policy. Build and safe local installation are verified;
see [delivery evidence](V101_DELIVERY.md).

## v100 — fit search without a wall-clock deadline

v100 (`0.0.0.dev100`) removes the total elapsed-time cutoff and minute control
from guided Find fit, including resumed legacy sequences. Saved fit evidence and
human approvals remain intact. Parameters, individual checkpoints, iteration
limits, manual cancellation and joint confirmation are unchanged. See
[scope and compatibility checks](V100_NO_FIT_DEADLINE.md). Installer uploads
remain on explicit request; the last verified Drive package is v98. Build and
safe local installation are verified; see [delivery evidence](V100_DELIVERY.md).


## v99 — native mesh-filter containment

v99 (`0.0.0.dev99`) isolates MeshLab filters in supervised hidden processes and
reuses exact sequence working meshes/controls after individual feedback. Native
child exit/timeout is reported without terminating the desktop. No fitting
parameters or QC requirements changed. See [scope and limits](V99_MESH_FILTER_ISOLATION.md).
The precise source of the reported heap corruption remains unproved. Installer
distribution is now on request only; the previous verified Drive build is v98.
Build and safe local installation are verified; see [delivery evidence](V99_DELIVERY.md).

## v98 — bounded original-surface fit search

v98 (`0.0.0.dev98`) adds **Find fit** with a persistent time budget, four short
working-target alternatives tried one at a time, with rejection starting the next
parameters for that animal and approval starting the next specimen. A common
deformation basis is retained. All approvals precede joint original-target confirmation.
Original template topology and specimen coverage are preserved;
screening cannot approve or advance the pilot. Worst-specimen bidirectional
point-to-triangle tails drive ranking. See [scope and checks](V98_FIT_SEARCH.md).
Build, local installation and complete Drive distribution are verified; see
[delivery evidence](V98_DELIVERY.md). v97 remains recoverable.
No private parameter-tuning run is performed.

## v97 — responsive pilot review

v97 (`0.0.0.dev97`) adds cached preview QC, a single explicit option approval,
inspection during computation, persistent display evidence scope and selected
learned-state continuation with an explicit iteration budget. Automatic extra
search is optional; recorded anatomical feedback affects its centers. Numerical
distance and convergence remain separate from fit acceptance. See
[scope, verification and limits](V97_PILOT_REVIEW.md). Build, installation and
complete Drive distribution are verified; see [delivery evidence](V97_DELIVERY.md).

## v96 — adaptive fit search

v96 (`0.0.0.dev96`) adds bounded, results-driven pilot refinement, compatible
learned-state continuation, persistent search decisions and a protected transfer
to later pilot stages and full-cohort initialization. See [scope and tests](V96_ADAPTIVE_PILOT.md).
Build, installation and complete Drive distribution are verified. Installation
on 2026-09-29 followed fresh idle checks and a hash-verified v95 backup; registry,
2,679 installed bundle files and startup passed, with 2,101 checked study files
unchanged. No process was interrupted and no scientific job was started.
See [separate runtime identities and delivery checks](V96_DELIVERY.md).

## v95 — project checkpoints

v95 (`0.0.0.dev95`) persists verified mesh and GPA state in the project.
See [verified delivery](V95_DELIVERY.md).

## v94 — surface fit and every-specimen review

v94 (`0.0.0.dev94`) prioritizes the worst size-normalized specimen mismatch in
geometric pilot stages. Runtime and sampling sensitivity cannot compensate for
underfit. Every specimen must pass recorded visual QC before advancing; current
stage batches replace unattended unreviewed advancement. Bounded local refinement
retains prior results and the complete pilot cohort, including rejected centers.
See [workflow, scientific limits and verification](V94_SURFACE_FIT.md).
Build, installation and complete Drive distribution are verified. Registry,
2,679 installed bundle hashes and startup smoke passed; 2,101 checked study files
remained unchanged. The complete v93 installation/package remain recoverable.
See [delivery evidence and qualification limits](V94_DELIVERY.md).

## v93 — blank startup and explicit deep validation

v93 (`0.0.0.dev93`) starts with empty input paths, offers explicit restoration of
the last project's paths, and dispatches deep validation only from its button.
It rejects invalid landmark CSVs before inspecting meshes and discards stale
results without an automatic repeat. See [workflow and verification](V93_INPUT_VALIDATION.md).
All 178 scoped tests, 46 final affected tests, Ruff and synthetic visual checks
passed. The versioned installer, local installation and complete Drive download
are verified; v92 remains recoverable. See [delivery evidence](V93_DELIVERY.md).

## v92 — restore the independent pilot window's appearance

v91 removed the pilot's native parent so it could minimize independently, but
the application theme was attached to the main window. The pilot consequently
lost inherited fonts, cards and button colors. v92 explicitly passes the existing
main-window stylesheet to the independent pilot before showing it. No redesign
or scientific change is intended; the modeless lifecycle and minimize controls
remain intact. A regression opens the real pilot through the production entry
point and checks rendered title/button styles and minimization. Delivery and
installation evidence are recorded separately in [v92 delivery](V92_DELIVERY.md).
Nine targeted regressions, Ruff, visual inspection and frozen-build checks passed.
The complete Drive download and local v92 installation are verified. After the
owner cancelled the pilot and closed the app, fresh idle checks and a complete
v91 backup preceded installation. Registry, 2,679 bundle-file hashes and installed
startup smoke passed; 351 checked completed-run files remained unchanged.
No scientific run was started by the update.

## v91 — independent pilot window and anatomy-first review

Development candidate v91 (`0.0.0.dev91`) hides the injected PC-shooting WSL
launcher, gives the pilot its own modeless minimize/restore window, and preserves
one live controller through progress and closing actions. Deformation/area-cost
badges are contextual. Saved anatomical acceptance takes priority in ranking;
saved rejection cannot be overridden by stale AFK state. Optional per-specimen
feature/region checks use researcher-defined criteria for the current dataset;
paired counts are optional. Unresolved checks or differing counts block acceptance.
Criteria, observations, notes and decisions survive reopening with evidence bindings.

See [v91 implementation and acceptance limits](V91_PILOT_REVIEW.md). Existing
scientific results and historical decisions are preserved. Build/distribution
and installation evidence are tracked separately; no automatic anatomy detector,
independent biological qualification or public release is claimed.

The verified v91 installer is now distributed through the established Drive
channel; all six package files and both download/reconstruction routes matched
their expected hashes before updating the stable current-README link. Local v91
installation subsequently passed bundle and startup checks, with a verified v90
backup. See [delivery evidence](V91_DELIVERY.md).

## v88 — reliable atlas-to-QC handoff and visible result preparation

Development candidate v88 (`0.0.0.dev88`) fixes a task-identity race during
the transition from a finished atlas to result preparation. Activity tickets
now retain their worker until terminal signal delivery and use independent,
monotonically assigned identifiers. A new task cannot be silently skipped
because a completed worker's Python object address was reused before cleanup.
The same runnable still cannot be dispatched twice.

- Result import reports unexpected exceptions and dispatch failures visibly,
  restoring retryable controls rather than leaving a permanent busy state.
- All result-review entry points show the actual preparation phase and available
  subject counts, and explicitly retire stale atlas resource readings.
- Regressions cover wrapper retention, simulated address reuse, duplicate
  dispatch, 25 real queued successor tasks, exception reporting and progress.
- The reproduced handoff failure is consistent with an observed post-atlas
  stall; an object-address collision was not captured from that live process.

No atlas input, parameter, numerical method or QC criterion changes. Opening an
existing completed run verifies and prepares its derived results; it does not
rerun the atlas or approve scientific QC. Build and installation observations
are recorded separately; this entry is not a public release announcement.

## v87 — AFK outward-search start and visible startup errors

Development candidate v87 (`0.0.0.dev87`) fixes an exception before pilot
dispatch when AFK and outward search are both enabled. Default outward limits
now use the real calibration candidate's mapping accessor instead of treating
its immutable tuple storage as a dictionary. The existing factor and search
policy are unchanged.

- GUI startup exceptions now produce a visible error and restore retryable
  controls instead of disappearing into the windowed application's stderr.
- Regression tests use real candidate storage and exercise the actual start
  button with outward search on/off, consent rejection/acceptance, duplicate
  clicks, and failures during limit calculation, runner creation and dispatch.
- No input, landmark, pilot-plan, parameter-grid, engine or scientific metric
  changes. No anatomy is approved and no atlas is started by the update.

Build and installation verification are recorded separately; this entry alone
does not assert that the installer has been delivered or published.

## v86 — near-zero agreement roundoff no longer blocks comparison

Development candidate v86 (`0.0.0.dev86`) corrects a false rejection in the
post-atlas shape-space comparison. Identical exported float64 scores can yield
slightly different distance correlations with equivalent BLAS memory layouts.
Near zero, the former `1e-15` absolute floor could reject differences of a few
`1e-14`, despite the existing `1e-12` relative tolerance.

- Only the allowlisted recomputed agreement metrics now use an absolute
  tolerance of `1e-12`; their relative tolerance is unchanged.
- Exact score/cache equality, source and artifact hashes, field types,
  dimensions, method identities and categorical decisions remain enforced.
- Regression coverage includes positive, negative and zero correlations,
  nested summary values, rejection beyond the tolerance and unchanged
  structural/type/non-finite checks. No private specimen scores enter tests.

No PCA calculation, atlas parameter, scientific input or artifact schema changes.
The existing completed atlas and verified method caches can be reused; successful
comparison verification is not scientific QC approval. Local delivery and test
observations are recorded after verification; this is not a public release.

Source verification: 80 reference-PCA/shape-space tests and three build-version
tests passed; Ruff lint and formatting checks passed. The near-zero regression
tests failed on the prior tolerance and passed after this change.

## v85 — a selected run folder always gets a visible answer

Development candidate v85 (`0.0.0.dev85`) addresses #193. A researcher selected
the correct folder of a crashed Deformetrica run several times and saw no
reaction. Read-only inspection found the run already recorded as `interrupted`
without any checkpoint, so none of the three entry points could use it. The
outcome of **Resume interrupted run…** and **Recover after crash…** was written
only to a status label on the parameter page, not to the first screen that holds
the buttons, and named only what was *not* found.

- Both verifying lookups now run in a background worker. The selected path and a
  read-only notice appear on the first screen, the clicked button reads
  *Inspecting selected folder…*, and all three entry points are locked so repeated
  clicks cannot queue duplicates.
- Every outcome without a usable run is shown in a dialog and kept in the
  first-screen status line until the form is edited. It states what the action
  looks for, which folder level to select, what the location contains instead
  (completed / stopped with checkpoint / stopped **without checkpoint, cannot be
  continued** / still `started` / prepared / unrecognized), which action fits
  that state, and the verifier's reason when a matching run was rejected.
- A selection inside a run folder, at the `runs` folder, or one level above a
  project is answered with the folder to select instead.
- Classification reads only `manifest.json`, `result.json` and the tail of
  `events.jsonl`; it never hashes, traverses recursively, or writes. Discovery
  keeps its fail-closed verification and additionally returns rejection reasons.
- Two mis-encoded separators in the crash-recovery dialog were corrected.

No metric definition, engine, protocol or schema version changed. A run that
stops before its first completed checkpoint remains unrecoverable; v85 only says
so. Nothing has been frozen, built, installed or published at this point.

**Delivery observation (2026-09-18).** v85 was built from the pull-request head
`ffdd4e1` with a clean worktree after all ten CI jobs passed, and installed
locally; nothing was published. The squash merge `e6cc19e` (#194) has an
identical tree (`git diff ffdd4e1 e6cc19e` is empty).

- The editable-package metadata was refreshed to `0.0.0.dev85` before freezing;
  the dependency freeze before and after was identical, and every
  package/version guard passed on the first attempt.
- Frozen bundle: **2,677 files**, 764,867,860 bytes, inventory SHA-256
  `69ff9c89d3e07e1b2218ed6de2080ef3db8fbf45deeb417efa2b99a4ff0ee5d8`; SBOM with
  27 components. The portable Inno toolchain evidence observed on 2026-09-05 was
  reused unchanged.
- `DiffeoForge-v85-Windows-CPU-x86_64-Setup.exe`: 323,034,528 bytes, SHA-256
  `60934733637329ea79acbcbb3d1aaeb081cdbe22f3f19d5b5469c3c0239f4085`,
  Authenticode `NotSigned` as intended for the private alpha.
- DiffeoForge was closed and no WSL distribution was running. The v84
  installation (**2,688 files**) was copied to a separate backup and every file
  hash-compared without a mismatch.
- The silent per-user setup exited 0 without a restart. All 2,677 inventoried
  files plus the freeze-evidence pair are byte-identical to the built bundle; the
  only other installed files are the licence, the uninstaller pair and six
  evidence files. Installed `DiffeoForge.exe` SHA-256:
  `01a5c4e3656ee4f5b3ac745c2b934e3289c65be8f28d65c2f63c20a5cc1d40a3`. The window
  title read **DiffeoForge v85 (Private Alpha)**.
- A read-only dry run of the new explanation against the affected run folder
  named the missing checkpoint, and against the folder one level above the run
  root named the folder to select instead; the run folder was not modified.
- Not observed: the new dialogs and button states were exercised by tests only,
  not inspected on screen in the installed build, and researcher
  landmark/configuration/review metadata were not separately backed up.

## v84 — recent projects on the first screen and unattended outward search

Development candidate v84 (`0.0.0.dev84`) packages two merged changes: the first
screen now offers up to eight recently opened projects and prefills the last one
(#190), and an unattended AFK pilot may widen a boundary-limited search up to
four times the tested maximum, writing `automatic_search_budget_exhausted` when
that budget ends (#191). No metric definition, engine, protocol or schema
version changed.

Both pull requests passed all ten CI jobs on their own heads and were
squash-merged into `codex/deformetrica-first-workflow` as `c607efd` and
`e31ac9b`. This version bump is the first run that exercises the combined state.
Nothing has been frozen, built, installed or published at this point; the
freeze, dependency-metadata/SBOM, installer-build and installation evidence for
v84 are still outstanding, and no researcher project or scientific input was
changed.

**Delivery observation (2026-09-17).** v84 was built from `b6a26dd` with a clean
worktree and installed locally; nothing was published.

- The first packaging attempt correctly stopped at the installer plan on stale
  v83 editable-package metadata in the local build environment, as in v79. The
  metadata was refreshed with `pip install --no-deps -e .`; the dependency
  freeze before and after was identical. A fresh freeze then passed every guard.
  The rejected attempt was never installed or distributed.
- Frozen bundle: **2,677 files**, 764,809,085 bytes, inventory SHA-256
  `044f1474a95fcd9f2df33186b561ad8bfcfefaa7a97ea153a85c3718a9dc0686`; SBOM with
  27 components. The portable Inno toolchain evidence observed on 2026-09-05 was
  reused unchanged.
- `DiffeoForge-v84-Windows-CPU-x86_64-Setup.exe`: 322,987,739 bytes, SHA-256
  `c90850f2e33457b243f5b5149a6c0a585d2f5d7b49b23d9c9dcc6239a46f1f22`,
  Authenticode `NotSigned` as intended for the private alpha.
- The closed v83 installation (**2,687 files**) was copied to a separate backup
  and every file hash-compared without a mismatch.
- The silent per-user setup exited 0 without a restart. All 2,677 inventoried
  files plus the freeze-evidence pair are byte-identical to the built bundle; the
  only other installed files are the licence, the uninstaller pair and six
  evidence files, with no v83 remnants. Installed `DiffeoForge.exe` SHA-256:
  `b80f163ce8e95790699687d499153dcb6eecfcfbb6b1a95e04556176eb788c08`. The window
  title read **DiffeoForge v84 (Private Alpha)**.
- Not observed: the preselected Reference engine, the **Recent projects…** entry
  and the AFK outward-search checkbox were not inspected on screen, and
  researcher landmark/configuration/review metadata were not separately backed
  up. The installer writes only to the per-user installation directory.
- `tools/desktop_installer_plan.py --output-directory` and
  `tools/observe_installer_build.ps1 -EvidenceOutputDirectory` require an
  existing empty directory, unlike the other steps, which require a new path.

## v83 — workflow clarity, activity feedback and QC mesh retention

Development candidate v83 (`0.0.0.dev83`) defaults new GUI projects to Reference,
collapses routine project/comparison detail, shows real window-scoped activity,
and streams QC mesh objects without changing metric definitions. AFK uncertainty
and optional fixed-noise Validation Lab scope are explicit. See the
[implementation and limitations](V83_WORKFLOW_USABILITY.md).

Initial runtime candidate `16a3a1b` passed CI, public container comparison and
160 regressions against its frozen changed modules (one expected dependency
skip). Its private installer was built and verified, not installed or published.
Follow-up candidate work addresses narrow-window control clipping; candidate
source commits and package hashes must be distinguished even before first local
installation. No researcher project or scientific input was changed.

### Verified local v83 delivery

On 2026-09-16, the user authorized installation of the tested private candidate
from clean runtime snapshot `e6e322b215512e19c28198354f5a9e9dc2967aa4`.
Subsequent `9cecc6e` changes concern tests/CI/docs only; application, installer
and dependency files are identical to that runtime build. All three final CI
workflows passed, including the isolated Windows installer lifecycle.

The existing v82 app was closed normally after desktop access was restored.
Its complete 2,687-file installation was preserved in a separate, hash-verified
backup. The v83 setup completed without a Windows restart. All 2,676 bundled
application files match the built inventory; source/version evidence, the desktop
shortcut and Windows registration were verified. The installed startup smoke
passed and the native app reopened as **DiffeoForge v83 (Private Alpha)**, with
Deformetrica Reference selected on the empty new-project page.

Protected research files remained byte-identical; saved landmark/configuration/
review metadata were separately backed up. No atlas or Validation Lab run was
started. This is authorized same-owner local delivery, not a signed public
release, independent first-use acceptance or scientific validation.

- Installed executable SHA-256:
  `90392c5a2daad734976190d4d6054321be44860c2955b95d6ec6bb108258fb66`.
- Installed setup SHA-256:
  `5615ade86a4ceb508f0e767676720dc3475f7aa4995e690b2432ce21df88594f`.

## v81 — pilot preparation after switching engines

Private Windows build **v81**, package `0.0.0.dev81`, fixes a silent no-op in
the guided Deformetrica pilot. After creating a Modern project and switching
engines, stale Modern project/review objects could skip Reference preparation;
the UI said "Checking" although no readiness worker had started.

Engine changes now clear only engine-bound in-memory project/review/run evidence.
Input paths, landmarks, approved GPA alignment and current geometry-analysis/pilot
plan inputs are retained; existing configurations and results are never deleted.
The pilot entry point independently rejects stale cross-engine evidence and
prepares the correct configuration. Normal same-engine continuation is preserved.
The engine selector is locked during a foreground worker, repeated pilot clicks
cannot queue duplicates, and the pilot card describes the actual preparation
worker. A readiness check without a Reference review gives an actionable warning.

Eleven focused regressions cover both switch directions, stale result/review
combinations, twenty repeated invocations, same-engine continuation, preservation
of files/alignment, worker locking and invalid-readiness feedback. The combined
desktop/pilot/readiness suite passed **76 tests**; one dependency-absence test was
correctly skipped because PySide6 is installed. Local delivery is verified
separately. No scientific parameters, solver mathematics, display geometry or
landmark coordinates were changed; this is not a scientific validation claim.

The broader source suite passed **271 tests** (the same one dependency-absence
skip), including GPA/frame synchronization, landmark picking/rotation/drafts,
display proxies, preprocessing, QC release gates and packaging contracts.
Ruff and whitespace checks passed.

### Verified local v81 delivery

Runtime snapshot
[`375249a`](https://github.com/heinjenny95/DiffeoForge/commit/375249ae41e33591ed8aebfdb7a4fd4d0eda51e9)
was clean-built, packaged, installed and reopened with the user's approval on
2026-09-15. The same **271 regressions passed** against the embedded window and
shared rendering modules (one dependency-absence skip). Both changed Python
modules matched the committed source exactly; all **62 versioned JSON schemas**
and **2,676 installed bundle files** were verified. Startup, worker and
preparation smoke checks passed. The previous **2,687-file installation** was
retained in a separate, hash-verified backup.

All **170 existing study/input/project files** remained byte-identical through
installation; landmark, configuration and GPA evidence files were additionally
backed up. Original input paths and alignment settings were restored in the
native app. In-memory visual GPA approval must be reconfirmed by the user after
restart; no approval was fabricated and no scientific pilot or atlas was started.
This remains an unsigned, same-owner Windows private alpha, not a public release.
Private inputs and local installer artifacts are excluded from GitHub.

- Installed executable SHA-256:
  `86b54db2478e4a934830796c4057ca2f1af7553d78f1a0e40b003bca22663b20`.
- Local setup SHA-256:
  `86afa8c69bfabaff21c763c4ffdf14b83bf6a0d83b3d3e0c1c2d9341f2211b2f`.

## v80 — synchronized GPA review overlays

Private Windows build **v80**, package `0.0.0.dev80`, binds the selected,
cohort and consensus GPA landmarks (including labels) to the camera and viewport
of the displayed mesh image. Pending rotation, pan, zoom, resize, preset and
reset requests no longer move markers ahead of the asynchronous surface frame.
Cohort/selection, resolution and geometry-layer changes invalidate stale images;
markers stay hidden until a matching frame exists. Failed/cancelled frames never
advance the overlay, and pending/error views are labelled.

This is display-only: source meshes, landmark coordinates, GPA transforms,
residuals and review approvals are unchanged. Large cohorts can still render
slowly, with surfaces and markers now waiting together; no frame-rate guarantee
or scientific validation is claimed. The existing v79 landmark-editor rotation
behaviour is retained; this update does not redesign GPA rotation controls.

Two new painted-pixel delay checks reproduce the bug against the committed v79
GPA canvas (rotation and resize). The focused GPA suite passes **38 tests** with
the fix. Coverage includes all overlay roles, reduced/original display modes,
visibility/selection changes, failed/superseded frames and array immutability.
The private-alpha packaging tests now derive the expected filename from the
current package version, replacing stale v78 fixture literals without weakening
the exact-file or tamper checks. Installed delivery is verified separately.

The final targeted source suite passed **195 tests**, including existing GPA,
preprocessing, landmark/picking/draft, background-render, QC release and packaging
safeguards. Ruff and whitespace checks passed. Package metadata was refreshed to
v80 before freezing; runtime dependencies were not upgraded.

### Verified local v80 delivery

On 2026-09-15, runtime snapshot
[`cfe369b`](https://github.com/heinjenny95/DiffeoForge/commit/cfe369b23675c4612bf7cc4ffabc35f6b25cbb6e)
was clean-built, packaged, installed and reopened with the user's approval.
All **2,676 installed bundle files** were hash-verified, all **62 versioned JSON
schemas** matched source, and startup/worker/preparation smoke checks passed.
The previous installation was retained in a separate, hash-verified backup.

The final **195 regressions passed without skips** using the embedded GPA and
rendering modules. A test-only tight polling loop had starved a render worker;
switching the wait helper to a native Qt event loop fixed that timeout while
retaining the same ten-second deadline. This later test/documentation change
does not change the installed runtime snapshot.

Saved landmarks and mesh inputs remained byte-identical. Restoring the original
inputs/settings reproduced the exact pre-update read-only GPA fingerprint.
The reopened native GPA viewer passed a rotate/reset smoke check: overlays stayed
with the old frame while pending, then followed the newly rendered surface.
Visual approval must be reconfirmed by the user; no project, atlas or validation
run was started. This remains an unsigned, same-owner Windows private alpha,
not a public release or scientific validation. Private study data and local
installer artifacts are excluded from GitHub.

- Installed executable SHA-256:
  `e5040b32bb786430f6409aa5e906cd36aab76038aa4004e2de3564ff41d2e8ef`.
- Local setup SHA-256:
  `2a70de9fea192f830ccddc648703f4572b480b9cbea6effdc4da40c62d426446`.

## v79 — screen-relative landmark rotation

Private Windows build **v79**, package `0.0.0.dev79`, changes the landmark
canvas from accumulated fixed-axis yaw/pitch to composed camera-axis rotations.
The visible near surface follows left/right/up/down mouse drags even after
turning the specimen upside down or viewing it from a pole. Diagonal drags use
one reversible axis-angle increment. Drag sensitivity, pan, zoom, view presets,
stored mesh coordinates and saved landmark coordinates are unchanged.

Rendering, surface picking and frame-cache identity use the same complete
orientation matrix. The v78 displayed-frame marker synchronization remains in
place. This also affects neutral viewers using `InteractiveMeshCanvas3D`; other
independent comparison/GPA canvases are not changed by this targeted repair.

The screen-displacement regression reproduces v78's inverted horizontal movement
in an upside-down view (two expected failures with the previous canvas), then
passes with the repair. The initial focused suite passed **74 tests**, covering
all seven view presets, upside-down/mixed drags, 10,000 orthogonal rotations,
inverse diagonals, pan, picking, delayed rendered markers, drafts and build labels.
Existing user landmarks are backed up and restored, not discarded for this update.

The expanded final source suite passed **197 tests, with one unavailable-Windows-
symlink-privilege skip**, including an independent analytic ray/cube check after
composed rotations, viewer/QC release safeguards and packaging/evidence contracts.
Ruff and whitespace checks passed. This is display/input verification, not a
scientific validation or a claim that every independent viewer was redesigned.

### Verified local v79 delivery

On 2026-09-15, runtime snapshot
[`70b9fbd`](https://github.com/heinjenny95/DiffeoForge/commit/70b9fbd7a2e347a91da11a87da5327196f1f82a5)
was clean-built, packaged, installed and reopened with the user's approval.
Later documentation-only commits record delivery, not a different runtime.

- **91 tests passed against the final embedded landmark/render modules**. Both
  changed runtime modules matched compiled committed source; all **62 versioned
  JSON schemas** matched byte-for-byte. These overlap the source tests above.
- Installed startup smoke passed; all **2,676 bundled files** were hash-verified.
  App and editor titles show `v79 (Private Alpha)`; the Desktop shortcut targets
  the verified executable. A native drag rotated the displayed mesh without
  adding, replacing or dropping landmarks; the view was reset afterwards.
- The previous application was preserved and all **2,687 previous files** checked.
  The existing landmark draft was separately backed up, natively validated and
  resumed at the previous specimen. Its bytes and saved coordinates remained
  unchanged after reopening. Reduced-view picking and auto-advance are active;
  no anatomical points, QC approvals or study computations were created.
- The first packaging attempt correctly stopped on stale v78 editable-package
  metadata in the local build environment. After refreshing that local metadata
  to v79 without dependency upgrades, a fresh build passed all package/version
  guards. The rejected attempt was never installed or distributed. Future
  numbered builds must check editable metadata against `pyproject.toml` first.

Retained local v79 artifact identities (SHA-256):

```text
DiffeoForge.exe
d85fe022818a94462098d48c5db790a7c605331cd411db0469c2c94387c2d0a5
DiffeoForge-v79-Windows-CPU-x86_64-Setup.exe
50288443d09bf9ae9a87ad646ca17139bc69da6fe0b3c83d27e4d7b6513e0ea9
```

This remains an unsigned, same-owner Windows private-alpha installation, not a
public release or scientific validation. Private data and installer artifacts
remain outside GitHub. User landmarking and anatomical review are the next step.

## v78 — synchronized landmark overlays and visible build identity

The previous private Windows test build is **v78**, package version
`0.0.0.dev78`. The main window and landmark editor show `v78 (Private Alpha)`;
the installer name is `DiffeoForge-v78-Windows-CPU-x86_64-Setup.exe` and its
installation entry shows the same label. CLI/Qt metadata retain the PEP 440
package version. The frozen evidence records the exact source commit.

Landmark overlays now use the camera of the displayed mesh image, including
while a newer image is pending. Meshes, saved coordinates, scientific algorithms
and QC approval requirements are unchanged. See `LARGE_MESH_VIEWER.md`.

Source verification: 155 focused tests passed, with two environment-specific
skips (installed PySide6 and unavailable Windows symlink privilege). Coverage
includes painted-frame synchronization, proxy picking, original-surface transfer,
editor drafts, main-window behavior and installer/freeze/SBOM contracts. Ruff and
whitespace checks passed. Installed-binary verification is recorded separately;
these tests are not a completed anatomical or end-to-end scientific validation.

A further 66 viewer/QC/CLI tests passed. The first installer-plan attempt correctly
stopped because its legacy schema allowed nine arguments, while the numbered
alpha adds a tenth display-label define. The schema now permits that extra
argument; exact plan reconstruction still rejects arbitrary argument changes.
The compiler-observation wrapper and retained build-evidence verifier/schema
also accept exactly ten arguments for numbered alphas, keeping nine for legacy
and release versions. Both version families run through the full evidence tests.
A full create/validate/reconstruct regression covers v78, and the clean binary
was rebuilt with the corrected schemas before installation. The stopped attempt
was not installed or distributed.

### Verified local delivery

On 2026-09-15, the final runtime source snapshot
[`9250632`](https://github.com/heinjenny95/DiffeoForge/commit/9250632bdaceb418e92cea93aeba743d0c080238)
was clean-built, packaged and installed for the existing local user. Later
documentation-only commits record delivery; they are not the runtime snapshot.

- Consolidated source regressions: **222 passed, 2 environment skips**. The final
  numbered-alpha packaging/evidence checks passed (**33 tests**), as did
  distribution/Windows/reference-installer contracts (**15 tests**). These
  overlapping suites are not an additive unique-test count.
- **48 landmark/render tests passed against the embedded executable modules**.
  All six changed runtime modules matched the committed source after compilation,
  and all **62 versioned JSON schemas** matched byte-for-byte. Build-only modules
  were correctly absent from the application bundle.
- Installed startup smoke passed; all **2,676 bundled files** were hash-verified.
  App/editor titles visibly show `v78 (Private Alpha)`, and the Desktop shortcut
  points to the verified installed executable.
- The previous application was backed up and all **2,687 previous files** checked.
  The existing on-disk landmark draft was separately preserved; unsaved trial
  placements were discarded with the user's permission. The editor reopened with
  **0/159 points**, LM1-LM3, auto-advance enabled, a reduced display and no paused
  autosave warning. No fictitious anatomical points were placed for verification.
- All 106 original/prepared mesh hashes remained unchanged. No study atlas or
  Validation Lab computation was started; anatomy and QC still require review.

Retained local artifact identities (SHA-256):

```text
DiffeoForge.exe
63fa9a43b73f3222dcc1367f8a1cc42e461e076b069bcc19093d399958cd5f6e
DiffeoForge-v78-Windows-CPU-x86_64-Setup.exe
72bd5beeba7c8425904f56641b86c6b0052d7bf9dfdc0235cc3d523877d9cd63
```

This is an unsigned, same-owner private-alpha test installation, not a public
release or completed scientific validation. Installer artifacts and private
research data remain outside GitHub.

## Reconstructed numbering gap

On 2026-09-15, the local installation backups were inspected to recover the
sequence after the explicitly labelled v71. **v72–v77 below are retrospective
sequence labels**, not claims that those historical binaries displayed them.
All those installers still used the stale package placeholder `0.0.0.dev0`.
No archived manifest or executable was rewritten.

| Label | Runtime source | Installed change |
| --- | --- | --- |
| v71 (original label) | `705a110` | Shape-space roundoff compatibility |
| v72 (reconstructed) | `c4d37f6` | Native landmark-import update |
| v73 (reconstructed) | `53b2bae` | NAS project-staging update |
| v74 (reconstructed) | `e9a4a0e` | Post-atlas QC update |
| v75 (reconstructed) | `8670974` | UX, AFK pilot, proxies and validation progress |
| v76 (reconstructed) | `063143a` | Background-renderer lifetime repair |
| v77 (reconstructed) | `3f31712` | Reduced-view landmark placement |
| v78 | See frozen build evidence | Frame-synchronous markers and explicit numbering |

The sequence is bound by the source fields in the installation backups made
before the JSON, NAS, QC, UX, renderer and landmark-proxy updates, followed by
the installed landmark-proxy build. Private backup locations are not published.
This numbering does not imply scientific validation, a public release, or an
engine/protocol version change.

## v256 — retire the experimental Modern backend

v256 (`0.0.0.dev256`) removes Modern computation and its optional desktop
dependencies. Completed legacy results remain inspectable. Regression checks
cover Deformetrica setup, pilot and worker dispatch, report generation, archive
integrity and packaging. The desktop freeze inventory now uses schema 0.5 and
its dependency metadata uses schema 0.3. Older evidence remains verifiable.

## Required for every subsequent packaged change

1. Advance the private build number without reusing a shipped number.
2. Update `pyproject.toml`, `diffeoforge.__version__`, the handoff contract and
   its packaging wrapper together. `tests/test_build_version.py` rejects drift.
3. Add the change and test scope here; retain source commit/hash in build evidence.
4. Verify the window title, installer label/name and installed bundle identity.
5. Update GitHub and the Google Docs Project log. Do not publish installer
   artifacts or private research data without separate authorization.

Updating the version is not automatic for every Git commit: documentation-only
commits and intermediate source work are not additional installed builds.
