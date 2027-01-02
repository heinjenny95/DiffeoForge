# Development continuity

## Optional iteration limit for joint convergence

New version 3 joint policies can request open-ended Deformetrica or
gradient convergence in review and on continuation. Keep the primary rule,
its tolerance and the presence of a cap distinct when binding or displaying
a run. A missing flag on a saved policy retains its cap. Fixed targets
require an iteration count. Preserve existing scientific adapters,
checkpoint identities and separately budgeted pilot fits. See
[joint stopping rules](INDEPENDENT_STOPPING.md).

## Guided pilot checks

Use the verified effective surface reduction when checking a completed
transfer or a cohort probe against its frozen plan. Preserve all explicit
settings. A valid transfer receipt can still report larger local distances
and require a new comparison with the approved individual fit.

Keep the [CUDA transport schedule](SAFEGUARDED_ASCENT.md#gpu-transport-in-the-pilot-and-atlas-initialization)
bound to each prepared fit and its restart. The serial atlas initializer has
a separate binding and leaves the joint solver unchanged. The display
observer is independent of these choices.

## Large surfaces after dev303

Keep the aligned triangles for scientific work. New fit searches use
the original targets by default. Display resolution is independent of
the resolution used in fitting and [final QC](ATLAS_SURFACE_QC.md).
The desktop provides a [memory estimate](REFERENCE_DESKTOP_READINESS.md#large-surfaces-and-available-memory)
before the run starts. This estimate covers selected arrays only.

New Float64 production runs default to `full-blocks-v2`, including a
single tile. Preserve older reductions and adapters on resume. A candidate
written before preparation may omit the reduction. Check the prepared
adapter against its source and the learned seed against its manifest
before replaying the bound settings. Validation Lab must still reject
conflicting settings and mismatched input inventories. The separate
grid experiment uses [capacity checks](SAFEGUARDED_ASCENT.md#full-resolution-surface-products)
and requires its own qualification. It is not enabled by desktop startup.

## Joint atlas computation after dev303

Fresh version 3 production atlases retain the screened strong Wolfe
search. CPU uses `loss-screened-proposals-v1`. CUDA uses
[`loss-screened-ranges-v1`](SAFEGUARDED_ASCENT.md#joint-cuda-integration)
to integrate eligible subjects in separate ranges within the same GPU
calls. This reduces time per evaluation. It keeps both stability windows
and their thresholds. Do not rewrite any saved profile on resume.

When verifying stability history, recompute each retained distance
matrix from that observation's controls, momenta and kernel width.
Check the stored matrix for agreement before replaying its comparisons.
Keep the recorded values for threshold decisions. A passing window
describes past change and cannot rule out later drift.

The separate `block-lbfgs-v1` qualification profile changes the search
direction. It is explicit only. Faster progress in test runs came with
changes in individual surface errors and pairwise distances. Before
release, compare full meshes through both stability windows, including
stopping decisions, reconstruction QC, gradient and distance trajectories,
restart and wall time on the packaged CUDA route. Keep qualification
outputs separate from scientific results.

## Joint atlas display after dev303

New supported joint pilots and desktop atlases request a single accepted template with
up to four simultaneous reconstructions. The desktop selects examples
for shape contrast and keeps the full numerical cohort unchanged.
Sealed version 3 and 4 publishers retain their original bytes and
older joint pilots retain their selector. See the [display limits and
selection rules](PILOT_LIVE_RESOLUTION.md#full-atlas). Check packaged
rendering and native timing separately on an idle host.

## Large surfaces after dev303

Project review counts the centred Deformetrica grid on the template alone.
An explicit control file still takes precedence. The uncalibrated time
estimate charges each fixed target norm once and each deformed source norm
and cross-product per subject per objective evaluation. Line searches can
require multiple evaluations. A stability run without an iteration cap
has no predicted total duration. It still shows the entire cohort's pair
counts before launch.

The desktop warns if direct setup or repeated work reaches the respective
cost for 250 equal 8,000-face meshes, or the largest target is at least
8,000 faces and twice as large as the smallest. These are planning notices.
They do not change the independent storage and checkpoint rules. Pilot
count scaling requires at least three eligible observations, low direct
cost, and target sizes within a factor of 1.25. Legacy continuation timings
are excluded because their final index includes earlier iterations.
Validation Lab sums pending configurations separately and reports setup
and repeated maxima across the queue. An uneven cohort can trigger a
warning even if another run has both maxima. Check storage separately
using the [pending surface export allowance](VALIDATION_LAB.md#desktop-workflow).

The atlas measures the first accepted steps of the requested run in place.
It preserves every step and adds no optimization calls. The initial interval
includes preparation. A five-minute gap without an objective prompts a check
of live resources. Logged index differences separate later step timing from
startup even after resume. The desktop flags rates of at least 60 seconds
per step, or at least three times a capped planning rate and 15 seconds per
step. A projection for 100 steps gives a cost scale only. It requires a
rolling rate and at least five steps since the first log, so a long initial
line search alone cannot generate an hours estimate. These notices do
not cancel, pause or certify a run. Verify actual throughput and peak memory
on the intended hardware before scheduling a large study.

The worker can reuse current VTK or surface inspection records after checking
file content, reader rules, quality definitions and header. It still applies
the current input gates. Neither scientific approval nor a pilot decision
can be recovered from this cache.

Large display proxies use bounded preclustering before native reduction.
Close surfaces and thin projections can merge in this view. Verify fine
structures at original resolution. Selection and measurement use the full
mesh. If a marked region lacks surface samples in either direction, the
regional comparison cannot establish improvement. Evidence of worsening
still takes precedence.

### Scientific screening targets

New Find Fit searches and individual sequences use protected original targets
by default, including independent restarts from a reduced study. Only explicit
`allow_checked_reduction=True` requests enable checked reductions in a new
search. Existing studies retain their declared inputs. Full-resolution targets
keep their source bytes and use blockwise triangle-area validation.

Optional `screening-detail-v2` reductions disable MeshLab post-cleaning to avoid
welding seams. The worker compacts surviving rows. Before measuring detail,
DF checks for duplicate faces, unused vertices, inconsistent winding and
non-manifold edges. On inputs of at least 100,000 triangles, an original
vertex or triangle centroid outside the distance budget can reject an
attempt early. The receipt gives the zero-based index and observed distance
of a failing probe. Only an exhaustive pass over the prescribed discrete
probes in both directions can qualify a reduction. The original component
count and the 1% attachment-width budget still apply, even when preserving
topology prevents the reducer from reaching the requested face count.
After a rejected reduction, DF skips retry budgets below the actual face
count already tested. The receipt records the skipped budgets separately.

The [screening and continuation rules](V122_PILOT_DETAIL_AND_CONTINUATION.md)
retain original geometry as the fallback. An explicit new approximation checks
old reductions against its matching scale. Full-target confirmation remains
mandatory.

## Release preparation after the private dev300 build

The [source and wheel procedure](RELEASE_ARTIFACTS.md) checks both packages
against the same commit. Run the [installer checks](PLATFORM_REHEARSAL.md)
on fresh hosts and [reconcile the frozen files](DESKTOP_NOTICE_RECONCILIATION.md)
while the build environment is still available. These tasks remain separate
from scientific qualification. The movie viewer now releases comparison
sources when returning to a single movie.

The [recovery guide](RESUME_AND_RECOVERY.md) describes the joint optimizer
state captured after dev300. Check which state was actually restored on
each route before comparing a recovered run with a continuous run.

## dev300 — opt-in CPU Current and RK2 trials

The [CPU Current experiments](NUMERICAL_BASELINE.md) have separate fresh
starts for the historical solver, Float64 Current, corrected RK2 and
the combination. The corrected transport uses the stored final field
in both estimation and flow export. Existing studies retain their
original profiles. Synthetic whole-fit comparisons found grid-sensitive
step decisions even with both corrections. The read-only nested-grid
diagnostic and versioned optimizer stop receipts are described in the
[numerical notes](NUMERICAL_BASELINE.md). Scientific qualification remains
open. Recovery preserves interrupted experimental output for inspection.
Restart an experiment from its original inputs.

## dev300 — five review corrections through 7eee4a8

This integrates the review after f170dbd through 7eee4a8. The desktop
still reports each pilot mesh once. For a moved width refinement study
it also verifies the separately saved inputs. A completed mesh count
does not imply that these additional checks passed. See the
[width study notes](DATA_ASSISTED_PARAMETERS.md).

Template robustness checks require matching topology. Holdout checks
preserve the existing row order when comparing membership. Study
commands distinguish technical failure, interruption and a planned
review pause in their [exit codes](VALIDATION_LAB.md#exit-codes-for-study-execution).
On Windows a failed packaging operation cleans up only its own evidence.

Existing atlas and pilot evidence stays unchanged. No new optimizer
tolerance, iteration budget or automatic approval is introduced.

## dev299 — interrupted checks, tolerance origin and result identity

An interrupted second shared fit can resume checks against its saved native
result. Recovery binds the action to the recorded attempt and leaves visual
approval open. A late event from a different atlas request cannot clear the
current preview. For an interrupted joint optimizer step with verified history
and no saved gradient, retain the original objective for the tolerance test.
Recomputing a gradient and step sizes can still change the trajectory.

Result selection follows the added project. Score and gallery exports
recheck the displayed data. Edited result copies survive case changes.
Narrow windows wrap navigation actions and long paths. See the
[stress checks](FIRST_USE_CHECKS.md#stress-checks-on-dev299) and
[resume semantics](RESUME_AND_RECOVERY.md). Keep the independent review,
platform qualification and scientific validation separate.

The final dev299 build also corrects the absolute-path failure seen when
reopening a moved desktop atlas with PCA shape endpoints. The desktop
supplies the local run and cohort for verification and execution of a
saved design. The recorded path within the run and all source hashes must
match. A separate verified media cache preserves the original files.

## dev298 — live previews through the shared model and atlas

The shared check can show the approved individual fit beside the running
fit. New supported joint pilots and desktop atlases sample the template
and selected specimen at the same accepted iteration. Initialization
follows the active specimen. Time-resolution checks compare completed
integrations without requesting extra shooting. Existing runs retain
their original observer and scientific settings.

See [display controls](USER_GUIDE.md#read-the-live-preview) and
[timing checks](PILOT_LIVE_RESOLUTION.md#timing-checks). The synthetic
Windows and WSL checks do not establish performance on large GPU jobs.
Verify the packaged build separately when the application is idle.

## dev297 — first-use checks and desktop recovery

The desktop guides new projects through alignment review, asks for a
specific matching method when skipping an automatic pilot comparison,
and shows the actual start method. Closing during preparation waits for
the active worker. Recovery looks in the selected guided project and
exports handle implied file extensions before checking existing files.
Windows command pipes support Unicode project names.

See the [illustrated workflow](PUBLIC_REFERENCE_WALKTHROUGH.md) and
[first-use evidence and remaining release checks](FIRST_USE_CHECKS.md).
The exercise used public synthetic surfaces and a CPU backend. Repeat
the release checks after integrating the separate code review.

## dev296 — objective change at the first joint pilot limit

Stage 4 resolves the selected fit through its retained evidence and verifies
the native log and CSV in the view worker. The footer shows two recorded
objectives 20 iterations apart. Small gains leave both choices equal. A gain
of at least 1% highlights continuation only for the matching checkpoint.
The [display rule](USER_GUIDE.md) leaves convergence, review, iteration
budgets, fixed-state checks and explicit provisional completion unchanged.

## dev295 — readable desktop results and scientific review

After a desktop atlas passes the existing release checks and its PCA is
available, the review worker publishes independent [result copies](USER_GUIDE.md#find-your-results)
in the project's Results folder. It checks hashes before publishing and
keeps different snapshots separate. The default gallery can arrive later.
Calibration trials, validation attempts, legacy solver results and incomplete
reviews stay outside this path. These folders are disposable. All verification,
continuation and recovery still use the original evidence.

This source includes the review through f170dbd. It checks pilot identities
and geometry, versions the surface scale calculation and STL reader, protects
validation cohorts, budgets and recovery, and preserves specimen identity in
PCA and CSV comparisons. Atlas comparison 0.4 retains surface QC and reads
archived versions 0.1–0.3. See [comparison formats](ATLAS_COMPARISON.md).
Existing studies keep their original evidence. Platform qualification,
independent scientific review and release approval remain separate.

## dev294 — shared pilot checks

The pilot checks missing approvals on the active grid before increasing
the control count. New density trials use one 50% step rounded up, up to
2,000 controls. Existing trial records retain their verification rules.
See [shared model decisions](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md).
The joint pilot also presents continuation and provisional completion
as alternatives when the surface change is small and convergence is pending.
These source changes leave running computations and their limits unchanged.

In dark mode, the second row of labels on PCA maps now respects the
saved coverage mask. Mesh edges that extend into the label area keep
their colour and transparency. Gallery exports are unchanged.

## dev293 — continue a correction from the fit review

The first paused adaptive trial offers **Continue with the same areas**
in **Inspect fit**. The next comparison uses the verified starting field,
original areas and remaining budget. Editing regions, recording feedback
and approving a fit remain separate choices. See the
[review workflow](BOUNDED_ADAPTIVE_CORRECTION.md).

Before switching shared models, the pilot shows the current and proposed
approval counts and the number of control points when verified. The
sidebar follows the active model. Individual approvals remain separate.
Running both transfer steps proceeds to the second only if the first passes.

This build integrates the scientific review through cd82174. Atlas
comparison format 0.3 distinguishes measurement protocols, cohorts and
units and counts paired ties once. Earlier reports retain their original
verification rules. CSV exports preserve signed numbers and consistent
label ordering. Shooting endpoints are checked against the selected PCA.
Method comparisons respect rank and component limits and stay bound to
the active project. Verified visual QC remains accessible if a new PCA
cannot be computed because of memory or insufficient variance.

Existing scientific results are preserved. Independent first-use,
platform and scientific acceptance remain open.

## dev292 — pilot editing, project checks and mesh previews

The pilot checks red brushes against both surfaces during editing. Back
returns to the saved fit before a local run starts. Replacing a prepared
correction requires an explicit edit and preserves the earlier evidence.
Fit labels distinguish the displayed test, comparison and approval target.
Project verification reports mesh progress per check in the background.

New mesh plates carry coverage data for preview compositing. Existing
raster and movie edges use an approximation. Source media stay unchanged.
This build also incorporates the CPU launch and checkpoint safeguards in
PR #199 and explicit coordinate-axis normals from PR #200. Prepared legacy
adapters keep their recorded behaviour. Desktop regression checks do not
establish scientific validity or independent platform acceptance.

## dev291 — continue a paused search with its original areas

When edits on a refined reconstruction cannot be mapped to the starting fit,
the pilot still offers **Continue adaptive search** for a verified first-stage
pause. It shows the original area count and remaining iteration budget.
The later marks stay with their review. Preparing a separate correction from
them still requires valid surface correspondence.

## dev290 — pilot and atlas review integration

This build combines the dev288 surface checks and dev289 local correction
workflow with the reviewed changes in PR #198. The desktop package uses
the verified PyMeshLab wheel and tests mesh operations in an isolated
worker. Pilot reviews check the displayed candidate before saving.
Scientific reports distinguish unreviewed subjects from recorded decisions
and retain the distance metric saved with each atlas. Existing study
evidence and prepared search limits stay in place.

## dev289 — interactive corrections and protected follow-up

For eligible red brushes, **Prepare interactive correction** now leads to the
[same local fit](BOUNDED_ADAPTIVE_CORRECTION.md#matched-area-selection)
used with automatic detection. A paused protected search identifies the
actual retained fit and remaining budget. A separate high-precision trial
requires compatible protected initialization. Existing decisions, prepared
trials and limits are unchanged.

## dev288 — point-to-surface atlas review

New Deformetrica atlas screens use the [pilot surface P95](ATLAS_SURFACE_QC.md).
The absolute upper fence and manual decision policy are unchanged. The two
directions, repeat values, target diagonal and percentage accompany the
screen. Existing vertex-based reviews retain their method and bindings.
Scientific reports and comparisons identify each metric. See the
[metric inventory](RECONSTRUCTION_METRICS.md) for the separate Validation
Lab and calibration definitions. Reassessment of archived meshes belongs
in a separate record and cannot confer a visual decision.

## dev287 — return to a deferred shared fit

When the next check returns to a different specimen, the pilot now shows
the deferred result and keeps the most recent approval under its own name.
The [shared comparison](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md#comparing-shared-settings)
uses the original matched starting fields. Preparing a refinement carries
the verified compatible review made after the last trial was prepared.
The field, protocol, earlier approvals and iteration budget remain bound.
Reopening a check never grants approval or starts a computation.

## dev286 — compare shared settings across the pilot

The [shared comparison](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md#comparing-shared-settings)
pairs short fits to the same originals before a same-grid change to surface
width or noise. It pauses on evidence against a change and reuses completed
pairs. Only a separate decision can prepare a full trial or adopt reviewed
settings. With all individual shapes reviewed, a rejected common check can
stay open while the next untested specimen is prepared on the same settings.
Repeated refinements keep their bounded trial history. No short comparison
substitutes for an anatomical review or a completed common fit.

## dev285 — shared model calibration

The pilot distinguishes individual approvals, checks with one shared model,
the joint pilot and atlas setup. After the last individual review, a local
starting-fit choice for that form no longer blocks a verified check on a
different specimen. A new [bounded shared trial](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md)
can test a single field at the existing control limit when the sum of controls
across individual corrections exceeds it. A new two-step check fits the
original automatically only after the first fit passes its checks. Cancellation,
reopening and recovery do not authorize a new fit. Suitability and model
adoption still require explicit decisions. No native budget or QC gate changed.

## dev284 — shorter checks between pilot trials

Regional qualification can [reuse WSL startup and verified fixed
prefixes](REFERENCE_FIT_PERFORMANCE.md#regional-checks-in-dev284). The pilot
shows the check in progress, the elapsed check time and the current spatial
pass. A [repeated quality failure](BOUNDED_ADAPTIVE_CORRECTION.md#review-after-repeated-check-failures-in-dev284)
can return a newly prepared search to review. Existing contracts keep their
decision rules. No fitting objective, acceptance threshold or iteration
allowance changed.

## dev283 — background decisions remain visible on Windows

An eligible background event now requests a taskbar alert on the main
Windows window alongside its single system banner. The alert has no timer.
Windows controls the appearance of each cue. Foreground work stays quiet.

The pilot waits for the matching verified view before announcing a review,
including an interrupted correction or a prepared correction awaiting Run.
The common fit also signals when its transfer is ready to start. If atlas
completion occurred in the foreground and the user leaves during automatic
import, the ready result can still trigger one alert. Reopening a saved
result and automatic transitions remain silent.

## dev282 — review after cancelling the first correction and speed up Current

After a confirmed cancellation, the pilot can [reopen the exact saved
fit](BOUNDED_ADAPTIVE_CORRECTION.md#review-after-cancelling-the-first-correction-in-dev282)
for an anatomical decision. The stopped attempt and its reservation stay
in history. Newly prepared CUDA/KeOps adaptive Current corrections use
[combined distance and gradient reductions](REFERENCE_FIT_PERFORMANCE.md#adaptive-cuda-current).
Existing trials retain their execution profiles and approval requirements.

## dev281 — review a saved fit before running its correction

The [desktop review path](BOUNDED_ADAPTIVE_CORRECTION.md#review-before-running-a-correction-in-dev281)
now covers the immediate source of an unstarted adaptive correction. The
pilot can advance from a reviewed, suitable source without running the
prepared correction. Keep numerical warnings, visual decisions and shared
model coverage separate. The successor stays in the recorded history.

## dev280 — review before further pilot comparisons

The [desktop review point](BOUNDED_ADAPTIVE_CORRECTION.md#desktop-review-in-dev280)
also applies after resuming the first fit's surface checks. A stopped
comparison can expose the preceding completed fit for a separate visual
decision. An oversized native display reduction now falls back to bounded
clustering of the verified source for preview only.

## dev279 — retry regional checks without repeating completed measurements

The [regional checks](BOUNDED_ADAPTIVE_CORRECTION.md#resuming-regional-checks-in-dev279)
isolate dense self-intersection filters with individual watchdogs. They verify
and reuse exact contact sets and fixed-field evaluations across attempts for
the same saved fit. Older pilots can resume their checks without refitting.
They acquire reusable receipts during their first check in this build.

## dev278 — correction choices and detected areas

[Automatic and Interactive](BOUNDED_ADAPTIVE_CORRECTION.md#choosing-correction-areas-in-dev278)
share an inspected starting fit. Live and reviewed previews show numbered
search brushes, including unchanged areas verified through earlier trials.
The latest trial's profile determines the fitting objective. Area origin
alone does not determine it.

On an eligible individual regional review, **Better** and **Use this fit
and prepare correction** explicitly select the inspected field, save a
needs-improvement decision and request a standard protected successor.
The usual quality warnings and starting-field checks still apply.
The pilot prepares only a matching eligible request. **Run** stays separate.

## dev277 — compare manual and automatic area selection

On eligible single-specimen Varifold fits with CUDA and KeOps, the pilot
offers an explicit [matched manual correction](BOUNDED_ADAPTIVE_CORRECTION.md#matched-area-selection).
It uses the same protected local search and whole-surface P95 and P99 limits
as automatic correction. The standard manual action remains available.
Preparation records the selection source and starts no fit. Previously
prepared actions keep their saved profiles.

## dev276 — quieter desktop notifications

When any DiffeoForge window has focus, status updates stay in the app.
In the background, the desktop announces completed jobs, decisions and
failures that require attention. Reopening results, loading previews and
automatic pilot transitions stay quiet. A verified atlas completion gets
one notice even when result import follows. An import failure still alerts.

Repeated notices with the same content and event key share a ten-second
window. Different pilot reviews can use the same text. If system banners
are unavailable, the taskbar provides the alert. OS settings control delivery.

## dev275 — emphasize marking during pilot review

**show where this needs improvement** uses the primary button style in
editable pilot reviews and saved starting fits. Suitability and saving
use neutral controls. Highlighting the editor does not make it the
default Enter action. The existing preview, saving and approval rules apply.

## dev274 — visible pilot marking

In an editable pilot review, **show where this needs improvement** opens
the current fit's existing area editor. It stays outside scrollable
feedback and uses the same preview checks. Saving the marks and running
a fit are separate decisions. The editable saved starting fit uses the
same label. Read-only comparisons do not offer editing.

Prioritize inspection when the user has specific anatomy in mind.
Automatic correction is an explicit experimental option. In two guarded
comparisons, the detected areas improved while whole-surface P95 increased.
Both trials were withheld from automatic selection. Keep the existing fit
and inspect the features relevant to the study. No change to fitting or
approval rules in this build.

## dev273 — local fitting for automatic Varifold corrections

Eligible new CUDA/KeOps searches with automatic areas use a
[local residual](BOUNDED_ADAPTIVE_CORRECTION.md#local-residual-in-dev273).
The pilot labels the changed objective before dispatch and during review.
The first 40 iterations use the original grid. The full surface is checked
after each trial. An increase in whole-surface P95 or P99 prevents automatic
selection. Preserve the starting field for review even when the new local
distances improve. Manual searches and prepared actions keep their settings.

## dev272 — automatic correction without manual marks

An eligible individual **Needs improvement** review now offers
[automatic area selection](BOUNDED_ADAPTIVE_CORRECTION.md#automatic-area-selection-in-dev272).
Choosing a method from a settled pair can also prepare this search. The
pilot preserves that choice separately from anatomical approval. Marks and
explicit input concerns still take priority. Detection runs during preparation.
**Run** starts the search. Check dense surfaces for runtime and review both
the retained fit and the automatic regions before drawing anatomical conclusions.

## dev271 — adaptive entry from a reviewed ordinary fit

Eligible first corrections now [enter the search directly](BOUNDED_ADAPTIVE_CORRECTION.md#first-marked-correction-in-dev271).
The pilot can keep both original and reconstruction marks on the selected
frozen field. It checks up to 40 initial iterations within the existing 600.
After a cancelled single trial, **Prepare adaptive correction** creates a
separate action. **Run** remains explicit. Previously prepared searches and
the single-trial retry keep their own budgets and settings.

## dev270 — local movement before a plateau

New adaptive corrections use [width-local-v7](BOUNDED_ADAPTIVE_CORRECTION.md#movement-width-coverage-in-dev270).
When qualified trials show little change, the pilot checks narrower movement
on the same control grid and prioritizes untested marks. The first round can
reach quarter width within the existing comparison budget. Saved actions
and their extensions keep their original profile. The native optimizer,
surface measurements, protection checks and approval rules are unchanged.

## dev269 — pilot search, inspection and surface checks

Corrections prepared in dev269 use [history-local-v6](BOUNDED_ADAPTIVE_CORRECTION.md#matched-trial-history-in-dev269).
They can try the opposite weight direction after a setback and use matching
earlier trials to avoid repeating a loss. Prepared actions and extensions keep
their existing policy. Replay verifies the stored history on every load.

Independent surface measurements can share one supervised worker process.
Each comparison still has its own sampling protocol and mesh set. Adjacent
faces in material patches retain their original ordering. Across forms, the
comparison names the affected forms and measures when preferences reverse.
See [inspection and navigation checks](PILOT_DEAD_END_CHECKS.md).

## dev268 — pilot decisions and matched comparisons

Corrections prepared in dev268 use [response-local-v5](BOUNDED_ADAPTIVE_CORRECTION.md#response-to-local-errors-from-dev268).
The pilot tests combinations of settings that helped different areas, reports
per-area progress and can stop a flat search earlier. Prepared actions retain
their recorded search policy. Review remains explicit.

**Compare settings across forms** summarizes comparable ordinary fits using
verified history. Missing, provisional and conflicting evidence remains visible.
Chat follows the active recommendation after a setback. Repeated selections
and stale callbacks have [dedicated checks](PILOT_DEAD_END_CHECKS.md).

The [offline strategy comparison](PILOT_STRATEGY_COMPARISON.md) evaluates
three sets of final reconstructions and supports a separate held-out cohort.
Synthetic regression checks cover routing, search and measurement. Native
performance and anatomical benefit on independent data remain to be tested.

## dev267 — pilot recovery and verification

Choosing a different recovery test updates the pilot footer and chat together.
Preparation remains separate from Run. A prepared successor makes its parent
historical before the next reservation. Cancellation after verified checks
records the work once and stops the search. Unverified work stays reserved.
See [recovery checks](PILOT_DEAD_END_CHECKS.md).

Pilot reads decode verified manifest bytes for each caller and visit shared
metadata once per traversal. Cyclic bindings fail explicitly. Regional checks
share a surface index across repeats while retaining separate thresholds and
measurements. Refinement reuses the ordered split edges for saved ancestry.
No fit settings, sampling seeds, tolerances or iteration limits changed.

## dev266 — CUDA performance for adaptive Varifold fits

New adaptive CUDA/KeOps Varifold searches record a Float64 execution profile.
The worker combines surface reductions and splits long reverse convolutions
across GPU blocks. Existing searches and their extensions keep their original
execution path. No meshes, effort limits, tolerances or QC rules changed.
See [qualification and scope](REFERENCE_FIT_PERFORMANCE.md#adaptive-cuda-varifold).

## dev265 — pilot guidance across decisions

Pilot chat and the highlighted control now share a decision for each prepared
guided view. This covers explicit method choices, reviews, interruptions,
repeated input inspections and common-model recovery. Alignment decisions
are bound to the displayed inputs and recorded separately from approval.
The [journey checks](PILOT_DEAD_END_CHECKS.md) describe what the pilot can
infer from linked corrections. No optimizer, effort or QC threshold changed.

## dev264 — leave the review loop after cancelling a correction

After an interrupted adaptive fit, saving the inspected retained fit and
marks now leads to a separate preparation. Reopening respects an existing
selection. The old attempt stays closed with its original reservation.
The new plan needs an explicit Run. See [interrupted corrections](BOUNDED_ADAPTIVE_CORRECTION.md#interrupted-corrections).

## dev263 — iterative pilot corrections

New corrections can try different settings again when a continuation stalls
or a checked result loses a protected area. Each comparison round starts
from the best verified field so far. The pilot can change the weight of an
individual red area when it has its own surface term, including eligible
reconstruction marks with verified material coverage. It reports the round,
the purpose of the trial and the active or retained weights. The 600 updates
include discarded trials. The time limit remains optional.

Prepared actions retain their original search rules. The bounded search
cannot prove optimality or anatomical accuracy. See
[iterative search](BOUNDED_ADAPTIVE_CORRECTION.md#iterative-search-from-dev263).

## dev262 — adaptive search for marked areas

New adaptive corrections share a 600-iteration budget. **Limit correction
time** is off by default. When enabled before preparation, the limit includes
preparation and surface checks. Existing actions keep their recorded deadlines.
User cancellation, numerical safety checks and explicit review still apply.

After the first fit, the pilot can compare six settings for control density,
movement width and red-area weight. The starting field, material, protected
areas and surface-distance checks stay fixed across those comparisons.
The best qualified result can continue with its exact weighting. This is a
bounded search, with no guarantee of optimal or anatomically adequate results.
See [adaptive comparisons](BOUNDED_ADAPTIVE_CORRECTION.md).

## dev261 — stable adaptive comparisons

New local comparisons keep the baseline material and protections across
control-point and movement-width tests. The native reader and moving
surfaces use double precision. A fixed scale accounts for the combined
influence of nearby controls. The optimizer, iteration and time limits,
numerical checks and explicit anatomical review remain in force.

For a verified older wide comparison that stopped on a nonfinite objective
or gradient, **Prepare new adaptive correction** reuses the saved starting
fit and marks in a new action. **Run** is separate. A missing comparison is
reported as incomplete. Existing trials, reservations and approvals are
preserved. When another form is next, the separate atlas-model check also
stays visible outside the collapsed individual results.
See [adaptive comparisons](BOUNDED_ADAPTIVE_CORRECTION.md)
and [step scaling](PILOT_REGIONAL_COORDINATES.md).

## dev260 — finishing checks on a saved adaptive fit

An adaptive stage whose optimizer finished but whose surface checks failed
can now resume those checks from the same verified output. Open the latest
pilot and choose **Resume checks on saved fit**. Within the original deadline,
the controller can then run the remaining planned comparisons. After expiry
**Check saved fit only** runs a separate, bounded evaluation without further
optimization. No earlier stage is rerun and no visual approval is implied.

The fixed-field check detects triangles lost solely to single-precision
normal calculations. It transports the ordered double-precision coordinates
through the same fields, verifies the original face sequence and checks both
endpoints. Invalid geometry and missing evidence still block qualification.
See [bounded adaptive correction](BOUNDED_ADAPTIVE_CORRECTION.md).

## dev259 — adaptive comparisons and local progress

New bounded corrections preserve the exact control points of the reference
comparison. The next comparison adds local controls on both surfaces at
unresolved marks. The last uses those same controls at half the original
movement width. The 600-iteration allowance, two-hour deadline, protection
checks and user review remain in force. Existing actions keep their policies.

The pilot shows both P95 directions per mark and separates protected areas.
It distinguishes little measured change from a failed preparation. When the
comparison could not be prepared, review and reselect the saved starting fit
with its marks to prepare a new correction. The failed attempt stays available.
No scientific run or anatomical approval follows automatically.
See [bounded adaptive correction](BOUNDED_ADAPTIVE_CORRECTION.md).

## dev258 — pilot corrections and comparisons

Adaptive preparation writes compact UTF-8 action metadata and checks the byte
count before creating a new action or extension. The reader accepts existing
indented action files up to 16 MiB. Search pointers retain their 4 MiB limit.
The ledger still verifies the original content digest, marks, starting field
and effort. If an earlier preparation stopped before linking the new study,
reopen the last reviewed study and prepare the correction again. Starting it
requires an explicit Run.

The first Current and Varifold comparison lets the researcher pick a starting
method when both matching overlays have settled. The saved preference records
both views and leaves visual ratings unchanged. The orange original uses the
same line weight and opacity as individual inspection.

The common fit opens inside the pilot. Its preview shows a saved surface while
progress and elapsed time describe the current operation. Preparation, execution
and approval remain separate. The anatomy trace loads verified previews while
full-resolution measurements continue in the background.

## dev257 — consistent desktop previews

The workflow palette applies at startup and when switching themes. Check the
live pilot, atlas progress, QC, saved PCA figures and movies in both modes.
The comparison grids reflow when resized. Use the wheel to scroll stacked
views, Ctrl+wheel to zoom and a double-click to fit the view again.

The desktop adapts gallery backgrounds and captions in memory. Individual
saved files and the ZIP keep their original content. If interactive map
coloring cannot verify its vertex mapping, the Maps tab can show the saved
negative and positive plates for the selected component and map type. This
fallback does not repair or reinterpret the underlying correspondence.

## dev256 — Deformetrica-only execution

New desktop and command-line runs use Deformetrica. The experimental Modern
optimizer, remote execution path, benchmark commands and optional installation
extra have been retired. The desktop mesh worker still isolates native filters.
Deformetrica keeps its pinned Torch runtime separate from the desktop.

Use Open results for a completed legacy workflow. The read-only verifiers check
the bound manifests, artifacts and stored checkpoint data without importing a
compute backend. Legacy configurations are excluded from resumable projects.
Earlier release tags preserve the original implementation for reproducibility.

## dev255 — desktop workflow in light and dark

All seven workflow pages share the step navigation and a collapsible contextual
inspector. The pilot has its own comparison and review workspace. Start, stop,
QC and export actions still use their respective workflow services. The
presentation session recorder has been retired. Scientific visualization and
media exports remain part of the results workflow.

When maintaining the desktop, check both themes, narrower windows, reopening a
saved result, and the difference between selecting, inspecting and approving
a fit. The desktop regression checks cover interface behavior. Independent
usability review and biological validation remain separate.

## dev254 — continue the accepted optimizer step and morphospace history

Compatible compact joint atlas checkpoints retain the native objective reference,
accepted objective terms, gradient and per-block line-search step sizes.
Successors carry verified cohort and specimen distance measurements up to the
chosen checkpoint and use the original cadence for the 200- and 400-iteration
windows. The desktop distinguishes a checkpoint with saved optimizer state from
an earlier checkpoint that requires gradient and step-size initialization.
See [atlas stopping and continuation](ATLAS_MORPHOSPACE_STOP.md).

## dev253 — choose and compare atlas stopping rules

Atlas review offers the native Deformetrica 4.3 tolerance (1e-4) and a stricter
DiffeoForge preset (1e-6). For morphospace studies we recommend the distance
stability rule with cohort change below 1% and every specimen below 2%.
From a completed reference atlas, researchers can select a saved joint
checkpoint and continue to a chosen numerical tolerance, total iteration, or
morphospace threshold. Each stage has a separate destination. Researchers can
branch directly from any eligible earlier result and compare the exports.
See [atlas stopping and continuation](ATLAS_MORPHOSPACE_STOP.md) for the
formula, choice of tolerance and interpretation of the thresholds.

## dev252 — desktop notifications for finished jobs and decisions

The desktop posts a system notification when the atlas finishes verification,
when a fit or atlas pauses for review, and when the results are ready for
visual QC. Pilot work, validation, measurements, exports and decision prompts
also notify the researcher. A notification click returns to the relevant
window. The operating system controls banner visibility and sound.

## dev251 — display the selected atlas stop criterion

The live monitor and reopened result use the stopping rule saved for the
joint atlas. Optimizer-convergence runs display the configured tolerance.
Both morphospace-stability modes display the 200- and 400-iteration
comparisons. The checkpoint evidence used for continuation is still recorded.

## dev250 — keep the objective reference when extending a capped atlas

The desktop +300 action for a joint atlas with optimizer convergence and final
export now carries the original objective into the successor's tolerance test.
It reads the exact value from the inventoried first joint observation of a
completed run, including a run prepared with dev249. The successor stores the
reference in its protected provenance and native checkpoints. The line search
starts from the resumed fit. The confirmation shows the reference iteration.
See [atlas stopping and continuation](ATLAS_MORPHOSPACE_STOP.md).

## dev249 — reopen a pilot after a nested adaptive fit

A saved guided fit can lead from an adaptive action back to the common-model
study in the original pilot workspace. Desktop status and explicit reopening
now follow that link when its target manifest matches the saved checksum and
identifies the same pilot and exact predecessor. The completed calibration
then follows the usual review and apply workflow.

## dev248 — estimate atlas storage from the exported template

Reference surface atlases write the template connectivity at every flow time
point and in the final reconstructions. The start and resume estimates now use
that geometry for exports and count every subject at its actual staged input
size. Resume also accounts for a larger previously observed output. The
destination check reads free space again on refresh and shows decimal GB for
available, required and missing space. The gate compares exact bytes.

## dev247 — review a common fit in the individual fit viewer

Common fits open with the original and the current reconstruction in one view.
The suitability buttons appear directly below the question on a small screen.
The researcher can decide suitability there or open a saved comparison. An
explicit request for relative feedback opens that comparison directly. A
completed adaptive trial awaiting review opens its own reconstruction.

Preparing a separate common check after an approved adaptive correction now
starts a fresh stage contract. The approved shape remains the anatomical
reference even when the common model needs an earlier numerical starting field.
Individual correction history is available on demand. During transfer the
dialog shows native iterations when available and identifies the check phase.
Preparation and inspection start no fit. A completed transfer still has to
meet the retention and numerical criteria before fitting the original.

## dev246 — continue from the inspected comparison after a worse local fit

When a marked regional trial is rated Worse, the pilot offers the available
protected correction from the saved comparison if the marks match its review.
Changed marks can be checked on that earlier fit. An explicit alignment or
topology concern still leads to input inspection. Preparation requires a
separate Run. Requalifying a retained field on the same refined source grid now
carries its recorded material ancestry, so reconstruction marks continue to
identify the inspected faces. A different grid requires its own evidence.

An approved individual review advances to the next unseen specimen even when
its separate Better rating leaves numerical warnings. The warnings remain
visible, and choosing a field for further work on that specimen stays under
“Correct this specimen further”. Shared-model coverage still requires its own
checks. The Inspect fit viewer supports native maximize and restore from its
title bar alongside the existing full-screen control.

## dev245 — adapt a single deformation to several marked surfaces

New regional corrections with two or more red original-surface marks and optional
fixed marks assign a separate surface term to each red area. The terms share a
deformation, with capture widths measured on local material and weights normalized
by target area. Green material and surrounding-shape checks remain active.
Selection follows the reviewed material on each verified evaluation grid. The
same faces supply before/after errors even if their area changes; additional
control sites use the positions of that material on the current field.
The bounded pilot measures each geometric patch in both directions even when the
initial brush contains no fitted faces. A stalled outstanding area triggers the
existing baseline, added-control and movement-width contrasts within the cumulative
600-iteration and two-hour allowance. A reviewed ordinary field can initialize
the first guarded stage. A refined starting surface uses a zero residual on the
complete saved field. A qualified field can still have unresolved red areas.
Anatomical approval requires review.

In an isolated native three-projection fixture, three controls reduced only the
middle P95 appreciably. Twenty controls reduced all three errors but exceeded
the outside-motion bound. With those same controls and a movement width of
0.945 instead of 1.35, the three P95 values fell from 1.30 to 0.409, 0.095
and 0.198 mesh units with fixed and outside checks passing. Each contrast used
the same 40-iteration cap. This exercise covers synthetic geometry.

## dev244 — follow every improvement mark in protected local corrections

The protected capture procedure fits one projection at a time. After review,
the next action targets an outstanding mark from the inspected field and keeps
its fixed-area requirements. Existing single-area plans provide the initial
step when reopened. Each preparation still needs an explicit Run. The live
overlay identifies active, queued, previously targeted and protected marks on
the verified original target. Recheck all marked areas on the resulting fit.

## dev243 — choose a method after two unsuitable screen fits

After both Current and Varifold receive Needs improvement in a valid paired
screen, the pilot asks which method better preserved the specimen's shape.
Picking a method keeps both reviews and opens refinement from the chosen fit.
A tie prepares both methods with the same settings on the next untested pilot
specimen. If all selected specimens have been screened, the chooser explains
that limit. Cancel leaves the decision open. Pilot chat follows the same choice.

## dev242 — keep pilot guidance tied to the action the researcher can take

The review footer and Pilot chat use the same highlighted action. Once both
methods have been reviewed, reopening the result follows the method selected
for repair. A blocked adjustment opens alternatives on the selected fit.
Stopped single-form trials open their retained marked fit or the attempt details.
Choosing a different test leads to a separate preparation and an explicit Run.
The prepared trial displays its recorded iteration limit. See the
[pilot workflow checks](PILOT_DEAD_END_CHECKS.md) for the complete journey.

## dev241 — reopen a stopped local fit and keep meshes visible during review

After a numerical stop, the pilot identifies the retained starting fit and its
marks. Each proposed adjustment is checked against that fit. An unavailable
adjustment leaves the other choices and saved-fit inspection accessible.
Individual and common-model reviews keep their meshes above a separately
scrollable assessment, including when the reviewer opens an approved alternative.
See the [workflow and recovery checks](PILOT_DEAD_END_CHECKS.md).

The installed Windows build came from [ec1bfec](https://github.com/heinjenny95/DiffeoForge/commit/ec1bfec80b1967081af6b0b57782b03353262dd6).
Its 91 release checks passed against the packaged source and frozen code.
The [subsequent test changes](https://github.com/heinjenny95/DiffeoForge/commit/26e6f90cb6eb1b96cb47e9027f2f3307fc3407d0)
updated fixtures for worker events and starting-fit choices. For the next
usability check, follow the first-use task in the workflow checks above.
Longer-run [fit performance comparisons](REFERENCE_FIT_PERFORMANCE.md) and
independent anatomical review remain open.

## dev240 — carry marked material through corrections and recover pilot decisions

Corrections on a refined reconstruction follow the verified parent faces from
the inspected mesh into the next preparation and its quality checks. Saved
starting-fit choices and anatomical approvals take priority over an earlier
adaptive recommendation. The review can recover from an unavailable correction
or a failed reload, and a retried candidate reports its latest attempt.
The atlas parameter review also identifies the verified learned template and
control points when reopening older pilot handoffs. See
the [workflow and recovery checks](PILOT_DEAD_END_CHECKS.md).

## dev239 — reuse an approved specimen's deformation

When preparing a shared-settings check, the pilot can start from the approved
specimen's complete field on matching template and control points. The
preparation binds the saved momenta to their source and target. A new specimen
can use the approved settings and control points while learning its own field.
The prepared view identifies the source of each start. See the
[common-model workflow](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md).

## dev238 — review progress and anatomy separately

The common-model review first compares a trial with its reviewed starting fit.
The researcher can record that the marked features improved and that the result
still needs work. The approved individual fit is available for the anatomical
decision. The next-step policy reads the comparison for the relevant starting
fit and marks, including when another saved fit was inspected later.

New proposals give the remaining individual reviews priority. The next action
names the specimen and distinguishes a shared-settings check on one form from a
joint cohort check. Older prepared trials keep their recorded settings and
approvals. The laptop review keeps the previews together above a scrollable
assessment. See the [common-model workflow](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md).

## dev237 — carry approved anatomy into common-model testing

New guided pilots first try a marked correction on a basis the common model can
use. New method screens share the regional field's RK2 integration with at least
37 time points, which can take longer than a coarser screen. The pilot checks a
proposed shared revision on another form before expanding its use. Existing
pilot contracts retain their recorded basis and budgets.

A saved composed individual fit can serve as the target of a separate transfer
experiment. The pilot measures the resulting shared field against the original
specimen and its saved marks. Further fitting to the original requires passing
transfer checks and an explicit Run. Using that original-target result in the
pilot requires its own review. The [common-model review](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md)
describes the comparison across the transfer, common fit and atlas.

## dev236 — compare the common fit with the approved individual fit

The common-model reviewer opens the approved individual fit for the same
specimen alongside the common result. Each pane identifies the test and shows
the saved P95 and P99 surface distances when available. The numerical starting
fit has its own label. Before a shared-control trial runs, the pilot explains
which field supplies the start and which approved shape the user will compare.

New relative ratings record the visible comparison and its relationship to the
numerical start. Switching the comparison clears the previous rating. A rating
against the approved anatomy can guide a bounded setting test. An unchanged
continuation requires the existing progress checks and a qualifying comparison
with the actual numerical start. See [common-model review](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md).

## dev235 — reopen the saved pilot after closing it

Closing an unfinished pilot refreshes the saved-pilot action even when a resumed
project has no active preflight or in-memory calibration plan. Opening a saved
pilot shares evidence verification within each request, and a missing binding
returns a visible error. Reading a saved study does not prepare a replacement.
The pilot window shares the main window's recording switch. It can turn capture
on or off and finish or start a new recording while the pilot stays open and
keeps its review and computation state.

## dev234 — guide a refined saved field to a protected local test

The pilot checks whether a selected saved field was qualified on a finer
original material grid than its warm initialization uses. When the correction
requires preserving that field as a prefix and preparing new residual controls,
the primary action prepares a single protected local trial. It keeps the selected
field and marked areas. Adaptive preparation checks the same compatibility before
sealing an action. Numerical checks and explicit Run remain required.

## dev233 — advance from a selected saved pilot fit

A protected correction uses the saved fit explicitly chosen by the researcher.
The automatic same-start method comparison remains available when its starting
field matches that choice. If the proposed correction is genuinely unavailable,
the pilot reports the reason and keeps marked-area editing and earlier fits
accessible. It no longer asks for the same selection again. Numerical warnings,
approval state and the separate Run action retain their meaning.

## dev232 — keep the atlas choices in review

Checking linked atlas choices keeps the user on Step 3 while verifying the
updated configuration and Deformetrica readiness. Continue opens supervised
execution once readiness passes. Initial project setup retains its own
navigation.

## dev231 — opt-in open-ended morphospace stopping

The atlas review can explicitly select automatic stability without a joint
iteration limit. The native joint estimator keeps the two stability windows,
live observations, cancellation, and technical stops. Separate initialization
keeps its own bounded settings. See [atlas stopping](ATLAS_MORPHOSPACE_STOP.md).

## dev230 — independent atlas initialization and stopping policy

The atlas review offers separate choices for initialization and stopping.
Opted-in GradientAscent runs preserve accepted joint checkpoints for
morphospace stability diagnostics. Automatic mode can continue beyond a native
tolerance hit within the configured budget. Native review mode supports an
explicit, protected +300 successor after a verified tolerance stop. See
[atlas initialization and stopping](ATLAS_MORPHOSPACE_STOP.md).

## dev229 — atlas stop diagnosis and pilot correction routing

This version includes the completed atlas diagnosis, zero-start individual
initialization and protected missing-surface correction below. The Windows
package uses the existing bundled desktop and Deformetrica reference workflow.

## Read-only diagnosis after a native tolerance stop

Completed GradientAscent results show the native stop and recent logged totals
and weighted fit error. The 10- and 50-iteration comparisons account for gaps
and printed rounding and identify the unlogged tolerance-triggering step.
Direct initialization, visual quality review and the existing capped +300
action retain their roles. See [terminal diagnosis](ATLAS_TERMINAL_DIAGNOSIS.md)
for checkpoint and provenance requirements of a future explicit continuation.

## Fixed-basis individual initialization from zero

A separately prepared Deformetrica project can fit every specimen from zero
momenta on an explicitly supplied initial template and control-point grid before
joint optimization. The initialization record binds the exact input bytes and
ordered cohort and requires the same individual cap as the fresh joint run.
The desktop review identifies the initialization and its starting basis. This
route requires no pilot results and claims no anatomical approval. Existing
pilot-backed initialization choices remain available on their setup review.

## Focus protected capture on missing original surfaces

The pilot can prioritize one marked original-surface gap even when a correction
also contains a reconstruction-side mark. It requires repeated original-to-fit
surface measurements and zero selected fit faces inside the marked volume. The
proposal retains the selected field and all instructions, names the active area,
and uses the existing protected-capture checks and iteration allowance.

## dev228 — Validation Lab handoff and Deformetrica visual review before PCA

Validation Lab verifies the effective pilot plan against the original plan and
the saved completed study before staging comparisons. Each comparison starts
from the bound original template and its own control grid.

The desktop opens the full cohort for visual QC before fitting PCA. An empty
flagged queue starts PCA automatically. Each required reconstruction needs a
verified inspection and decision. Implausible removes the specimen from the
PCA input and morphospace. Uncertain keeps it in the analysis with a QC warning.
Each PCA snapshot binds its cohort to the exact finalized review. The fitted
atlas and historical analyses stay available on disk.

## dev227 — route one-sided marks to a protected test

A red mark can contain surface from only one of the two meshes. The pilot checks
this on the verified working fit before offering adaptive correction, and offers
one protected local test when eligible. The test uses the saved starting field
and marks. Existing reviews, numerical checks and sealed adaptive budgets keep
their meaning. See [bounded adaptive correction](BOUNDED_ADAPTIVE_CORRECTION.md).

## dev226 - earlier review for costly local corrections

A first 600-iteration protected correction from a legacy gradient-ascent
field receives a 120-iteration checkpoint if its measured starting fit
suggests at least 20 minutes of fitting at the full allowance. The checkpoint
uses the same scientific mesh data, objective, time grid and surface checks.
It can lead to one explicitly reviewed continuation with up to 480 more
iterations on the same field and marks. Every open marked area must improve
and all numerical and protection checks must pass. The optimizer history
starts anew. Previously prepared work retains its recorded allowance.

The local result shows directional P95 changes for each measured problem
mark, along with the check failures and separate fitting/check times.
Repeated guidance in the same prepared view reuses exact, already-bound
mark measurements. Historical results lacking the new reconstruction's
triangles remain inspectable without blocking work on the selected fit.
The correction editor draws the selected 3D box at its exact saved bounds.

This is an earlier decision point. Full qualification can still take time,
and continuing both stages can repeat checks. The new checkpoints do not
alter the adaptive 600/+300 route or establish an overall speedup or better
anatomical fits.

## Keep the selected fit available when an older mesh lacks its marked faces

A mark placed on a qualified reconstruction can reference subdivided faces
that were never present in an older fit. The background pilot view now omits
that optional historical measurement when no exact material mapping exists.
The selected fit and its current marks still need exact validation. Changed
files, invalid face IDs and broken ancestry still fail verification. Historical
fits and feedback remain available, and no fitting or acceptance settings
change.

## Guided local fit result clarification after dev225

The prepared single protected local fit displays its own iteration allowance
before Run. A capped regional result shows the local P95 gain when recorded,
the specific surface checks that failed and review guidance before more
iterations. Fitting and qualification time appear separately. This
presentation change keeps iteration and qualification decisions as recorded.

## dev225 — recommend continuation after a productive adaptive fit

After the initial adaptive 600-iteration allowance is spent, the pilot can
offer **Prepare +300 iterations** when the retained fit still makes measurable
progress on every open red area and passes protection and qualification.
The extra allowance requires a separate Run and uses the exact saved field and
regional objective. The footer explains the measured improvement and leaves the
retained fit available for review. See [eligibility and workflow](BOUNDED_ADAPTIVE_CORRECTION.md#evidence-for-an-extra-300-iterations).

## dev224 — bounded adaptive correction and pilot interaction stabilization

New eligible individual red/fixed corrections can share a durable allowance of
at most 600 optimizer updates across continuation and controlled residual tests.
The exact selected field and physical objective remain bound; failed quality
results do not silently become new seeds. Preparation and checks share the
declared deadline. The interface reports cumulative effort and opens the verified
retained result for explicit review. Existing contracts and approvals stay intact.
Unfinished-pilot emphasis, closed-dropdown wheel handling, pre-first-point 3D box
settings and exact repeated endpoint reuse accompany this stabilization. See
[behavior, acceptance and limits](BOUNDED_ADAPTIVE_CORRECTION.md). Native scientific
validation and tested package installation remain separate completion gates.
An explicit marker in newly prepared bounded configurations isolates later
compiler-helper Python imports from the active run's startup hooks. Historical
unmarked startup assets retain their exact bytes; fixed-field derivatives clear
the marker on a copy.

## dev223 — make a provisional starting-fit choice explicit

Better feedback with unresolved quality checks no longer silently selects an
older comparison. The pilot lists the reasons and both saved sources, then asks
the researcher to inspect and explicitly save a starting fit. Cached proposals,
fresh preparation and direct transition paths all respect that decision gate.
Narrower local reviews can offer editable green preservation drafts; overlapping
removed regions are explained rather than silently converted. Numerical checks,
existing prepared/running contracts and saved approvals remain unchanged. See
[starting-fit choice and retained areas](PILOT_STARTING_FIT_CHOICE.md).

## dev222 — selectable live preview detail

The pilot's live display offers Light (1,600 triangles per surface), Balanced
(6,000) and Detailed (16,000). Resolution switches prepare a new request without
refitting, preserve the last labelled snapshot and camera, and reject stale
generations. Actual fit/target triangle counts are shown. The passive observer
keeps its 20-second publication limit, bounded samples and short viewer lease.
Higher detail adds display work; it does not change scientific geometry or
optimizer settings. Existing version 1 trials retain their original protected
publisher and explicit Light-only support. See
[live preview resolution](PILOT_LIVE_RESOLUTION.md).

## dev221 — keep marked material when post-fit checks refine the grid

Reconstruction marks now follow verified exact child-face ancestry when spatial
qualification refines their original material grid. The current and retained
surfaces, feedback measurements and later baseline capture use that support
without rewriting mark journals. Missing or changed ancestry still fails closed.
Normally completed fits whose later checks failed can resume checks explicitly,
without another optimizer launch or native-output mutation. The view identifies
incomplete checks instead of offering unrelated failed-backend recovery. Native
continuation effort, numerical gates and saved approvals retain their meaning.
See [material verification and recovery](POSTFIT_MATERIAL_RECOVERY.md).

## Reconstruction points in overlays

The correction editor now tests a reconstruction click against the displayed
reconstruction layer before resolving its exact surface point. It no longer
requires an original-preview face at that pixel. Real mouse journeys cover
visible overlay material inside an original opening, its exact face binding,
save/reopen, active-preview misses and original/green source switching.
This source fix follows the dev220 delivery. Source qualification and local
package/installation evidence remain separate. See
[click behavior and verification](OVERLAY_RECONSTRUCTION_PICKING.md).

## dev220 — follow reviewed successors through the next preparation

A verified Better rating of a completed individual successor now supplies the
same working field to selection and next-action guidance. A newly marked local
problem takes priority over a passive historical fit comparison. Inspected
feedback-only fits use the same eligibility checks in presentation and fresh
preparation; Better does not create anatomical approval. Existing iteration,
geometry and retained-area safeguards remain in force. Comparison preparation
handles errors, cancellation, replacement and closing without stale loading text
or applying a choice to a newer view. See [journeys and limits](PILOT_SUCCESSOR_JOURNEYS.md).

## dev219 — follow the selected pilot field

Choosing a saved comparison fit or its method card now supplies the same
verified starting reference to the next-step recommendation. Empty marks no
longer imply an alignment problem or reopen the comparison. Existing verified
parameter/local tests remain explicit preparations, with separate Run and review.
Selected-source concerns and green-reference conflicts retain their safeguards.
See [selection behavior and checks](PILOT_SELECTED_SOURCE_GUIDANCE.md).

## dev218 — mark reconstruction defects and continue reviewed fits

Saved-fit choices name both methods and use equal emphasis for an unranked pair
or a measured local trade-off. Reconstruction-surface corrections bind the
inspected output and material faces, including areas without original surface.
The editor keeps its controls separate from the canvas at small window sizes.
An eligible improving capped individual/local fit can present continuation in
the visible next-step area with its exact retained field and existing budget.
Objective progress and surface improvement remain distinct. Isolated performance
qualification tools do not change production fitting defaults.
See [behavior, verification and limits](V218_PILOT_FOLLOWUP.md).

## dev217 — inspect scientific sensitivity across saved atlases

Compare one declared metadata contrast on verified paired specimens across
saved atlases. The report compares all retained PCA dimensions and PC1–PC2,
paired distance ranks, and mean displacements on proven shared material vertices.
An exact template-point view shows both endpoints for the selected specimen.
The pilot opens local trade-offs and compares joint geometry to the preserved
approved individual fit. The pre-atlas check prepares a fixed basis for new
surfaces, with execution via CLI. Validation Lab and final visual review show
local surface inspection markers. The known-deformation benchmark
prepares copied meshes and measures recovery at declared doses with zero controls.
See [atlas sensitivity and the prospective validation study](ATLAS_BIOLOGICAL_SENSITIVITY.md).

## dev216 — lightweight live preview during a pilot fit

While an eligible guided fit runs, the pilot can display a reduced overlay
below the fit information. The label names the accepted iteration displayed.
The optional control-point layer shows a bounded sample of the advected
controls at the end of that deformation.

The display uses up to 1,600 triangles per surface and samples an already
computed native endpoint at most once every 20 seconds. A short viewer lease
and one background publisher bound the extra work. When the viewer is hidden
or the publisher is busy, frames can be skipped. The fit uses the existing
optimizer and review steps. The observer is included in newly prepared,
supported single-specimen trials with a frozen template and control basis.

## dev215 — one guided next action after reviewing a fit

The fixed footer uses the reviewed starting fit's verified default adjustment.
When it recommends a compatible surface-matching test, the footer offers that
test and the paired control-point comparison is an optional tool. The pair is
the main action when the same recommendation calls for more control points
and the verified comparison uses that starting fit. Pending reviews and
verified local or retained-fit actions keep priority. Preparing a test and
starting its optimizer remain explicit steps.

## dev214 — correct a fit by clicking the surface

The pilot review opens the original and fitted surfaces in a shared view.
Red points ask for a local correction. Green points ask the next test to keep
the selected area in place. The viewport reuses bounded display geometry and
resolves clicks against the active surface's original-resolution faces. Red
areas are measured in both directions. When the evidence is clear the pilot
offers a correction for the researcher to confirm. Full detail is optional.

Saving corrections exposes the protected regional test in the fixed footer
when the saved fit and marks can prepare that test. The previous fit remains
available for comparison. Preparation, fitting, and visual approval remain
explicit steps. The local test uses the existing optimizer and retains its
quality checks and configured limits.

## dev213 — explain and recover from the next pilot decision

Shared capture and detail check the configured scientific template before
starting the optimizer. The check reuses exact template hashes when the surface
is unchanged. Old and new failures show the relevant inspection or proven
recovery action. Continuing verified saved surface checks does not refit.

A narrower review of a protected fit can propose that saved fit at the next
decision, with editable Improve and Retain suggestions. The researcher confirms
these marks on the saved fit before another local test. Explicit alignment
concerns open the saved template and specimen overlay.

Common-fit recommendations use the verified individual comparison and prior
tests to justify a targeted iteration, capacity or attachment experiment.
Remaining marks must show a reliable local gain for an unchanged continuation.
The pilot can stop the bounded search and offer the retained fit. The fixed
footer and English Pilot chat use the same verified reasons and inspection
actions. Saved review decisions, native tolerances and configured iteration
limits keep their recorded meaning.

## dev212 — faster display previews in the pilot

Pilot overlays use a 4,000-face display budget per mesh. They can reuse a
previously saved display proxy when its source hash matches. A shared cache in
the calibration workspace carries that preview across attempts and reopening.
Concurrent prefetch and foreground requests share one reduction. Prefetch
prepares the first required pair. The fast reader parses validated classic
binary VTK display geometry as arrays, including bounds and exact connectivity.

Preview polygons are only for display. Optional full detail and exact original
coordinates for region marking remain available. Fine openings and ridges may
require full detail. A cold load still includes original-file verification and
surface reduction. Numerical acceptance and scientific input checks are unchanged.

## dev211 — generate contextual Pilot chat answers in English

Pilot chat uses English for its interface and replies. It accepts German and
English questions. The local model generates a short answer from the question,
the previous two turns and relevant pilot guidance. For marking questions, the
model explains the user's observation and the distinction to check. DiffeoForge
renders the exact editor choices, including the cavity-opening and wall-shape
alternatives. Review and fit actions still bind to the verified pilot view.

The Windows sidecar accepts the pinned [Qwen3-4B Q4_K_M](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/bc640142c66e1fdd12af0bd68f40445458f3869b)
and the existing Qwen2.5-1.5B weights, with Qwen3 preferred when both are present.
The model stays on the CPU, uses the pinned executable and runs offline. The
interface labels generated replies and falls back to built-in guidance during
fitting or when the local model is unavailable or its reply fails validation.
The normal installer contains the chat integration. Model weights are staged
separately. Read-only chat never changes a saved review or dispatches a fit.

## dev210 — answer questions about marked fit defects

Pilot chat now explains the existing area instructions for extra surface in a
cavity, a changed opening, a deformed cavity wall and a missing original
feature. It answers those questions before suggesting a fit action, cites the
exact editor options and leaves the review to the researcher. The distinction
depends on the investigator's observation of the original and reconstruction.
The chat does not infer surface connectivity from a text description or run a
control-point comparison. No change to stored marks or scientific settings.

## dev209 — return to a partial fit and ask Pilot chat

After a local review reduces the number of problem areas, the footer offers
that saved fit as a working source. When both arms of a control-point comparison
are rejected as unhelpful, the footer offers the earlier partial repair if it
is the verified preceding result. Otherwise it offers the exact comparison
seed. Numerical quality warnings follow the selected fit. The researcher can
confirm good areas to retain, keep the remaining Improve marks and prepare a
protected local trial only when the selected field passes preparation checks.

**Pilot chat** answers German and English questions about the current guided
stage. It names verified inspection actions and opens them after a click. A
reply cannot edit marks, approve a fit, prepare a trial or start computation.
It keeps the conversation in memory while the chat is open. The reviewed scope
and available actions come from the same prepared view as the pilot footer.
Each selected action checks that the view is still current.

For ambiguous phrasing, a separately staged Windows x64 sidecar can classify
the question on the CPU. It uses pinned [llama.cpp b10566](https://github.com/ggml-org/llama.cpp/releases/tag/b10566)
and [Qwen2.5-1.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9).
The model receives the question and up to two previous questions. It returns
one topic from a finite list. DiffeoForge supplies case facts, answer text and
buttons. The model uses no network and receives no automatic access to meshes,
notes, logs or saved-fit paths. The sidecar is optional, with built-in replies on
all platforms and during local fitting. Set `DIFFEOFORGE_PILOT_ASSISTANT_DIR` to
an explicit verified sidecar directory or place it in `pilot-assistant` under
the per-user state directory. Set `DIFFEOFORGE_PILOT_ASSISTANT_OFFLINE_RULES=1`
to use built-in replies only. The ordinary installer carries the chat code.

## dev208 — inspect inputs after an unhelpful fit change

After rejection of a protected local fit or of both arms of a matched
control-point test, the fixed footer can show **Inspect template and
alignment**. This action uses recorded visual comparison feedback, a failed
local quality check, or measured regression or unclear progress on the same
marked areas. The viewer compares
the original template and target in their saved coordinate frame.

Pending reviews and suitable fits keep their existing next actions. A
reported improvement or a measurement from different marks leaves the normal
recovery options available. The input check opens a read-only preview and
keeps repair options accessible. Run still requires an explicit action.

## dev207 — use saved evidence to choose the next pilot action

After an unsuccessful individual fit, the pilot can open reviewed Current and
Varifold fits of the exact same specimen in linked views. It uses repeated
geometric distance measurements against the original and names both saved
trials. Coarse regions direct inspection. The researcher decides which features
matter anatomically and explicitly selects a working fit.

The footer proposes one next action before the optional controls. Meaningful
saved comparisons need no fitting. Repeated unsuccessful trials can prompt
an input inspection. Confirmed local detail or distortion marks can prompt one
fitting adjustment from the named saved field. Preparing the test preserves
the existing geometry, reviews and run evidence. Run starts the prepared test.
Selecting a prior field also binds subsequent density tests to that exact
field, even if a newer fit is available. For difficult ordinary single fits,
automatic continuation requires measured improvement on the marked areas.

## dev206 — fit recorded windows to the video frame at high DPI

Process recording fits the active owned window to the video frame using
physical video pixels. Window and popup captures use the same scale as the
cursor and click markers, including on displays with fractional scaling.
Pilot review can fill the available video area when opened full screen.
The correction applies when capturing new frames.

## dev205 — earlier control-point comparison and full-screen pilot review

After an unsuitable ordinary single-form fit with high or extreme expected
disparity, the pilot offers one matched control-point comparison for the form.
The existing and 50% larger bases start from the same saved deformation. The
added controls start at zero momenta. Both trials use the same integration,
objective, stopping settings and allowance of 40 iterations. Run explicitly
starts the comparison. Each result needs its own visual decision before reuse
and carries its exact control basis through subsequent checks. The paired
surface measurements report regressions separately from sampling-level gains.

The pilot and its fit viewer have full-screen controls. The viewer enlarges the
mesh area and keeps access to the existing review controls on smaller screens.

## dev204 — preserve the time grid of a selected pilot fit

A single-form density, detail, weight or smoothing trial that reuses an
inspected fixed field inherits its integrator and time points. The original
screening configuration still supplies the defaults for fresh fields. The
existing field, topology, geometry and source checks continue to apply.
Selecting an earlier fit and preparing its successor keeps the stored fit
and review evidence. Preparing the successor does not start a solver.

## dev203 — choose how to start the full atlas

After completing a guided Deformetrica pilot, choose **Atlas initialization**
in the parameter review. Individual fits on the fixed pilot basis are the
default. Direct joint start skips that stage. It reuses the saved pilot
momenta and starts the remaining specimens with zero deformation. Both
choices fit the same full cohort in the joint optimizer. Direct start saves
initialization time. Overall runtime, final fits and the deformation-based
PCA can differ.

The alternate choice creates a separate configuration and requires review
before launching. The saved pilot, approvals and previous runs are preserved.
Optional checks tied to the prefits remain available on the individual-fit
route. Final atlas quality review applies to both approaches.

## dev202 — compare pilot checkpoint continuations

The time-resolution footer compares the selected saved continuation with the
checkpoint it resumed. It displays the iteration interval, the change in logged
optimizer cost and the size-normalized surface-distance P95 across specimens.
The surface summary counts improvements and regressions and names the specimen
with the largest increase. It requires the same complete cohort and metric.
Existing approval, time-resolution and native convergence checks remain separate.
The researcher chooses between another continuation and provisional completion.

## dev201 — inspect existing mesh alignment

The Deformetrica setup screen opens the alignment viewer directly from
**Existing alignment**. It overlays the selected template and subjects in
their supplied coordinates and supports individual shaded surfaces and optional
original detail. The researcher confirms the existing alignment separately
before parameter guidance. The viewer supports VTK, PLY, OBJ and STL through
the existing surface readers.

## dev200 - isolate Windows reference execution from WMI startup

Windows run manifests record the local OS build and process architecture without
querying WMI. The frozen Windows reference execution worker excludes setuptools
and its runtime hook, which otherwise makes a second WMI query during startup.
Both calls loaded endpoint inspection DLLs on the affected workstation. Crash
dumps show a Windows certificate-store callback attempting to rearm a wait with
an invalid handle type. The dumps do not identify which component invalidated
the handle. Windows certificate and endpoint security settings are unchanged.

A worker that exits without a terminal event reports its operating system exit
status. After a failed optional optimizer continuation, a previously verified
and visually approved candidate can still be selected explicitly. Retrying uses
the existing declaration. Saved approval, time resolution, and optimizer stop
evidence are verified independently before pilot completion.

## dev199 — desktop guidance and result review

The application uses the blue D from the DiffeoForge wordmark in its
window, Windows executable and installer shortcuts, and macOS application bundle.

The setup screen asks researchers to place corresponding anatomical landmarks
and verify orientation, overlap and scale before fitting. The guided pilot
keeps the active common-model action in view and places eligible continuation
beside provisional completion in time-resolution review. A completed continuation
selects its new result for review and retains the earlier approval on its saved
fit. The Atlas screen keeps the current execution phase and last reported
iteration in view.

The PCA viewer distinguishes synthetic SD endpoints from the observed score
range. The observed-range plate is prepared from existing PCA coefficients and
uses the same viewing scale as the SD plate. PCA score plots open the exact
original and reconstruction from the reviewed run with linked cameras. The
Maps tab labels its fixed scales for the loaded atlas. See
[PCA visualization exports](PCA_VISUALIZATION_EXPORTS.md).

## Desktop import with existing alignment

New Deformetrica projects can import PLY, OBJ, and STL when the researcher
confirms that the supplied meshes are already aligned. The project publishes
verified VTK copies using the supplied surface coordinates and connectivity
and records the source and output checksums. The pilot retains its selected
specimens and binds their converted files by name and checksum.

## dev198 - bound automatic pilot workload

New pilot recommendations still start with the central form and add the
farthest uncovered forms. The automatic budget is the rounded square root of
the cohort size, limited to 4–12 slots and to the available subjects. Coverage
can finish before that budget. Mandatory subjects and stratum representatives
can raise it. The plan reports when forms remain outside the descriptor radius.
Researchers can set a larger pilot size manually.

Existing pilot plans, fits and review decisions retain their saved contracts.
The Windows private-alpha runtime uses the verified v197 Windows baseline
with the bounded coverage recommendation and the dev198 version stamp.
Its pinned source is 59c6c1eadf523562c1781323165007a00f0f42a5.

## dev197 — macOS colleague packages

Intel and Apple Silicon packages reuse the verified Windows v197 application
source. Independent macOS 15 and 26 runner checks passed for both downloaded
images. See [package provenance and scope](MACOS_V197_PACKAGING.md).

## dev197 — reopen marked joint pilot results

Regional feedback on a saved joint pilot measures the checked reconstruction
for the named specimen. The same endpoint hash checks still apply to the
cohort. This restores next-step preparation after a joint review with marked
regions, using its existing fits and visual decisions. The Windows private-alpha
build adds this repair to the dev196 runtime snapshot.

## dev196 — size the pilot from measured form coverage

New automatic pilot plans keep adding the farthest uncovered surface form until
every subject is within the descriptor radius of a selected form. There is no
default six-subject cap. The desktop count can reach the cohort size. The radius
is 20% of the cohort descriptor diameter, with a 0.75 floor in normalized
surface-descriptor units to avoid over-selecting similar forms. At least two
subjects are retained for a cross-check. Required subjects and declared strata
remain binding. The stop checks all remaining distances, including when a
nearby medoid follows mandatory subjects.

Plan details show the achieved descriptor coverage. A smaller manual plan
identifies the coverage shortfall before the first fit. Descriptor distances
are a geometry heuristic and visual fit review remains necessary. Saved
plans, their approvals and their existing execution contracts are unchanged.

The Windows private-alpha build uses the installed dev195 source baseline plus
the pilot coverage change and dev196 version stamp. Other development changes
are outside this runtime snapshot.

## dev195 — make the starting-fit review opt-in

New pilot finalizations prepare an uninterrupted joint run by default. The
starting-fit screen is available as an unchecked option beside **Prepare atlas
with saved pilot fits**. Selecting it creates a linked configuration that can
pause before the first joint iteration for substantial findings. Clearing it
when preparing from a saved dev194 pilot also creates a linked configuration
if necessary. Step 4 states the bound choice before execution. Previously
written contracts, including an interrupted pilot finalization retry, keep
their original settings.

## dev194 — inspect local starting-fit discrepancies before joint optimization

New preserved-pilot atlas preparations screen the initialized surfaces outside
the pilot at iteration zero. The existing initializer fields are reused. The
screen checks connected areas in both point-to-triangle distance directions and
uses the selected attachment scale. It displays the largest local marks on each
flagged comparison. Priority weights the peak by the square root of the affected
area fraction. The strongest findings require review. Smaller findings are
advisory and remain in the receipt. With no required review, the joint run
proceeds directly. Otherwise it resumes from the saved checkpoint and with the
same joint budget after explicit review. A cancelled or rejected review preserves the checkpoint
and all prior pilot decisions. Numerical tolerance remains separate from visual
approval. The screen cannot guarantee that a later joint result preserves every
feature, and final atlas review remains required.

Opening a saved pilot and preparing a new atlas creates a separate screened
configuration. Existing prepared configurations and their continuations retain
their saved behavior. The optional ten-iteration pilot-anatomy comparison is
separate from the new initializer screen.

## dev193 staged — carry pilot continuation effort into the atlas budget

New final configurations include matching completed native checkpoint
continuations when recommending iteration headroom, even if the researcher
keeps an earlier suitable field. Source/event identity, cumulative counters,
native stops and rejection state constrain that evidence. No field or approval
is adopted by the budget calculation. The same allowance reaches native atlas
XML and fixed-basis initialization. Version 2 provenance explains the included
continuations. Existing completed configurations and valid legacy finish retries
retain their exact saved contracts. The Windows private-alpha package is built
and verified, including a probe bound to the product's exact frozen Python
archive and bundled schema. All 80 focused software cases passed. Installed
dev192 and active scientific work remain unchanged; dev193 is staged and has
not been installed or uploaded to Drive. Package verification is separate from
native scientific convergence, clean-machine colleague acceptance and release.
See [policy and verification](PILOT_ITERATION_BUDGET.md).

The product target remains Windows, macOS and Linux. The v193 native macOS
colleague packages now have verified builds and independent downloaded-DMG
installation/computation checks on macOS15/26 for Intel and Apple Silicon.
Their application sources match the v193 baseline. The bundled reference
runtime is CPU-only, using Rosetta on Apple Silicon; signatures are ad-hoc,
without Apple notarization. See [exact scope and evidence](MACOS_V193_PACKAGING.md).
Independent colleague first use, full scientific workflow acceptance and native
Linux packaging remain separate open gates. Windows remains installed at dev192;
the staged v193 Windows installer has not been executed.

## Source follow-up — initializer comparison evidence

The read-only [initializer equality gate](INITIALIZATION_PERFORMANCE.md) compares
ordered inputs, the fixed basis, effective contracts, every momentum bit and
complete native stop/iteration receipts. It preserves capped status and rejects
incomplete coverage or changed retained fields. A CPU scheduling screen is
separate from full-resolution GPU qualification. Production initialization,
the installed dev192 application and existing scientific work remain unchanged.

## dev192 local delivery

The Windows runtime was built from commit
`7f2f84a8d4ac11ad72d9e1d36a4b7ff0bee518ad`. The normal local worker completed
two isolated accepted-field common checks and one data-triggered attachment
contrast. The exact frozen runtime reopened both review paths with the original
individual decisions intact. The tests showed a useful warm start and a case
where one important area still needs review. Joint and anatomical approval
remain separate.

The local installer and all installed bundle bytes were verified. The verified
backup preserves the previous runtime, project files and desktop settings.

## dev192 source — compare from the accepted individual field

An explicitly suitable, numerically qualified regional fit can seed a bounded
common check when it is one complete direct field on the same original template,
control basis, precision, integration grid and movement scale. The common test
uses the shared surface objective and ordinary optimizer settings. It copies the
individual field as initialization and requires a separate suitability review.
A reviewed warm result that loses detail can offer one finer attachment test
from the same approved field. The previous individual and common decisions
remain separate, including when the contrast requires a common-model revision.

## dev191 source — retain individual pilot approvals

The transition to individual form review restores missing approvals from the
verified history of the same pilot. It fills gaps in older forms ledgers and
keeps their existing entries. The next individual check skips covered forms.
Common-model coverage still requires a fit on the matching protocol. Existing
prepared contracts and adopted common families retain their recorded bindings.

## dev190 source — regional continuation allowance

The same-objective regional successor receives an additional block equal to
its predecessor's native allowance. Its cumulative branch count is recorded
separately. The guided study validator now checks the additional allowance for
this versioned contract. Previously it applied the older doubled-budget rule
and rejected valid prepared successors when reopening them. Existing legacy
and common-model contracts keep their own allowance rules.

The regression covers a versioned successor with the correct extra block,
rejection of the doubled allowance for that contract, and legacy reopening.
The two saved pending continuations that exposed the issue now load read-only
with 600 earlier iterations and 600 additional iterations. Their source fits,
reviews and prepared files were preserved. This delivery is a local package
for review while the owner tests the installed dev189.

## dev189 delivery closure

The local Windows app is dev189, built from runtime commit
`64a1199f8a0824e13449524dc21425697ba1f18c`. The frozen application
reproduced the data-derived counts for both test datasets and opened a saved
v1 two-stage contract with its original control basis. The package passed
startup, worker, and saved-result checks.

The installer completed successfully after verified backups and an idle check.
Post-install verification matched every packaged file, the version registry,
desktop settings and both protected pilot projects. The v188 runtime is
preserved in the local backup. The installer remains local.

## Source follow-up — adaptive common control selection

New broad/detail preparations derive their control count from the original
common basis, all retained approved fields, and measured source coverage.
Deterministic farthest-point additions stop when the basis meets the largest
complete approved-field demand and covers the sampled source at the proposed
movement width. The preparation button and stage card show the selected count.
Saved v1 preparations and adopted families keep their declared controls.

The 49 focused software cases passed, including the complete review and
adoption journey. Actual prepared contracts rejected altered selection metadata,
and the saved v1 detail contract reopened with identical bindings. Separate
native two-stage tests on three forms from two datasets passed the source,
integration, native export, and geometry checks with the existing iteration
limits. The reduced basis showed a measurable detail tradeoff against the prior
dense comparison. This qualification covers the tested forms and software
workflow. Joint atlas and anatomical review remain separate decisions.
The source qualification preceded the dev189 package and installation above.

See [shared control selection](PILOT_COMMON_BROAD_DETAIL.md).

## dev188 delivery closure

The local Windows installation is now dev188, built from runtime source
`28192984868d6a49e204c4f4f28b627d33d3d0f8`. The tested installer completed
successfully after a complete verified backup and fresh idle checks. Every
installed bundle byte, all six build companions, version/installation registry,
project files and desktop/Qt settings were verified. Existing fits and reviews
were unchanged across installation; no owner computation was interrupted.

Qualification covers 60 distinct cases across the completed scoped and followup
suites, with affected cases rerun after their fixes, plus the earlier compatibility
checks. The exact product archive passes the completed two-stage review/reopen,
retained-reference, checked-endpoint and fixed-action tests. Its real 3-D viewer
loads the actual checked result and enables Better/Same/Worse and suitability
controls after settled geometry; the test closes without saving a decision.
Light/dark views, worker startup/cancellation and process-lifetime checks pass.
Runtime dependency versions remain unchanged. The source and native dataset
qualification are described below; caps do not become convergence or approval.

The installer remains local because no Drive upload was requested. GitHub and
the existing Project log are updated separately. No release/tag/merge, new
scientific approval or full-cohort/PCA claim is implied. Paused side agents and
the held NAS archive batch remain paused.

## dev188 source — bounded shared-model capture/detail

A measured shared-fit plateau can now offer one separate, explicit two-stage
common hypothesis. It retains all accepted individual reviews and the unchanged
original source. A deterministic shared 2,000-site basis combines compatible
retained locations with source-surface coverage; old momenta are not spliced.
Each form starts from zero, captures overall shape, then transfers its complete
same-basis field into the declared detail objective. Existing native L-BFGS,
120 iterations per stage, 37 RK2 points and finite accepted-state checks apply.
There is no third stage, unchanged-iteration loop or automatic recovery.
Explicit About the same/Worse feedback on an unsuccessful parameter contrast
can enter this qualified route directly, without first exhausting another old
detail/weight contrast. Useful improvement and numerical-warning gates remain.

The normal worker executes the two stages and preserves a cancelled checked
capture for explicit detail preparation. Reviews compare the final detail with
the accepted individual fit. Adoption is explicit; subsequent forms retain that
exact shared model. Original joint optimizer/template/control choices are
preserved. New-profile joint results get independent source/time/native-export
qualification and one hash-bound endpoint per form. Failed checks stay visible;
caps, numerical checks and anatomical approval remain separate.

Separate local qualification completed the same declared protocol on six forms
and one joint confirmation, with unchanged strict temporal, optimizer-grid,
native-export and conforming-source geometry gates. A too-coarse temporal failure
remains preserved alongside its explicitly declared finer same-field check.
All six comparison figures were inspected; owner review of a new joint model is
still required. The real normal-worker two-stage lifecycle also passed, with
every accepted parameter state identical to its separately qualified counterpart.
A dedicated cancellation after an accepted native step returned a verified
stopped state in 17.03 seconds and started no detail stage. A public native
two-form run separately passed the production joint checker. Software journeys
cover retained reviews, finite dispatch, cancellation, reopening, comparison,
adoption, next-form progression and final joint-stage retention. These checks
do not establish suitability for every dataset or a full-cohort/PCA approval.

Source version is dev188; installed dev187 remains unchanged until exact-package
qualification, backup, idle checks and installation are verified. GitHub, Project
log and final installation receipts must be checked separately.

See [bounded common capture/detail](PILOT_COMMON_BROAD_DETAIL.md).

## Source follow-up — qualified ordinary fixed-field endpoints

New guarded ordinary singleton results now have a separate source/time quality
record. It uses the unchanged saved field, conforming original-source sampling,
bounded nested RK2 grids and the existing temporal, native-export and actual-grid
accuracy criteria. Whole-surface sampling is explicit; old regional behavior stays
unchanged. Measurements and previews use the qualified hash-bound endpoint.
Failed checks stay visible and veto replacement of a retained starting fit;
cancellation reaches native evaluation and geometry workers without refitting.

Two reproduced identity counterexamples now fail closed: altered native bytes
before verification and an original target changed during it. All 85 distinct
focused validation, presentation, refinement, regional/material and feedback checks
pass. A completed public product run passes the real unchanged-field pipeline,
including source refinement, actual-grid accuracy and native export reproduction.
Ruff and whitespace checks pass. Native exports, old fields and approvals remain
unchanged. The finite coarse/detail common workflow and cohort qualification are
still separate ongoing work; installed dev187 is unchanged.

See [ordinary fixed-field quality](ORDINARY_FIELD_QUALITY.md).

## Source follow-up — explicit full-target singleton native guard

New explicitly marked ordinary varifold singleton probes can use existing native
L-BFGS with the unchanged C5 finite accepted-state observer. The generated scope,
policy and runtime assets are protected by preparation/run manifests. Host/native
checks exclude regional terms, timed review, unsupported precision, unfrozen or
multi-target scope and automatic restoration. The completed-field reader binds
the original protected control bits and finite accepted momentum export. Existing
unmarked and regional contracts retain their earlier rendering and behavior.

All 86 focused backend/configuration, preparation, scope, original-basis and
guided-initialization checks pass, including historical regional regressions.
Command-only launcher requests retain compatibility when optimization settings
are absent; a complete explicit L-BFGS configuration still selects its adapter.
Public native cold/warm pairs are exactly equal
on CPU and CUDA for objective/gradient traces, callbacks and exported momenta;
changed input is rejected before evaluation. The real product worker completes
and verifies a public fit. A separate real native cancellation test returns a
verified stopped state after 2.17 seconds. Fit-quality, surface/time qualification,
finite pilot orchestration and cohort review are separate; no new pilot suggestion,
profile or installer is delivered by this infrastructure change. Dev187 remains
installed while local qualification continues.

See [full-target singleton guard](ORDINARY_SINGLETON_GUARD.md).

## Source follow-up — working annotations on reopened common fields

An older saved common field could hide annotations added later in the working
history. New advice validates the descendant manifest/cohort chain and selects
the latest explicit same-original edit timestamp across that context and the
saved field. Explicit Clear, a newer edit on an older field, another attachment
identifier, unrelated forms and changed history are covered. The same effective
patches apply to all compared geometries. No fit, review, allowance, native
equation or existing prepared contract is rewritten.

Five reproduced diagnosis failures precede the fix. All 46 focused checks pass,
including ten new lineage/timestamp regressions; the additional 15 feedback and
working-fit checks also pass. Ruff and whitespace checks pass. A read-only actual
saved-state check confirms the new annotation selection with the original review
bindings and ledger preserved. Native solver/model qualification remains separate;
installed dev187 is unchanged.

## Source follow-up — retain explicitly reviewed problem goals

A common field could be closer to an accepted individual that still missed the
currently marked feature. New advice retains those explicitly rejected problem
patches as goals and requires measured local progress before unchanged iteration
rounds. Stable fixed/preserve marks are not forced to improve. First comparisons,
unreviewed states and old reviews do not invent local progress or rejection.
The new diagnosis cache version changes advice only; earlier fields, approvals,
contracts, native objective, accuracy and allowances stay unchanged.

Three public controller-level regressions precede the fix. The 27 focused
common/current-mark/diagnosis/candidate checks include six new cases and pass, alongside Ruff and
whitespace checks. Private fit qualification remains separate; dev187 is unchanged.

## Source follow-up — measure marked reverse projections directly

Filtering whole-shape samples could miss a small marked extra projection. Regional
measurements now sample both selected surface patches directly with two bounded
2,048-point repeats, retain unknown empty reverse patches and report reverse P99.
Common advice checks both directional tails, and regional response recognizes
removing an extra projection while retaining mixed-regression and global vetoes.
New measurement/cache versions re-evaluate older metrics in memory without
rewriting saved fields, reviews or prepared contracts. No native objective,
iteration allowance, numerical accuracy rule or automatic approval changes.

The 67 distinct actual-source regional, response, common-diagnosis, candidate and
protected-capture checks include eight new counterexample regressions and pass, including
real point-to-triangle measurements and a small projection missed by local P95.
An older synthetic empty-history fixture now also supplies an empty working-edit
journal; production ledger readers stay strict. Ruff and whitespace checks pass.
Private native model qualification remains separate; installed dev187 stays unchanged.

## Source follow-up — batch independent distance repeats

Surface comparisons retain both independent equal-area sample repeats, both
directions, regional tails, warning flags and original geometry. The existing
isolated grouped-query helper now shares one worker per reference surface across
the repeats, reducing four worker launches to two without changing query order.
No worker protocol, cancellation/timeout rule, fit allowance or approval changes.

Two reproduced dispatch regressions precede the change. Thirty-eight focused
native-distance, process-lifetime, attachment comparison and annotation/cache
checks pass on the actual implementation. Independent versus grouped native
scores are exactly equal for protrusion and shrinkage fixtures; read-only parity
also holds for all six saved-field diagnosis rows. A local profiled pass uses
24 rather than 38 workers. This improves diagnosis preparation; it is not a claim
of faster scientific optimization or anatomical success. Installed dev187 stays
unchanged while model qualification continues separately.

## Qualification follow-up — complete pilot journeys

The 2026-11-03 current-head regression pack passes all 68 checks across retained
individual/common reviews, repeated reopen/dispatch, finite candidate families,
explicit model adoption, direct-field initialization, cumulative checkpoint
budgets, cohort handoff and final qualification/completion. The synthetic
controllers never start a native optimizer or alter private owner studies.

A separate six-form native engineering comparison passes independent export
reproduction and shared-source spatial/temporal checks. Visible feature
differences remain, so this is not anatomical acceptance or a qualified shared
model profile. No profile, installer or accuracy relaxation is promoted; the
next existing-native preconditioning contrast remains isolated in private tests.

## Source follow-up — compare the current common-fit annotations

Common diagnosis previously measured only the original accepted review's marked
areas, so a later missing projection or preservation mark could be absent from
its advice. New comparisons resolve the current effective annotation set and use
it consistently on the accepted, current and previous saved fields. Explicit
Clear remains empty; absent legacy annotations keep the accepted-review fallback.
Source validation and the geometry-cache identity now include the chosen marks.
This updates advice without changing saved reviews, fields, native allowances or
prepared/running contracts. Three reproduced failures precede the fix;23 distinct
focused checks cover current/cleared/absent marks, source validation, cache
invalidation, local trend vetoes, comparison feedback, bounded candidates and
review/adoption navigation. Read-only comparisons on six saved private fields
preserve the review ledger and launch no optimizer. Native model-quality
qualification remains separate; installed dev187 is unchanged.

## Source follow-up — retain thin features in desktop previews

Spatial vertex clustering could merge the nearby sides of a narrow protrusion
and underuse the display face allowance. The desktop reducer now uses
volume-preserving quadric edge collapse within the same 8,000-face bound.
It changes only immutable display arrays; scientific meshes, saved fields and
reviews stay unchanged. Settled previews remain sufficient for inspection,
and original detail stays optional. Native reduction observes cancellation
before a partial result can become a ready frame. The NumPy-only headless
fallback retains the earlier bounded clustering.

Seventeen focused checks cover a reproduced thin-protrusion loss, native reduction
cancellation, deterministic bounded output, source immutability, cache behavior,
surface picking, optional full-detail presentation, preview request ordering,
headless fallback and release of the native filter/input geometry.
An older optional-detail test fixture lacked original wire edges; the fixture
now supplies both nonempty layers and waits for an actually presented frame.
This does not change the approval policy. Private fit/model qualification and
installer delivery remain separate; installed dev187 is unchanged.

## Source follow-up — retain the project's joint update settings

Preparing a contrast from a frozen saved singleton previously copied its freeze
flags into the eventual joint confirmation settings. New preparations retain
the original source project's explicit template/control update choices before
loading the starting field. Singleton checks remain frozen, and existing studies,
fields and reviews are unchanged. Native fit qualification and delivery remain
separate from this configuration correction; installed dev187 is unchanged.
The regression was reproduced before the fix. Twelve focused checks pass,
including all four explicit freeze combinations, capacity adoption, a complete
retained-field-to-joint journey and field/model binding negatives. Ruff and
whitespace checks also pass. This does not establish private anatomical success.

## Source follow-up — initialize shared-basis checks from complete direct fields

Direct fields learned under a regional objective may seed a separate ordinary
common-basis test when the exact original controls form the adopted basis prefix.
Eligible original approved individual fields take priority over later unapproved
fields. New contracts allow an optimizer-method change as fresh initialization,
preserving numerical tolerance, deformation/integration/runtime and original
input bindings. Added momenta are zero; reviews and the old fields remain saved.
Residuals alone stay excluded, and legacy contracts retain their earlier checks.

Qualification: nine focused field-eligibility, control-tamper, preparation/adoption,
review-preservation and objective/accuracy-contrast checks pass, alongside Ruff and
whitespace checks. A separate prototype journey and independent native retained-
field checks precede this source change. This does not deliver a new shared model,
enable composed-field projection or prove all-form native fit quality. Installed
dev187 remains unchanged while local scientific qualification continues.

## Source follow-up — retain individual reviews across shared-model revisions

An approved last individual result is retained in the successor's review ledger
before a separate setting contrast. Explicit model adoption preserves the original
individual comparison references. A suitable common candidate exposes its
adoption action in the fixed footer; this expected next step is not rendered as
a failure to prepare the next form. Native fitting still requires Run.
The approved-candidate heading and instructions now agree with that next action,
instead of continuing to request improvement of the already approved fit.

Verification passes 33 distinct workflow, legacy-contract, comparison and actual
Qt navigation checks across the focused and regression runs, plus Ruff and
whitespace checks. The explicit revision journey reaches joint review and final
completion while keeping the original individual references. Independent native
fit-quality qualification remains ongoing; these software checks do not establish
that one common model fits a private cohort. No new installer or model profile is
delivered by this source follow-up. Installed dev187 remains current.

An additional exhausted-family journey verifies the honest stopping path after
unsuccessful surface contrasts: duplicate continuation is rejected, original
approvals remain saved, and result review plus earlier-fit inspection remain
available without starting another optimizer or resetting the bounded family.

dev187 runtime `e34056e2a765ec7fb62bd32112c08736b0a24b52` is installed after complete backup,
exact Windows-product checks and fresh idle guards. Every installed byte and
companion verifies; good fits/reviews, project and desktop/Qt state are unchanged.
The prior runtime remains recoverable. Rejected common-capacity candidates can
continue through bounded field-preserving experiments without false approval.
The independent public journey reaches joint numerical qualification without
repeated-form loops. No new private native contrast or anatomical success is
claimed. See [delivery and limits](V187_DELIVERY.md).

The earlier active sections below are historical. Their old build/test actions
are complete and must not be restarted.

# Earlier source follow-up — rejected common-capacity candidate recovery

Source adds a bounded pre-adoption route for a better but still unsuitable
capacity candidate. The same grid and saved momenta seed separate measured
iteration or attachment contrasts; good individual fits, earlier common approvals
and the active protocol remain saved. Review/reopen destinations are explicit,
and protocol adoption still requires the owner's suitability decision.
Other forms can retain their own eligible fields after this explicit adoption.
Native accuracy/caps and prepared/running contracts remain unchanged.
See [policy and qualification](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md).

dev187 source qualification passes 42 unique policy, geometry and workflow
checks across the focused and regression runs, including the fresh unreviewed
candidate path, rejected-result reopening, finite contrasts and explicit
adoption/other-form transfer. Ruff and whitespace checks pass. Actual saved-state
read-only preview checks preserve all owner project files and start no optimizer.
Exact frozen-program qualification and installation remain separate gates.

Installed dev186 remains current until a separately verified delivery receipt
records a tested replacement. No owner fit is recomputed or approved by this fix.

# Previous delivery — dev186 installed and verified

dev186 is installed from runtime commit `e9560e1cef4ec93af017be37a205371ef4a6ecf8` after complete backup, exact frozen-program qualification and fresh Windows/backend idle guards.
All installed files and evidence companions verify. Saved good fits, individual/common reviews, the current project and desktop/Qt settings match the backup.
The prior runtime is recoverable; no owner computation was interrupted, private fit started or diagnostic candidate auto-adopted.
Complete accepted-field CP demand now informs the shared candidate, including local additions; the existing step allowance and numerical settings remain fixed.
Shared atlas/PCA and anatomical decisions remain separate. No installer upload was requested.
See [delivery evidence and limits](V186_DELIVERY.md).

# Earlier implementation stage — dev186 complete accepted-field common capacity

Accepted complete-field control demand now sets a floor for a separate shared
capacity candidate, including preserved prefixes and local additions. The
highest-demand form is tested first. A saved common field is exactly embedded
with zero new momenta; a missing one starts on the enlarged basis. Other forms
use the same explicitly adopted grid while retaining their own eligible fields.
The 120-step allowance, 2,000-control guard, physics and accuracy stay fixed.
Good individual fits and earlier common approvals keep their bound provenance.
See [comparison and capacity policy](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md).

The earlier dev185 build was superseded before installer execution after owner
clarification that local additions must count toward shared capacity. Installed
dev184 remains current until exact dev186 delivery and installation are verified.
No owner computation or saved result was interrupted or changed.

# Earlier source — dev185 accepted-reference common diagnosis

The common path now compares bound accepted individual geometry, original
surfaces, both distance directions, local tails and accepted marks. Previous
matching common fields provide the trend for bounded 120-step continuation or a
separate nested control-capacity contrast. Original shape references and common
approvals remain saved. Candidate adoption is explicit; another form can retain
its own field on the adopted nested basis without transferring approval.
The first common phase prefers a larger eligible accepted basis and prioritizes
recorded demand. An active protocol is not reselected. See
[comparison policy and qualification](PILOT_ACCEPTED_COMMON_DIAGNOSIS.md).

Installed dev184 remains current until a separately qualified dev185 delivery
receipt verifies installation. No running owner test is interrupted, old private
experiment restarted, accuracy relaxed or diagnostic result auto-adopted.

# Earlier delivery — dev184 delivered and verified

dev184 is installed from runtime commit
`03c2da478b8e6c314a9787da2dfa0a30e5f2befd` after exact frozen-program checks,
complete backup and fresh idle guards. Both qualified local material/assessment
fixes are included. Every installed bundle file and companion verifies; current
project files, good fits/reviews and desktop/Qt state are unchanged. Prior dev183
is recoverable. No private fit was started for installation or adopted from the
separate diagnostics. New protected-correction preparation uses the fix while
historical plans retain their contracts. Shared-model/PCA and anatomical approval
remain separate. No installer upload was requested. See
[delivery evidence and limits](V184_DELIVERY.md).

# Earlier packaging stage — completed by the verified delivery above

dev184 packages the qualified partial-material and two-direction assessment
fixes below. Existing fitted fields, approvals and prepared contracts stay
unchanged. Native correction evidence is already complete; application freezing,
exact-package qualification, verified backup and idle installation are separate
delivery gates. Installed dev183 remains current until the dev184 installation
receipt verifies the replacement. No installer upload is requested.

# Development continuity — partial material and two-direction local assessment

New protected-capture preparation expands an insufficient nonempty source brush
through connected free material, retaining default/guide behavior and excluding
Retain-incident faces. Legacy plans and reviews are not rewritten. The source
selection exactly replays the separately qualified native contrast. Local
improvement now uses the worse surface-distance direction across deterministic
repeats; retracting an unsupported projection can improve that measure while
leaving a small forward-distance trade-off visible. All preservation, accuracy
and approval gates remain independent.

Focused material/preparation and direction/resolution/guard suites pass. Two
isolated bounded native correction tests complete at their recorded cap and pass
complete-field temporal/spatial and preservation checks; detailed private results
and limitations remain in the project-local delivery. They do not approve a
common model or PCA. The storage gate was resolved through owner-authorized,
fully verified selected inactive-build archiving, without resuming the paused
dataset batch. Installed dev183 remains unchanged; these fixes are source-only
pending a separately qualified application build. No solver, iteration-cap or
accuracy relaxation, old fit mutation or new scientific approval is involved.
See [material qualification](PILOT_LOCAL_MATERIAL_QUALIFICATION.md).

# Earlier preparation stage — local material qualification pending

New isolated feature-correction preparation checks expose the partial-brush
material boundary: a nonempty source sliver suppresses the existing missing-source
fallback. A separate deterministic connected-material contrast excludes all
Retain-incident triangles and leaves the existing sufficient-source case intact.
It has not changed installed policy or established a successful native fit.
The first native dispatch was blocked before optimizer launch by the existing
disk-reserve gate; storage, native fitting and anatomical qualification remain
pending. See [material qualification](PILOT_LOCAL_MATERIAL_QUALIFICATION.md).
Owner fits, approvals, old prepared contracts, installed dev183 and paused side
work remain preserved. No iteration/accuracy guard is relaxed.

# Development continuity — dev183 delivered and verified

dev183 is installed and exactly verified after complete backup and fresh idle
guards. The current project, desktop/Qt state and prior dev182 remain preserved.
Runtime source is `1005ebd4f495ac302144128ab8dcf66ba42a9098`; the later delivery
documentation commit does not require rebuilding identical runtime code.

The exact Windows program passes current saved-state review dispatch, readable
light/dark headings, kernel-matched capacity and separate pending-review fixture
checks. All program files, six companions, license and registration verify.
Higher capacity improves isolated native surface measurements, but difficult
features, independent anatomical review and final joint qualification remain open.
No owner fit/PCA was replaced, and no installer was uploaded to Drive. See
[delivery and limits](V183_DELIVERY.md).

# Development continuity — dev183 capacity and exact review target

New high/extreme adaptive comparisons use a template-bound grid matched to the
declared movement kernel. Fresh movement hypotheses test matching control
spacing and stronger contrasts, within the existing 2,000-point resource guard.
Retained fields, coverage and joint preparation keep their chosen basis. This
does not increase iteration caps, change accuracy or approve anatomy. See
[capacity and effort](PILOT_CONTROL_CAPACITY.md).

The fixed review action explicitly identifies its specimen, test and scope;
pending common-model evidence takes priority over earlier-fit editing. Other
method inspection captures its own saved reference. Optional optimization cannot
bypass a newer unchanged/worse common result through an older starting point.
Prospective successors count verified saved-field ancestry separately from the
restarted native counter, preserving historical records and prepared offsets.

Focused capacity/resource, legacy effort, common progress and Qt dispatch checks
pass. Isolated native comparisons on original surfaces show that increased
capacity can improve shape while narrow critical features can remain wrong;
whole-surface distance alone does not qualify a common atlas. Private native
results, exact Windows-package checks, installation and anatomical review are
tracked separately. Installed dev182 remains the last verified runtime until
the dev183 delivery receipt confirms otherwise. No installer upload is requested.

# Development continuity — dev182 delivered and verified

Engineering dev182 is installed and fully verified. It keeps the shared protocol
and prior shape decisions stable, reuses existing matching results for review,
and continues matching capped ordinary fields with the unchanged 120-step
allowance. New optimizer history and cumulative effort are explicit. An eligible
complete local field still has its separate ordinary-objective check; composed
residuals remain ineligible. Model revision requires an explicit choice.

All 47 focused workflow, evidence, effort, joint and Qt cases pass. The exact
Windows program also passes the write-denying saved-state preparation and
light/dark production-control checks. The prepared warm successor retains the
entire shared protocol and review ledger, matching physics and same-form field;
preparation launches no optimizer. Existing unreviewed common evidence is reused.
Two isolated bounded native successors improve surface measurements, but neither
those measurements nor this workflow repair establishes anatomical or joint-model
suitability. The difficult common fit still needs anatomical improvement.

A fresh complete SHA-verified project/runtime/settings backup and idle checks
precede installation. All 3,473 program files, six companions, license and
uninstall registry verify. The complete project and desktop/Qt state remain
unchanged, and prior dev181 is recoverable. Runtime source is
`be025c9cab8ba7b2359d1ab45e1169b13ebf1f63`; this delivery-only note is a later
commit and does not require rebuilding identical runtime code. No owner fit was
rerun or approved, no PCA was changed, and no installer was uploaded to Drive.

# Development continuity — dev182 retained common-model progress

The pilot now reuses verified matching ordinary fields instead of returning to
cold common checks after individual repair. Existing unreviewed common results
open for review; capped inspected fields can take another unchanged 120-step
allowance with honest cumulative effort and fresh optimizer history. Further
continuation requires feedback; non-improvement blocks unchanged repetition.
The common protocol and its coverage count stay stable until explicit revision.
Earlier suitable individual fields and approvals remain saved. The existing
ordinary-objective test from an eligible complete local field stays visible even
when next-form progress is present. Composed residuals remain ineligible. See
[common-model recovery](PILOT_COMMON_MODEL_RECOVERY.md).

Forty-seven focused workflow, evidence, iteration, joint and Qt cases pass, including
complete joint-review navigation. A write-denying replay of the actual saved
pilot preserves all shape decisions and shared approvals while preparing a
same-form warm successor; existing unreviewed shared evidence is reused. Two
isolated real native successors retain all settings and finish their bounded
allowance, with measured surface-distance improvements. These measurements do
not approve anatomy or prove a shared joint model. Owner studies remain unchanged.

Source implementation is ready for exact Windows-package qualification and idle,
backed-up installation. Those delivery states must be verified separately. No
native accuracy, cap, equations, old contract, PCA or paused side work is changed.
No installer upload to Drive is requested.

# Development continuity — dev181 progress from an earlier suitable local fit

The earlier-fit continuation button now uses the individual/common progress
route when a saved regional fit or existing review ledger requires it. It keeps
the latest ledger and shared protocol, verifies the selected source's approval
and same-form binding, and names the next target. A rejected latest attempt stays
rejected; local approval never supplies common-model coverage or momenta for a
different form. Rejected-joint and evidence guards remain active. See
[next-form behavior](PILOT_NEXT_FORM.md).

dev181 is installed and verified. All 24 focused controller, evidence and Qt
cases pass. The exact frozen program reproduces the old route failure and
prepares the correct next form through the repaired route without optimizer
execution or owner history writes. The complete existing review ledger and
common protocol remain identical. Light/dark controls and dispatch verify with
the production appearance controller.

Installation followed fresh idle checks and a complete SHA-verified backup of
the current project, runtime and settings. All 3,473 bundle files, six companions,
license and registry verify; the current project and desktop/Qt state remain
unchanged. Prior dev180 is recoverable. Runtime source is
`b4c350be179decbdc9f68e50f3e60ca66ddb3b11`; this delivery-only note is a later
commit and needs no identical rebuild. Preparing/running and reviewing the next
common-model trial remains the user's action. No new fit or anatomical approval
was created, and no installer was uploaded to Drive.

# Development continuity — dev180 shared material for the next local correction

Installed dev180 fixes preparation after a saved fit's spatial qualification
refined its material grid. The complete learned field becomes a fixed prefix for
the existing explicit zero-residual contract when its old incoming mesh cannot
share the qualified comparison grid. Existing residual comparisons are evaluated
on that same bound original material. The connectivity guard remains strict;
there is no interpolation, truncation, coefficient replacement or optimizer restore.
Matching warm frames keep their existing behavior. See
[shared material preparation](PILOT_SHARED_MATERIAL_FRAME.md).

42 focused frame/warm/refinement cases pass. An isolated replay reproduces the
old failure and prepares the correction with matching material after the fix,
without owner journal writes or optimizer execution. A real fixed-zero-field check
preserves all starting coordinates and connectivity exactly. Existing fields,
accuracy, caps, paused work and the removed automatic timed-review policy remain
unchanged.

The exact frozen program also passes the isolated production preparation and
native zero-field preservation checks. All 3,473 bundle files, six companions,
license and registry verify after installation. A fresh complete backup and idle
checks precede installation; the current project, desktop/Qt settings and all
protected original receipts remain unchanged. Prior dev179 is recoverable.
Runtime source is `89079630bab0eddd2aeb9db994fb551e0a87f69a`; this delivery-only
note is a later commit and needs no identical rebuild. No optimizer was launched
for this fix, and a future correction still needs its normal checks and visual
review. No installer was uploaded to Drive.

# Development continuity — dev179 saved-fit checking and clear trial scope

Engineering dev179 is installed and verified. It adds cancellable isolated surface checks,
guarded reuse of
a normally completed native fit after its checks were explicitly cancelled, and
clear A/B/C trial-scope labels. Reuse never constructs an optimizer controller;
changed or failed evidence is rejected. The elapsed checking clock spans internal
batches, resumed checking time is separate, and failed gates stay explicit.
See [saved-fit check recovery](PILOT_CHECK_RECOVERY.md) for the binding and limits.
An isolated longer field-chain check also exposed the Windows CreateProcess cwd
limit. The WSL host now uses a short existing drive root after verifying the exact
unchanged numerical `--cd` directory; native launchers retain their cwd behavior.

Vectorized conforming subdivision preserves the historical connectivity/point
order exactly. Independent replay and complete fixed-field qualification agree
with retained reference measurements and endpoint hashes. This reduces bookkeeping
without changing scientific equations, controls, precision, caps, accuracy or
acceptance gates. New automatic ten-minute review pauses remain removed; old
contracts remain intact. Original scientific work and approvals remain preserved.
57 focused workflow/qualification tests pass, alongside five Windows host-directory
cases and the final Qt presentation cases. The exact frozen program passes the
historical and new policy views, mixed-mark scope, cancelled-check recovery view,
large-font/light/dark layouts and deep-path contract. Its isolated surface worker
cancels promptly; a new owned native run stops in under two seconds with all
accepted checkpoint artifacts independently bound and no false numerical violation.
The separate deliberately resistant process test also passes without affecting an
outside process. These observed engineering timings are not universal latency or
fit-quality guarantees.

Installation followed a fresh idle check and a verified recoverable runtime/settings
backup. All 3,473 bundle files, six companions, license, registry, desktop/Qt settings
and preserved project inventories verify. Prior dev178 remains recoverable.
Runtime source is `e15641722e15a24a79e34c4888eba7cfed92eebd`; this delivery-only
note is a later commit and needs no identical rebuild. No installer was uploaded
to Drive. Owner-paused agents, archive work and the closed solver experiment remain
paused/closed. Numerical qualification still does not approve anatomy or a common
cohort protocol.

# Development continuity — dev178 verified delivery and qualification limits

Engineering dev178 is installed and verified. It corrects expected cancellation
reporting and stale guidance; it does not establish general anatomical fit
readiness or change the fitting equations.

A real owned native cancellation exposed an observer defect: C5 correctly
retained its accepted finite state, but classified an expected KeyboardInterrupt
as a numerical evaluation failure. A separate observer now recognizes only a
run-bound cancellation command with matching nonce digest, boot and complete
live process identity and reverified input content. It durably records a terminal
owner interruption and rethrows; no new evaluation, export, restore or convergence
claim follows. Unmatched interruptions, genuine errors and existing violations
retain their failure behavior. The supervisor retains identity evidence while
cancelling, including the signal/publication race.

45 focused guard/process tests pass (two Linux-only process probes are skipped
on Windows). A new real native source-worker test confirms complete session exit
in 2.5 seconds, a separately hash-verified finite accepted checkpoint and no false
numerical violation. C5 core bytes, native equations and numerical profile remain
unchanged. The real frozen execution-worker test also passes: complete session
exit in 1.8 seconds, all accepted checkpoint files bound to their sealed receipt,
and no false numerical violation. The separate harmless escalation test passes
in 17.7 seconds, preserving an outside process and checkpoint. The exact product
also passes the historical/new policy views and read-only checkpoint checks.

Private prospective surface tests distinguish fast first-screen completion from
projection adequacy. A targeted retained-field correction passes the existing
full-field spatial, temporal, transition and preservation checks. Anatomy and
common-cohort suitability remain separate owner decisions; this is not a claim
that every input or a full fit can be solved in the same elapsed time.
An independent longer control reached native tolerance but failed spatial and
intersection gates. It remains unqualified. More iterations and numerical
convergence alone do not establish acceptable projection geometry.

The completed isolated prospective tests used the actual dev177 worker on
complex surface inputs. Qualification, anatomy, first-screen adequacy and common
atlas suitability remain distinct; private data and specimen results stay out of
this repository. No owner optimizer was restarted or original fit rewritten.

The protected-area suggestion still mentioned a ten-minute review after the
observer had been removed. The suggestion and current-policy method notes now
describe checking the saved result without a timed pause. This is a wording-only
runtime change; model/objective, native optimizer, limits and accuracy are
unchanged. Engineering dev178 is installed after fresh idle checks and a verified
recoverable runtime/settings backup. All 3,473 bundle files, six evidence
companions, license, uninstall registry, desktop/Qt settings and preserved owner
project inventories verify. Prior dev177 remains recoverable; original scientific
work and approvals remain unchanged. Historical explicit review contracts remain
supported. Runtime source is `f5fe23abab8066506f1d77595dec62e47ae8f1aa`;
this delivery-only note is a later commit and does not require another build.
No installer upload, release, tag, merge or scientific approval was performed.

# Development continuity — remove automatic timed pilot pauses (dev177)

At the owner's request, newly prepared guarded local trials no longer add the
ten-minute review observer, including when their seed carries that declaration.
They run to the existing native stop/cap. Finite accepted guards, deterministic
surface indexing, objective/gradient, iteration cap, tolerance, precision,
integration, cancellation, export and final review remain unchanged.

Historical explicitly declared review runs still render and validate their
original observer and generation-bound decisions. No prepared/running manifest
or saved result is rewritten; prepare a new local attempt to use the new policy.
33 focused preparation, historical-review/Qt and execution-worker tests pass;
lint passes. The actual frozen package passes four cold/warm/inherited-policy
render checks with unchanged native XML, six historical and six intermediate
Windows views, read-only historical evidence replay and a controlled harmless
WSL cancellation test (17.5 s, outside process/checkpoint preserved).

Engineering build dev177 is installed after fresh idle checks and a verified
runtime/settings backup. All 3,473 bundle files, six evidence companions,
license, uninstall registry, desktop/Qt settings and preserved owner project
inventories verify. Prior dev176 remains recoverable. Runtime source is
`40c10d8fb177ab10be8354e1bcb69b8ebaf7b958`; this final delivery note is a later
documentation-only commit. No private fit was recomputed, scientific result
approved or installer uploaded. No new anatomical result or speed claim.

# Development continuity — dev176 verified delivery (31 October 2026)

Engineering build `0.0.0.dev176` is installed after a fresh idle check and verified
runtime/settings backup. All 3,473 bundle files match the frozen inventory;
installer exit, six evidence companions, license, uninstall version and location,
owner project inventories, desktop state and Qt settings are verified. The prior
dev175 runtime remains recoverable. Runtime source is
`fd8ca09a9db1a2d95d5793c51511d713c757eb64`; this delivery note is a later
documentation-only commit and does not require another binary build. No installer
upload, release, tag or merge was performed; Drive distribution remains separate.

The fresh normal 64-case pilot regression sweep passes, covering next-form,
individual/joint/finish paths, retained results, intermediate review, withdrawals,
assets and numerical checks. Exact packaged Windows views, a read-only historical
checkpoint replay and an owned harmless WSL cancellation test also pass. The
controlled cancellation took 17.7 seconds, left an outside process running and
preserved its test checkpoint; this is not a scientific-fit cancellation claim.

New isolated complex-shape capture/detail stages and a subsequent deliberately
selected local residual correction pass full composed-field preservation,
intersection, spatial and temporal checks without changing owner fits, native
accuracy bounds or iteration caps. Numerical qualification does not establish
anatomical acceptance: a narrow projection still needs owner review. Local fit
time, complete worker time and additional qualification time are recorded
separately in the private project-local report. There is no demonstrated overall
speedup against an earlier long fit, raw-data ten-minute fit, universal dataset
success or full-cohort/atlas qualification claim.

For a new local attempt, explicitly choose the good saved working fit and prepare
a new test. Existing prepared configurations and saved results are not rewritten.
The closed experimental solver study, paused side work and existing accepted
atlas/PCA remain unchanged.

# Development continuity — dev176 implementation history

The complete pilot-state read and retained-run/reference walks now share scoped
ancestor verification. Operation-local retained caching watches journals,
optional review creation, configs and output receipts; later actions start fresh.
Protected capture also uses the existing bounded distinct-contrast guard rather
than repeating an identical discarded trial.17 focused cases plus a retained-cycle
case pass, including eight added scope/tamper/retry cases; lint passes. The broader
completion/retention sweep and frozen delivery checks subsequently passed as
recorded above. See [history checks](PILOT_HISTORY_READS.md).

Version176 collects the tested Retain-source/progress preservation, free material
selection/control coverage, fixed optimizer coordinates, full instruction scope,
finer unchanged-field checks and independent protected capture. The scientific
method remains native Deformetrica; existing fields are preserved. Source version
is separate from installed and distributed state. Packaging, exact frozen
UI/cancellation and backup/idle installation verification are now complete for
dev176; the separately distributed binary remains unchanged.

# Development continuity — protected missing-feature capture

New explicit missing/detail requests with Retain and a far per-brush miss use
measured free-patch capture independently of local movement width. Work the
largest remaining brush first, retain every instruction, preserve useful current
fields and independently protect the inspected Retain source. New profile
preparation uses145RK2; stronger native fixed-area weighting leaves the unchanged
post-fit bound intact. Six new cases and40 overlapping targeted cases pass;
120 other cases passed in the preceding sweep. A new isolated native product
trial is in progress, without owner journal writes or anatomical approval.
See [behavior and limits](PILOT_PROTECTED_CAPTURE.md). Installed dev175 unchanged.

# Development continuity — warm material support and full instruction scope

New preparation detects when a declared local warm basis misses newly selected
material and preserves that complete field through the supported zero-residual
route. Incoming coordinates/controls stay aligned; legacy and same-objective
contracts keep their old path. Quality records retain all instructions, including
Retain, independently of measured surface scope, enabling valid next-stage reuse.
88 support/preparation cases and 69 overlapping scope/recovery cases pass (eight
new overall), lint passes. A new private residual trial passes full numerical
qualification; anatomy remains pending. See [behavior and limits](PILOT_WARM_MATERIAL_SUPPORT.md).
Installed runtime remains dev175 pending verified delivery.

# Development continuity — protected regional optimizer coordinates

New frozen regional plans with explicit fixed patches prepare a hash-bound
positive coordinate map. Native physical f/g, accepted states, callbacks and
mathematical guard sources are retained; physical gradient stopping is
conservatively scaled and ftol/budgets/bounds stay unchanged. Ordinary cohort
staging clears the marker; historical plans and numerical extensions preserve
their existing contract. 55 source cases pass (seven new), lint and two new
exact-source public native cold/warm trials pass. Anatomy and prospective speed
remain separate. See [behavior and limits](PILOT_REGIONAL_COORDINATES.md).
Installed runtime remains dev175 pending verified delivery.

# Development continuity — bounded finer field qualification

Field-only RK2 evaluation can now reach 1153 time points at the unchanged 1e-4
normalized temporal bound. A time correction rechecks spatial resolution and
compares both endpoints on the final common material grid. Unresolved fields
still fail; optimizer coefficients/budgets and historical receipts are unchanged.
34 targeted cases pass (four new), lint and an independent fixed-field private
qualification pass. Anatomy remains pending. See [behavior and limits](PILOT_FINE_FIELD_CHECKS.md).
Installed runtime remains dev175 pending verified delivery.

# Development continuity — preserve new numerical progress

Automatic outside anchors now use the numerical seed independently of explicit
Retain, which keeps its inspected saved source. New stages cannot pull a newly
improved part back toward an older whole-field comparison through that automatic
term. Both references are staged/verified separately; full QC evaluates matching
material frames. 85 targeted cases pass (two new), lint passes. Existing fields
and plans stay unchanged. See [behavior and limits](PILOT_PROGRESS_PRESERVATION.md).
Installed runtime remains dev175 pending verified delivery.

# Development continuity — movable material and actual-source support

New regional focus surfaces exclude fixed-incident triangles. Missing features
receive a connected free-material proposal rather than borrowing a retained
neighbour. New residual controls cover that actual movable surface at the same
spacing and budget; warm bases remain unchanged. Public and private read-only
geometry checks pass (128 source cases, four new) without changing owner evidence.
This fixes conflicting
instructions, not final specimen qualification; isolated testing continues.
See [behavior and limits](PILOT_MATERIAL_SELECTION.md). Installed runtime remains
dev175 pending verified delivery.

# Development continuity — batched marked-area QC, source implementation

Independent query groups on the same full surface now share one isolated MeshLab
call. Sampling, seeds, direction/repeat metrics and accuracy bounds are unchanged;
empty reverse queries remain unknown. 29 targeted source/native-worker cases
(four new) and a private read-only old/new metric-identity check pass. This reduces
checking overhead, not optimization effort. See [behavior and verification](PILOT_QC_BATCHING.md).
Installed runtime remains dev175 pending the next tested delivery.

# Development continuity — Retain source binding, source implementation

Retain instructions now resolve to their inspected numerical source independently
of a whole-fit fallback. Explicit working-fit choices take precedence; mixed or
unconfirmed sources have an actionable working-fit route. Newer seeds and
same-objective continuation cannot substitute an objective protecting a different
saved field. Existing journals and approvals remain unchanged. 97 targeted source
cases pass (nine new reference/escape cases), lint and read-only real-history/UI
checks pass. Separate bounded development trials continue; they do not yet
qualify a new automatic fitting recipe. Installed runtime remains dev175 until a
subsequent verified delivery. See [Retain behavior and limits](PILOT_RETAIN_AREAS.md).

# Development continuity — dev175 explicit Retain-area repair

New fixed-position areas receive dense material-vertex constraints with a separate
native weight. Full-patch maximum displacement is checked after fitting and at
intermediate review, including compatible legacy previews. Existing prepared
trials/fits remain immutable. 109 source cases, public native CPU/GPU trials and
73-point fixed-field checks pass. Runtime `19caa2d` / dev175 is verified installed
after exact-package, backup/idle, installed-byte and owner-state verification.
See [behavior and limits](PILOT_RETAIN_AREAS.md) and [delivery](V175_DELIVERY.md).
No owner trial was started or altered. No Drive upload, side agents or NAS work.

# Development continuity — dev174 individual-fit next-form route

A suitable composed regional fit now has a next-animal preparation action and a
sticky completed-result review button. Individual shape decisions remain separate
from ordinary common-model coverage and later joint approval. Runtime `713b6dc` /
dev174 is verified installed after exact-package checks, fresh backup, idle guard
and installed-byte/project-state comparison. 119 unique source workflow/UI cases
pass, including 38 additional dead-end cases. See the [workflow and limits](PILOT_NEXT_FORM.md),
[dead-end checks](PILOT_DEAD_END_CHECKS.md) and [delivery record](V174_DELIVERY.md).
No owner trial was prepared or run. Existing fits/reviews stay unchanged; no Drive upload.

# Development continuity — dev173 working fit and multiple area instructions

An earlier selected fit now has a real working view and a dedicated preparation
route that binds its complete saved field. Multiple original-surface points can
be edited in one session with independent improve/retain instructions. Historical
fits/reviews remain intact; old failed results remain searchable comparisons.
See [behavior, verification and limits](PILOT_WORKING_FIT_AND_AREAS.md).
Runtime `e3b3a59` / dev173 is verified installed after exact-package,
backup/idle and installed-byte/state checks. See the [delivery record](V173_DELIVERY.md).
No owner trial has been prepared or started. Drive distribution remains separate.

# Development continuity — dev172 changed-mark capture repair

New/changed problem marks no longer inherit improvement measured on older marks
when selecting a regional proposal. The freshly bound capture measurement guides
the next hypothesis and the saved field remains retained. Existing trials and
reviews remain unchanged. See [behavior and limits](PILOT_MARK_SCOPE.md).
Runtime `610dba4` / dev172 is verified installed after exact-package,
backup/idle and installed-byte/state checks. See the [delivery record](V172_DELIVERY.md).

# Development continuity — dev171 suitable-fit continuation

An approved protected local fit now offers an explicit, field-preserving route to
prepare a separate standard-atlas-objective check. The original approval remains
local; new review and common-model coverage/joint gates are retained. See
[behavior, verification and limits](PILOT_SUITABLE_NEXT_STEP.md).
Runtime `fc203d1` / dev171 is installed after exact-package, backup/idle
and installed-byte/state checks. See the [delivery record](V171_DELIVERY.md).
Existing owner fits remain unchanged. No scientific owner optimizer was started.

# Development continuity — dev170 current pilot To-do implementation

The three current requests (cumulative +300, control-point count before starting,
and visibly bounded action buttons) are implemented. See
[behavior, verification and limitations](V170_PILOT_CONTINUATION.md).
Existing fits and approvals are retained; no owner computation is started.
Runtime `cf66a72` / dev170 is installed after exact-package, backup/idle
and installed-byte/state checks. See the [delivery record](V170_DELIVERY.md).
Historical unchecked research and independent-acceptance gates are not new
requests and are not marked fulfilled by these source changes.

# Development continuity — dev169 retained pilot finish repair

dev169 repairs final configuration serialization when one approved joint fit was
retained through later stages. It restores the verified inherited review during
reopening and permits retrying a partially written finish without a new fit,
duplicate decision or overwritten evidence. Sparse timing does not become a
calibrated runtime estimate. See [scope and verification](PILOT_FINISH_RECOVERY.md).
Runtime `0ddfa6b` / dev169 is installed after exact-package, fresh
backup/idle and complete installed-byte/state verification. See the
[delivery record](V169_DELIVERY.md). The existing saved pilot can be finished
without another optimization or integration check. Drive was not updated.

## Verified dev168 joint initialization delivery

Source dev168 transfers verified accepted individual fields to new adaptive joint
checks on one original basis, exposes accepted-fit recovery, rejects incompatible
local seeds and identical rejected joint starts, and reports per-form regression.
Shared estimation flags and numerical settings remain unchanged. See
[scope, source binding and qualification](PILOT_JOINT_START.md).
Runtime `9aff468` / dev168 is installed after exact-package, fresh backup/idle and
complete installed byte/state verification. See the [delivery record](V168_DELIVERY.md).
No owner fit was restarted and no Drive upload was requested. Final joint fit
quality remains an owner review; copied zero-step evaluations do not establish
anatomical success or a runtime speedup.

## Verified dev167 desktop delivery

Source dev167 fixes the next-form feedback transition: local comparison fields
are retired when changing animals, while shared settings/control locations stay
bound. Existing immutable coverage views are read compatibly without changing
their fits. See [scope and verification](PILOT_CROSS_FORM_FEEDBACK.md).
Runtime `1a15025` / dev167 is installed after exact-package, fresh backup/idle
and installed byte/state verification. See the [delivery record](V167_DELIVERY.md).

## Earlier dev166 gradient repair

The qualified dev166 source: the
[surface-gradient root repair](PILOT_GRADIENT_REPEATABILITY.md) replaces the
non-reproducible legacy CPU vertex retrieval with equivalent deterministic
indexing for new guarded regional trials. Native copied-input repeatability,
normal completion/export and focused source checks passed. The next-step schema
failure is also fixed by clearing the complete regional runtime contract during
cohort staging. Native L-BFGS tolerance stops are recognized separately.
The [earlier error-handling repair](PILOT_NUMERICAL_FAILURES.md) is included.
Runtime `d099732` / dev166 was installed after exact-package display/cancel,
fresh backup/idle and installed byte/state verification. See the
[delivery record and limits](V166_DELIVERY.md).

## Earlier dev165 intermediate-review delivery

The dev165 [intermediate-review implementation](PILOT_INTERMEDIATE_REVIEW.md)
adds ten-minute active-work reviews to newly prepared guarded regional fits.
Continuation keeps the same optimizer in memory; a requested early finish remains
distinct from native convergence and still undergoes export/QC. The owner's goal
is captured projections and the right overall shape, allowing small surface
differences. Runtime `9b09531` / dev165 was installed after native preservation,
exact-package Windows/process checks, fresh backup/idle checks and installed
byte/state verification. See the [delivery record](V165_DELIVERY.md).
The next practical check is the owner's new regional fit; existing prepared/running
studies retain their recorded behavior. The alternative-method investigation is
closed at the owner's request; do not pursue it further.

Owner priority on October 28: **November 15, 2026 is the feature cutoff**.
The usable pilot, bounded waiting and reliable cancellation take priority over
feature expansion. First resolve iteration effort versus actual local/global
surface improvement using immutable saved states. Keep the preserved alternative-
method results outside production. See the
[deadline and iteration decision contract](PILOT_DEADLINE_AND_ITERATIONS.md).

## Earlier dev164 desktop delivery

The [detail-routing repair](PILOT_DETAIL_ROUTING.md) addresses owner feedback about
long local fits with remaining short/missing projections. Rewording detail/missing
no longer suppresses trusted evidence for a new finer residual hypothesis.
Same-objective continuation and all numerical/preservation gates remain strict.
The owner explicitly authorized packaging and installation of dev164 on October
28, including all preceding UI/R improvements. This establishes no fitting
throughput speedup or anatomical success guarantee. The owner ended the next
attempt externally; preserve it as interrupted and do not restart it.

Cancellation now has a direct launch-bound supervisor route which avoids waiting
for the execution worker's stdin reader. See [scope and verification](PILOT_CANCELLATION.md).
Fresh backup, idle checks, exact-package checks and installed byte/state
verification passed for runtime `724bb14` / dev164. See the
[delivery record and limits](V164_DELIVERY.md).

The subsequent [workflow robustness review](WORKFLOW_ROBUSTNESS_FOLLOWUP.md)
adds cancellable complete-cohort source verification when selecting a template,
retires old suggestions during reanalysis, makes saved views dimension-aware
and gates exports on view readiness. One-axis PCA is displayed explicitly.
R export now explains source availability and supplied units. This remains
part of the owner-authorized dev164 delivery scope.

Current source adds landmark/template guidance, selected-alignment help, short
shape-space descriptions, a clearer Visualization page and verified handoffs
for base R or separate geomorph landmark analysis. The shorter repository entry
point retains the [detailed engineering reference](ENGINEERING_REFERENCE.md).
See the [user guide](USER_GUIDE.md) and [R export contract](R_EXPORT.md).
The [verification record and limits](SOURCE_UI_R_FOLLOWUP.md) distinguish this
tested source follow-up from the installed runtime and owner pilot acceptance.

The earlier source-only installation deferment was lifted by the owner's explicit
October 28 request. The independently verified
installed runtime at that delivery was dev164 / `724bb14`. No fit, atlas, objective,
threshold, existing result or approval is changed. No Drive upload was requested.

## Earlier v163 stable fit inspection

v163 permits approval/rejection/relative feedback on matching settled previews;
full detail is explicitly optional and no longer automatically loads. Selected
saved comparisons also use bounded source-bound previews. A blank or stale image
cannot qualify. This supersedes the earlier dev162 full-geometry review policy.
It also fixes a styled waiting-hint/layout feedback loop which repeatedly resized
the inspection canvas, invalidated its complete frame and toggled decision
availability. Actual-stylesheet regression checks cover three window sizes and
navigation recovery. See [cause, verification and limits](V163_INSPECTION_STABILITY.md).
This source change leaves fitting parameters and numerical criteria unchanged.
Runtime `eff8f7f` / dev163 is installed after backup, source/exact-package/native
Windows checks and installed byte/state verification. See
[delivery and remaining limits](V163_DELIVERY.md). Existing fits remain usable;
owner practical review is next. Drive intentionally remains v98.

## Earlier v162 pilot review and iteration headroom

The current source adds complete-geometry decision gates, optional full saved
comparisons, modal review cleanup, larger new regional iteration allowances,
provisional method comparisons without approval, cached selected-pair input
hints, an explicit different-test route from a trusted parent after a
qualified numerical failure, and additional adaptive saved-field verification
headroom without changing fitted parameters or accuracy thresholds. See
[behavior, verification and boundaries](V162_PILOT_REVIEW_AND_EFFORT.md).
Contrasting real-form optimizations, source and exact-package behavior checks,
and installed byte/state verification are complete for runtime `377b986` /
dev162. See [installed delivery and remaining limits](V162_DELIVERY.md).
Anatomical and common-atlas/PCA approval remain separate. Drive remains v98.

## Earlier v162 accepted-field continuation

v162 source continues a finite, inspected, capped regional field with its actual
staged objective, original control basis and preserved prefix. It retains the
human's Suitable decision and avoids repeated full-field verification for each
improvement-menu option. New regional trials use at least 37 RK2 timepoints;
same-objective continuations retain their exact old grid. See
[behavior, precision and boundaries](V162_ACCEPTED_FIELD_CONTINUATION.md).
Source integration tests pass; a tested v162 installer is still pending.
Installed runtime remains `d58c4aa` / dev161 and Drive distribution remains v98.
The real-form practical fit remains preserved without further anatomy tuning.

## Earlier v161 engineering continuation

Newly prepared regional singleton L-BFGS trials now bind finite evaluations,
accepted states and exports, retaining immutable best parameter checkpoints.
Generated-adapter native CPU probes preserve baseline finite evaluation and
accepted-state sequences; numerical and context failures stop explicitly.
See [scope, qualification and remaining limits](REGIONAL_NUMERICAL_GUARD.md).
This source change does not install or qualify the complete automatic pilot.

Experimental augmentation now shares bounded immutable original grids within
one call, with fresh content and file-identity checks. Focused guards and actual
integrated-source canonical output parity pass; this changes neither fitted
fields nor fit acceptance. See [cache scope and verification](ORIGINAL_GRID_AUGMENTATION_CACHE.md).
The installed runtime remains unchanged while automatic-fit qualification proceeds.

Saved-result diagnosis now distinguishes exact triangle-pair contacts, discrete
surface representation, numerical stopping and pipeline overhead. Private
loader/acceptance-observer prototypes are not production changes or a qualified
new fit. See [diagnostic boundaries and remaining gates](PROSPECTIVE_REGIONAL_SEARCH.md#saved-result-diagnosis-and-private-prototypes-26-october-2026).

The subsequent bounded-basis native search is complete and remains unqualified:
outside/shape/transition/temporal checks pass, while contact/spatial checks do not.
See the [latest checkpoint and stop/runtime limits](PROSPECTIVE_REGIONAL_SEARCH.md#subsequent-bounded-basis-checkpoint-25-october-2026).
This is genuine new optimization with an audited good prefix; the successful
manual reference is used only by the independent judge. Experimental source has
not been installed, and independent-specimen/general-runtime qualification is open.

Experimental source qualification now exercises newly optimized regional fields,
not only saved-field replay. See [prospective search and limits](PROSPECTIVE_REGIONAL_SEARCH.md)
for measured capture/support, consistent RK2 frames, confidence-based preservation,
whole/local recovery and operation-scoped preparation checks. This remains
single-form development under qualification; installed runtime `d58c4aa` / `dev161`
and the distributed installer are unchanged. No common atlas/PCA approval follows.
Experimental follow-up adds global contact refinement on the original material
grid and a measured whole-surface recovery hypothesis after marked detail is
reached. Related regressions pass; reference-equivalent automatic search remains
a separate empirical gate.

v161 implements explicit local surface objectives, retained-position protection,
shape-compatible common-movement guides and preserved-prefix residual fields.
The three controlled native spacing cases reproduce the Codex fields and dense
endpoints. See [behavior, native evidence and limits](V161_PROTECTED_REGIONAL_PILOT.md).
Runtime `d58c4aa` / `dev161` is installed; source, exact frozen and installed
functional checks, backup/idle, package and owner-file/Qt preservation checks pass.
See [delivery evidence](V161_DELIVERY.md) for the distinction between native parity,
real-field replay and prospective search/cohort qualification still to be done.
Regional single-form success is not approval of a common atlas/PCA objective.

## Historical v160 marked-area response

v160 separates explicit Clear from empty feedback, restores compatible historical
patches without changing evidence, and uses same-patch measurements of saved fits
to guide subsequent hypotheses. See [behavior and limits](V160_REGIONAL_RESPONSE.md).
Runtime `9ed011e` / `dev160` is installed after backup/idle, source/exact-package
and installed verification. See [delivery and remaining limits](V160_DELIVERY.md).
No owner/native fits were started; future anatomical benefit remains unverified.

## Historical v159 delivery

v159 replaces one-test-per-hypothesis recovery with feedback-driven contrast
levels and revisitable families. Selector previews are prepared in a worker;
actual preparation retains fresh evidence checks. A good comparison can remain
separate from an unfinished field's numerical initialization. See
[behavior and qualification boundaries](V159_ADAPTIVE_RECOVERY.md).
Runtime `88ee357` / `dev159` is installed. Source, exact frozen and installed
workflow, backup/idle and post-probe preservation checks pass; see
[verified delivery](V159_DELIVERY.md). Anatomical benefit remains open.
No owner/native fit was started.

## Historical v158 delivery

v158 source addresses the owner's exhausted guided recovery: a bounded nested
control-point test retains the saved initial field and propagates the chosen
common basis through coverage/joint checks. Saved attempt/stop/feedback summaries
and direct original-template alignment inspection replace the stale disabled
action at the end of automatic suggestions. See [scope and limits](V158_PILOT_DIAGNOSIS.md).
Runtime `3a4376e` / `dev158` is installed. Source/exact frozen/installed UI,
backup/idle, package and owner-file/Qt preservation checks pass; see
[verified delivery](V158_DELIVERY.md). Anatomical benefit and owner acceptance remain open.
No owner/native fit is authorized during this engineering work. Older snapshots follow.

v157 source addresses repeated local-detail failures after v156: explicit native
iteration-limit evidence first offers more optimization on the unchanged saved
single-form field, with a separately bounded allowance and new optimizer history.
Repeated unsuitable detail hypotheses lead to another explained adjustment;
retained references, separate Run and fresh visual review remain required.
See [behavior and qualification boundaries](V157_CAP_AWARE_PILOT.md).
Runtime `637f600` / `dev157` is installed. Source, exact frozen and installed
checks, backup/idle and preservation guards pass; see [verified delivery](V157_DELIVERY.md).
No owner/native fit was started; anatomical benefit remains open. Older snapshots follow.

The owner authorized fixing the almost-correct-fit regression and remaining
collected follow-ups. v156 adds compatible saved-field initialization, conservative
detail changes, explicit retained/first-fit access, global regression warnings and
the unmarked-feedback save repair. Content/rules-bound mesh checks and compatible
alignment/metadata/measurements are reused across projects; explicit revalidation
and phase-specific progress remain available. Heatmaps add a visible all-map
control and corrected new-media captions. See [scope and limits](V156_REFINEMENT_AND_REUSE.md).
Runtime `29e882b` / `dev156` is installed.
Source/exact frozen/installed workflow, cache and existing-result heatmap checks pass;
owner project/state and Qt settings are preserved. See [verified delivery](V156_DELIVERY.md). Do not infer a new scientific run or
biological improvement from development checks. Older snapshots below are historical.

v155 source adds **Correct/change existing landmarks…** in Step 1, with searchable
multiple selection and loaded existing points. Save merges only selected points
into a separate complete CSV, activates it and invalidates prior GPA/input review.
Other coordinates, original files and saved fits remain preserved. No scientific
job starts. See [behavior](V155_LANDMARK_CORRECTION.md) and [delivery state](V155_DELIVERY.md).
Runtime `fee2856` / `dev155` is installed.
Source/exact frozen/installed correction and retained pilot/video checks pass;
owner project/settings remain unchanged. See [verified delivery](V155_DELIVERY.md).
The v154 and older snapshots below are historical.

v154 source adds independent better/same/worse/unsure feedback, symptoms, notes
and a visible earlier-fit starting-point chooser. Non-improvements retain the
earlier baseline; explicit historical approval can be reused without refitting
that form. No approval is inferred from preference. See [behavior](V154_PILOT_FEEDBACK.md)
and [verified delivery](V154_DELIVERY.md). Runtime `0f37dd4` /
`dev154` is installed; source/exact frozen/installed workflow, feedback, saved-fit
reuse and review-video checks pass with preserved owner files/settings.
No owner/native fit or installer upload.
The v153 and older snapshots below are historical.

The owner's rejected coverage fit exposed the limit of the v152 allowance.
v153 source separates starting-method preference from anatomical approval,
refines one form before checking the remaining selected forms, and returns a
failed individual or joint fit to visible targeted recovery. Every batch still
requires an explicit Run; there is no arbitrary cumulative trial cap. Exact
compatible historical approvals can be reused, with fresh source/review checks.
See [behavior and boundaries](V153_INTERACTIVE_PILOT.md). Runtime `f3bf780` /
`dev153` is installed; source/exact frozen/installed workflow and review-video
checks pass with preserved owner files/settings. See [delivery](V153_DELIVERY.md).
No owner/native fit or installer upload.
The v152 and older snapshots below are historical.

The owner's accepted fit exposed a budget dead end. v152 adds a source-bound,
explicit minimal allowance for remaining unchanged coverage checks and persistent
transition errors. Preparation never starts fits; complete visual coverage and
the joint check remain required. See [cause and behavior](V152_PILOT_BUDGET.md).
Runtime `590ef04` / `dev152` is installed after verified backup and fresh idle
guards. Source/exact frozen/installed workflow checks and owner-file/settings
preservation pass. See [verified delivery](V152_DELIVERY.md). No owner/native fit
or installer upload. The v151 snapshots below are historical.

Owner scope now includes the subsequent pilot follow-ups and regional feedback.
v151 source adds separate method cards, visible recovery after rejection and
source-bound 3D surface-brush feedback with measured patch/global follow-up checks.
Every hypothesis prepares one trial; Run, visual approval, renewed cross-checks
and joint confirmation remain explicit. See [scope](V151_REGIONAL_PILOT.md).
Runtime `dfb88de` / `dev151` is installed. Source/exact frozen/installed workflow,
regional geometry and 2x review-video checks pass; owner files/settings remain
unchanged. See [verified delivery](V151_DELIVERY.md). No new owner/native fit or
installer upload. The v150 snapshot below is historical.

The owner's 22 October follow-up authorizes the collected pilot repairs. v150
recursively clears nested view controls, gates decisions on displayed geometry,
restores primary-action emphasis and reuses verified alignment before rebuilding
previews. Template suggestions add multiscale local summaries, contextual reviews
and explicit uncertainty. See [scope and verification](V150_PILOT_REPAIRS.md).
No scientific fit is launched. The previous delivery snapshots below are historical.
Runtime `9307cbe` / `dev150` is installed; source/exact frozen/installed workflow,
2x review-video and owner-file/settings preservation checks pass. See
[verified delivery](V150_DELIVERY.md). No installer upload or scientific fit.

v148 source repairs the explicit pilot action after project-directory or method
changes. Both buttons prepare the current configuration through the existing
guarded project/review/readiness chain instead of rejecting the stale binding or
navigating with an old review. See [cause and verification](V148_PILOT_PREPARATION.md).
Runtime `f7bdc69` / `dev148` is installed after complete verified backup and fresh
idle guards. Source/exact frozen/installed probes exercise both actual buttons
through the pilot opener with zero attempted fits; post-probe project/settings
preservation is verified. See [delivery evidence and baseline test limits](V148_DELIVERY.md).
Older delivery snapshots below are historical; do not repeat installation or
interrupt owner work based on a delivery-time idle snapshot.

v147 source adds automatic Current/Varifold comparison for new guided desktop
projects. Six matched fresh trials use the same pilot originals; independent
regional geometry, shrinkage diagnostics and repeat ranges guide a cautious
recommendation. Every-specimen visual approval remains required. The categorical
method persists through later stages and full-cohort configuration; saved manual
pilots are unchanged. See [protocol and verification limits](V147_AUTOMATIC_ATTACHMENT.md).
Native prospective comparison and independent first use remain open. No optimizer
is executed during implementation or delivery. Runtime `6938897` / `dev147` is
installed after complete verified backup and fresh idle guards. All 57 final
focused source cases and source/exact frozen/installed comparison probes pass;
post-probe project/settings preservation is verified. Existing project methods
are restored accurately and new automatic studies use separate configuration-bound
folders. See [verified delivery](V147_DELIVERY.md). The v146 snapshots below are
historical.

Owner first use exposed a missing modal-opening case in v145: the correct fit
window was selected, but preparation stayed marked busy until that window closed,
so review was compressed at 1000×. v146 publishes loader activity before result
callbacks enter modal review. All 56 focused source cases pass, including the
actual asynchronous pilot opener and decoded rotating-mesh frames. See
[cause, repair and verification boundaries](V146_MODAL_REVIEW_RECORDING.md).
Runtime `ced5e4d` / `dev146` is installed after complete verified backup and fresh
idle checks. Exact frozen/installed actual-opener MP4 probes confirm sustained mesh
content and three different recorded orientations; bundle/registry/startup/media
and post-probe owner-file/settings preservation checks pass. See
[delivery](V146_DELIVERY.md). Independent owner acceptance remains open; prior
v145 direct-viewer probes did not cover this production transition.

The owner's v145 clarification restores normal interaction to 10×, including
paths and landmarks, and records only ready pilot fit evaluation at 2×.
Calculation/loading remain 1000×. See [scope and checks](V145_PILOT_REVIEW_RECORDING.md).
Runtime `4ba6bf9` / `dev145` is installed after full backup and fresh idle guards.
All 26 focused source cases, exact frozen/installed actual-viewer MP4 probes,
bundle/registry/startup/media and owner-file/settings preservation checks pass.
See [verified delivery](V145_DELIVERY.md). Independent real-pilot first use remains
open. The v144 installation snapshot below is historical.

v144 changes human review/decision recording to 1× and retains 1000× calculation
and loading. The tested Windows runtime `6aa6650` / `dev144` is installed after
full backup and fresh idle checks. All 25 focused source cases, exact frozen/
installed recording probes, bundle/registry/startup/media and preservation checks
pass. See [scope](V144_REAL_TIME_REVIEW_RECORDING.md) and
[delivery](V144_DELIVERY.md). Independent owner acceptance remains open. The
earlier v143 delivery snapshots below are historical; its reported heatmap issues
remain open and were not part of this recording update.

For a new chat, start with [current continuation guidance](CHAT_CONTINUATION.md)
and the owner's latest private handoff. The owner has since reopened the app and
reported open heatmap clarity/all-map usability issues; see
[current acceptance](PCA_VISUALIZATION_EXPORTS.md#heatmap-clarity-and-all-maps-view--pending).
Delivery-time closed/idle states and historical next steps below are not live
state or instructions to repeat completed work.

v143 extends named views to all generated visualization media, keeps the preview
renderer warm, adds specimen hover IDs and side-by-side PCA/SD/map/movie views.
All-media publication is atomic and reuses verified native samples without
scientific execution. See [behavior and delivery gates](V143_VISUALIZATION_VIEWS.md).
Runtime `994e7be` / `dev143` is installed after complete backup and fresh idle
guards. All 64 distinct source checks and exact frozen/installed full-media
probes pass; five source/frozen/installed views are pixel-identical. Bundle,
registry, startup/media and original-file checks pass. At delivery the owner
application remained closed; no scientific action or installer upload occurred.
See [verified delivery](V143_DELIVERY.md). These checks do not establish independent
first-use acceptance; the heatmap report above remains open. The v142 delivery
below is historical.

v142 replaces exact-directory result selection with a searchable library of
recent/added projects and previously opened results. Nested selected-calibration
atlases are found in a bounded background search; optional trial fits and local
display names reduce navigation noise. Existing full verification on explicit
opening is preserved. See [behavior and delivery gates](V142_RESULT_LIBRARY.md).
The tested Windows runtime `951de4c` / `dev142` is installed after complete backup
and fresh idle checks. All 126 source cases pass (one expected optional skip),
exact frozen/installed library probes pass, both source/frozen/installed views
are pixel-identical and original project/preference hashes are unchanged. Bundle,
evidence, registry and media/startup checks pass. The owner app remains closed.
See [verified delivery](V142_DELIVERY.md). The v141 delivery below is historical.

v141 separates the Stage 7 PCA mesh view from the PCA camera, adds a large
rotatable preview with named result-bound views and replaces coarse 3D specimen
triangles with detailed image glyphs. Current-view/gallery exports preserve the
selected PCA orientation and exact scores. Existing SD/movie and comparison-method
views are outside this change. See [scope and remaining gates](V141_MESH_VIEWS.md).

The tested Windows runtime `908c44c` / `dev141` is installed after full backup and
fresh idle checks. All 38 source cases, exact frozen/installed view/export probes, bundle
hashes/evidence, registry and startup/media smokes pass. Five source/frozen/
installed images are pixel-identical; original project bytes are unchanged.
The owner app remains closed. See [delivery verification](V141_DELIVERY.md).

Snapshot: 2026-10-20. This is a public, software-only continuation guide. Detailed
research results, local paths, account destinations and run identities belong in
the owner's private project handoff, not this repository.

Owner workflow update, 2026-10-01: installer uploads to Drive are now on explicit
request only. Automatic task-scoped GitHub and existing Project log updates
continue. Source, local installation and the last verified Drive package remain
separate states; retaining an older Drive package without a requested upload is
intentional, not an unfinished delivery. No rebuild or version bump is needed
for this documentation-only policy change. See the standing rules in `AGENTS.md`.

## Product scope

DiffeoForge guides a reproducible Deformetrica workflow: input checks, documented
alignment, provisional parameter exploration, atlas execution, human visual QC,
and comparison of shape-space representations. It does not establish universally
correct parameters or interpret biology for the researcher. Deformetrica is the
default supported reference route; the Modern engine remains evidence-gated.

## Current source work

v140 fixes another frozen-gallery dependency: Matplotlib's PDF writer was omitted
by automatic backend discovery. The spec explicitly includes all GUI/image/vector
backends used by the app; media preflight now exercises PNG/JPEG/PDF/SVG and MP4.
Thirty-three focused source cases and a complete synthetic renderer/Qt gallery probe
pass. The exact frozen full gallery, local installer, installed bundle/evidence
hashes and installed format/startup smokes pass. Runtime `0a563be` is installed;
all five views and video playback for an existing completed result pass. Subsequent
test-only guards correctly skip optional Matplotlib checks in minimal CI. See
[scope](V140_GALLERY_BACKENDS.md) and [delivery gates](V140_DELIVERY.md).

v139 fixes absent imageio metadata in the Windows bundle and adds a frozen MP4
encode/decode gate. Visualization checks media support before native work and
retains existing endpoint results for retry. Runtime `32f8587` passes 27 focused
regression cases with clean exit, the exact frozen media smoke, complete build
and installer checks. It is installed after verified backup and fresh idle
guards: all 3,472 bundle files, six companions, registry and installed startup/media
smokes pass; original project contents remain unchanged. Source, installed and
distributed versions remain separate; see [repair and delivery](V139_MEDIA_RUNTIME.md).
The automatic convergence-gated result-preparation request remains a backlog item.

v138 implements the owner-authorized desktop backlog: in-app results for saved
shape-space methods, optional mesh-based 3D views, individual media exports,
light/dark/custom-accent appearance, recent cap-improvement advice, shorter UI
copy, demo removal, completed-pilot refinement and desktop final-export recovery.
New WSL runs add launch-bound cancellation supervision; mesh measurements gain a
content/transform-bound scalar cache. A prospective mesh-resolution study freezes
approved levels and thresholds before separately started runs. See
[scope, checks and remaining gates](V138_DESKTOP_BACKLOG.md).

The exact runtime57b6278 Windows build and local installer are verified; 375
desktop/v138 cases pass with clean process exit. Ten source/frozen UI images are
byte-identical. See [delivery and remaining gates](V138_DELIVERY.md). Post-freeze
completion changes affect only tests, CI and documentation, preserving runtime
and build inputs. That build was held while v137 was active and is now superseded
by the installed v139 repair above. Additional owner-provided Linux/macOS and HPC
systems are unavailable; scientific, platform and independent usability gates
remain open. No current run is migrated, stopped or restarted by this work.

v137 moves repeated pilot presentation verification, comparison preparation,
review saving and stage selections off the GUI thread, retaining fresh worker
snapshots and limiting verification reuse to a single read. Process recording
continues across all pilot/atlas tasks in one project session. Busy workflow
phases use 1000×; required review/decision phases use 10×, independent of mouse or
keyboard activity. Unresponsive GUI intervals are omitted after recovery and
documented in the timing companion. Manual recording finish or app close saves
the video. Scientific/approval gates remain unchanged. See
[behavior and verification boundaries](V137_RESPONSIVE_PILOT_RECORDING.md).
Thirty final focused cases pass, including global waiting-rate behavior across
owned popups and retained provisional warnings before new trials start. The broad
167-case run passed 162 cases; five test contracts were migrated for asynchronous
presentation and the existing full-cohort initializer, and their focused checks
now pass. Synthetic source UI/MP4 checks pass without scientific jobs or QC writes.
Exact frozen and installed UI/MP4 probes pass on runtime `393388b`; ready layouts
match pixel for pixel. The tested v137 build is installed after a verified previous
runtime backup and fresh closed/idle checks. All 3,463 bundle files and six evidence
companions, registry version and installed startup smoke pass. Ordinary-shell
ancestry and independent reconnection are verified before scientific dispatch.
See [delivery evidence](V137_DELIVERY.md). Drive distribution remains v98 because
no new upload was requested. Scientific validation and anatomy approval remain
separate from these software checks.

v136 adds an explicit finer saved-evaluation adoption route in Stage 4. It reuses
two checked grids and computes only the missing nested grid without running an
optimizer. A separate immutable evaluation candidate preserves original-field
provenance and needs fresh human QC and explicit provisional completion. The
full-cohort configuration retains the selected evaluated grid. No source-grid
convergence or fit metric is relabeled as a new-grid observation. See
[scope and separate gates](V136_RESOLUTION_ADOPTION.md). Source, tested build
and installed states remain separate; this supersedes the pending v135 delivery.
84 scoped cases pass across broad regression and corrected fixture/UI-contract
reruns; all10 adoption cases pass on the final runtime source8e0893b. Three-state
source, exact frozen and installed UI probes and Ruff pass. Full bundle/installer
checks, safe backed-up installation as dev136, companions/smoke and ordinary-shell
startup are verified. Runtime8e0893b and packagingb96e6a2 have byte-identical runtime
and build inputs; the latter only changes tests/docs. See
[delivery evidence](V136_DELIVERY.md). Native study evaluation, human QC and
independent first use remain separate; no scientific job was dispatched by delivery.

v135 separates the selected final fit's shape review, time resolution and
optimizer status in three persistent lines. A failed time-grid check explains
why a good-looking reconstruction may still change with finer time steps, and
the primary action names the next grid for that selected fit. Repeated technical
warnings remain folded. See [scope](V135_PILOT_CHECK_EXPLANATION.md).
The existing verified assessment is reused; no extra mesh read or check-artifact
hashing occurs on selection. Mathematical/completion gates are unchanged.
Source, tested build and installed states remain separate. Installed remains
v132 until safe backed-up installation after saved normal close and finished
video encoding. The previously uninstalled v133/v134 changes are included;
do not install either intermediate build.
65 scoped cases, source/exact frozen UI checks and the complete five-executable
bundle/installer verification pass. Tested runtime source is 78781eb; the
installed app remains v132 with active pilot/encoder processes. Safe backed-up
installation and installed checks remain pending; no installer upload requested.

v134 exposes the approved Stage 2/3 baseline in the persistent footer and makes
it the explicit next step after all new options are rejected. Technical retries
stay separate. Stage 4 now shows one contextual action, short status and folded
check details; a finer refit is bound to the selected saved fit. Mathematical,
approval and completion gates remain unchanged. See [scope](V134_PILOT_NEXT_STEP.md).
105 distinct scoped cases, actual source/exact frozen UI checks, the full
five-executable bundle and installer verification pass. Runtime source is
08a6f66; source/readiness and installed states remain separate. Installed stays
v132 while the owner's application and video encoder are active. Normal saved
close, finished encoding, full backup, fresh idle guards and installed checks
remain pending. Do not install the intermediate v133 over the active app.

v133 makes both saved/current attempt identities explicit and guards surface
delivery against a changed selection, a different loaded current fit and
self-comparison. Byte-identical exports from separate runs are labeled, rather
than treated as incorrect identities. The reported intermittent display was not
reproduced in the inspected recent pair. See [scope and limits](V133_FIT_COMPARISON_IDENTITY.md).
Exact frozen comparison, bundle/worker/startup/preparation and installer checks
have passed. Installed remains v132 while the owner uses the pilot; normal saved
close, verified backup, fresh idle guards and installed verification are pending.
Scientific results and saved preferences are preserved. No installer upload was
requested.

v132 moves relative feedback into the actual individual-fit inspection: compare
the two surfaces, select better/worse/equal, then explicitly accept/reject.
The hidden independent comparison entry point is removed. Ranking alone neither
persists a decision nor launches a fit, and the current loaded mesh objects are
reused. See [workflow and boundaries](V132_INLINE_FIT_INSPECTION.md). The tested
v132 is installed after a verified full backup and fresh application/backend
idle checks. Exact product inspection/native/recording probes and ordinary shell
startup passed. See [verified delivery](V132_DELIVERY.md). Source, runtime and
installer distribution remain separate; no installer upload was requested.

v131 adds synchronized side-by-side individual-fit comparisons, better/worse/equal
feedback and a persistent best starting point. New attempts use that verified
field, preserving it after worse feedback and across reopening. Relative ranking
does not grant anatomical approval. See [behavior and boundaries](V131_FIT_PREFERENCES.md).
The same version repairs recording of the actual separate pilot and nested
review windows by assigning their application owner, retaining visible workflow
context across external focus changes, and using a selected project directory
for early landmark videos. Prior recordings/results are preserved. The tested
v131 was installed after normal owner close, verified backup and fresh idle
guards. Exact frozen/installed window recordings and native best-field successor
checks passed, along with payload/companion verification and ordinary shell
startup. See [verified delivery](V131_DELIVERY.md). Source, runtime and installer
distribution remain separate; demo removal remains an open task.

v130 adds owner-authorized, remembered opt-in DiffeoForge-only process recording:
10× active interaction, 300× long waits, and automatic MP4 export after each
completed computation with immediate follow-up recording. Encoding uses bounded
background work and compressed segments; verified local exports, explicit
capture-gap labels and presentation-only partial recovery preserve scientific
job boundaries. See [behavior and limits](V130_PROCESS_RECORDING.md). Source,
tested build and installed version are tracked separately; no installer upload
is implied. Demo removal below remains an open task.

The previous tested v130 was installed after the owner closed dev129 normally, a complete
verified backup and fresh application/backend idle guards. Installed payload,
all six evidence companions, exact-product recording/export/native MP4 playback
and normal Windows shell startup passed. Recording remains opt-in. See
[verified delivery](V130_DELIVERY.md). Installer Drive is unchanged.

Owner backlog update, reaffirmed 18 October 2026: remove the visible **Open demo**
button (`open_demo_button`), demo/presentation mode, other demo UI entry points,
shortcuts and packaged assets. The owner reports that the button remains in
installed v130. The roadmap task stays open until removal is implemented,
tested, installed and checked in the installed UI. Real projects/results and
engineering test fixtures remain preserved. This is a backlog clarification only.

v129 implements the owner-selected Pilot/PCA work and the follow-up Visualization
page and iteration-budget recommendation. New pilots use one-fit/review steps;
optional controls move inside the scroll area, full detail/proxies reuse verified
geometry, and completed/density layouts have real size/scrolling checks.

The new Visualization rail page contains exact-score mesh PCA, automatic mean
and +/-2 SD views, comparable heatmaps and synchronized opposing-view movies,
plus a presentation-only offline gallery ZIP. Native Shooting now proves the
effective grid and physical t=1 in versioned v0.2 results. Legacy evidence is
retained and labeled. Native public fixtures, media decoding, UI playback,
source-preservation and cache/close/release guards were checked. Selected pilot
iteration observations now inform a visible, bounded starting budget; caps and
native tolerance stops remain distinct. See [scope and limits](V129_PILOT_AND_VISUALIZATION.md).

The earlier dev129 delivery followed a complete verified v128 backup and fresh
idle guards. Its installed files and six evidence companions matched the build;
frozen/installed media playback, export and ordinary shell startup passed. See
[historical delivery](V129_DELIVERY.md). The last distributed installer
is unchanged; no installer upload was requested. Independent first-use and
scientific acceptance remain separate.

v128 makes the ten-iteration early anatomical checkpoint optional and disabled
for new preserved-pilot handoffs. Existing early checkpoints can explicitly
continue without recording an anatomical approval; the decision is bound to
verified evidence and retained by immutable successors. Old approvals and real
rejections remain preserved. Final full-cohort QC remains required. See
[scope and continuation boundaries](V128_OPTIONAL_EARLY_REVIEW.md).
The tested Windows build is installed after a verified dev127 backup and fresh
idle guards;79 regressions and frozen/installed compiled-module probes passed.
See [verified delivery](V128_DELIVERY.md). Drive distribution is unchanged.

Persistent desktop startup must use the installed executable through the normal
Windows shell, outside assistant-owned launch interpreters/process trees. Use
the existing explicit crash-recovery and checkpoint-resume UI after verifying
that all writers stopped; preserve checkpoint bytes, reviews and source evidence.
See the operational startup boundary in [v128 delivery](V128_DELIVERY.md).

The owner-reported reopened density layout is repaired by v129's proper widget
reparenting and scrollable options. Actual pending/completed/density layouts were
inspected at the supported minimum and ordinary sizes; installed checks and
independent first-use acceptance remain separate from those source observations.

v127 fixes the main-workflow entry to completed pilots: a visible parameter-page
action opens saved results and the optional density comparison without applying
parameters or starting scientific work. Unchanged browsing preserves the current
configuration; a completed successor retains the ordinary explicit handoff. See
[scope and guards](V127_SAVED_PILOT_ACCESS.md). Build and installation evidence
are tracked separately from source and scientific first use.
The tested Windows build is installed after full backup and fresh idle guards;
source/frozen/installed access checks passed. See [delivery](V127_DELIVERY.md).

v126 adds an explicit density comparison of one chosen reviewed joint fit. A
separate sibling study compares a matched reference with nested 1.5×/2× common
bases; all remaining scientific settings stay fixed and original approvals remain
unchanged. Each new fit pauses for its own QC. Selection and fixed-state numerical
checks remain explicit; A–E screens and full-cohort jobs do not run automatically.
See [scope, protocol and limits](V126_CONTROL_DENSITY.md). Build/installation
evidence is tracked separately from source work and scientific first use.
The tested Windows build is installed locally after full backup and fresh idle
checks. See [verified delivery](V126_DELIVERY.md). No private fit or PCA starts
automatically; Drive distribution remains request-only.

v125 fixes the Stage 4 ready-state saved-fit chooser: stale stage-three IDs are
removed, current-stage choices survive redraws and both default check buttons
route to the displayed saved fit. Retained geometry keeps an explicit source-stage
label. Existing reviews and numerical/anatomical gates need no migration. See
[scope and verification](V125_SAVED_FIT_SELECTION.md).
The tested Windows build is installed after the owner closed the app normally,
full backup and fresh idle checks. See [delivery evidence](V125_DELIVERY.md).

v124 compares saved early-screen measurements and requires an explicit single
kept option for the joint test. Other approvals remain saved and deferred; joint
QC and numerical gates remain separate. Existing queues reopen without a rerun;
already-started legacy comparisons keep their scope. See
[scope and verification](V124_SCREENING_CHOICE.md). The tested Windows build is
installed after a full previous-version backup and fresh idle checks. See
[delivery and limits](V124_DELIVERY.md). Drive distribution remains request-only.

v123 adds a separate offline presentation window with eight freely accessible
stations, public recorded native examples and explicitly labeled illustrations.
It starts no analysis, writes no project/QC/settings state and changes no real
workflow gates. See [presentation scope and isolation](V123_PRESENTATION_MODE.md).
The verified Windows build is installed after a complete previous-version backup
and fresh idle checks. Frozen/installed demo, resource and shortcut checks pass.
See [v123 delivery](V123_DELIVERY.md). Drive distribution remains unchanged.

v122 measures discrete screening detail and component coverage, escalates bounded
decimation requests and retains originals when qualification fails. Finer trials
cannot reuse a checked approximation outside its matching-scale budget. Adaptive
continuation retains the seed tolerance after caps and avoids an unchanged-model
probe after explicit tolerance stops. Fit, integration and anatomical gates,
saved evidence and independently deployed server execution remain unchanged.
See [scope and qualification limits](V122_PILOT_DETAIL_AND_CONTINUATION.md).
The verified Windows build is installed locally after a complete dev121 backup
and fresh idle checks. Package/startup and compiled detail/mesh-worker probes
passed; a final read-only server check confirmed its independent execution.
See [v122 delivery](V122_DELIVERY.md). Drive distribution is unchanged.

v121 checks complete final-export and immutable-continuation storage for every
desktop reference cohort, including cohorts below the production threshold.
Binary source size no longer substitutes for ASCII output planning. Independent
30-second resource events keep live telemetry current while ordinary activity
reminders use 180 seconds. Scientific settings and separately deployed server jobs
remain unchanged. See [scope and regression boundaries](V121_STORAGE_AND_ACTIVITY.md).
The verified Windows build is installed locally after a complete previous-version
backup and fresh local idle checks. Installed hashes, companions, registry and
startup passed; the separate server computation remains untouched. See
[v121 delivery](V121_DELIVERY.md). Drive distribution is unchanged.

Explicit institutional-server migration guidance now covers byte-verified native
runtime/input staging, exact process identities at the deliberate stop boundary,
checkpoint restoration and a full-cohort origin-reference gate before optimization.
The deployment retains native scientific settings and records pending startup
verification honestly. This is an operational protocol, not a new transport UI
or universal server qualification. See [server migration boundaries](REFERENCE_SERVER_MIGRATION.md).

Explicit reference resume preparation can promote model arithmetic from float32
to float64 while retaining the tolerance and native comparator. The successor
protects the dtype/config change, original checkpoint bytes and a reference
recomputed in matching precision. Future caps retain both; default runs and
existing evidence stay unchanged. Scalar recasting alone is insufficient to
resolve coarse objective spacing. See [precision and reference contract](REFERENCE_CONVERGENCE_EXPORT.md).

An opt-in, protected convergence reference now survives canonical capped resumes.
It retains the original objective denominator without changing the tolerance,
native stopping comparator or the resumed line search's local objective. Context
and native parameters share one atomic checkpoint; following successors refuse
missing or conflicting context. Existing/default resumes remain unchanged.
Gradient and step-size reinitialization still prevent a claim of uninterrupted
trajectory identity. See [reference continuity](REFERENCE_CONVERGENCE_EXPORT.md).

An opt-in convergence-only export schedule retains atomic checkpoints across
capped +300 successors and invokes the unchanged full writer only after the
native tolerance message. Explicit resume output-policy changes are protected
and recorded; checkpoint-only block completion is separate from a final shape
delivery. See [contract and boundaries](REFERENCE_CONVERGENCE_EXPORT.md).

Preserved atlas handoffs now accept that opt-in compact schedule as well as the
default. Canonical successor regressions include saved-atlas initialization and
its review/basis gates; composed-adapter checks retain the cap-versus-tolerance
export distinction. This fixes a pre-launch compatibility rejection without
changing native optimization or existing run evidence.

Operational recovery guidance now distinguishes host-session teardown from a
native numerical stop. It records stopped-process and atomic-checkpoint checks,
an immutable successor with the original effective budget, and verified Windows
driver isolation without automatic error recovery. Ten existing recovery/resume
regressions passed; runtime/model settings and desktop binaries are unchanged.
See [launcher lifetime and recovery boundaries](REFERENCE_RUN_SESSION_LIFETIME.md).

v120 makes the desktop atlas worker reuse review's content-bound mesh checks and
its validated metadata during preparation. Fresh hashes, current quality gates,
exact config/cohort matching and staged-copy verification remain mandatory.
Actual per-mesh check progress and boundary cancellation replace the static
preflight message. 202 scoped regressions passed with one dependency skip; frozen
GUI/workers and the cache-reuse/rejection probe passed. See [scope](V120_ATLAS_PREFLIGHT.md).
The installer is verified; installation must wait for the active owner atlas.
Installed v119 is unchanged. Runtime3e4b5cc and test/observerb8d0cec are separately
recorded; see [delivery and fixture correction](V120_DELIVERY.md).

v119 fixes an uncancelled reference-worker stall before atlas preparation.
Windows command input now peeks the pipe and reads available bytes only, so an
idle cancellation listener does not block native numerical extension loading.
Fresh-interpreter and frozen checks keep stdin open through verification and
preflight, then prove safe failure without starting an engine. The Modern worker
shares the transport. Scientific settings and saved runs are unchanged. See
[scope and checks](V119_WORKER_STARTUP.md). Build01 is installed locally after a
complete dev118 backup and fresh idle checks. Frozen and installed uncancelled
startup, bundle/companion hashes, registry and GUI startup passed; tracked
research files are unchanged. See [delivery evidence](V119_DELIVERY.md).

v118 applies atlas execution's existing host-directory policy to PC Shooting.
WSL/container launchers already select their working directory explicitly and
now omit the redundant Windows `cwd`, which caused error 267 in deep saved-run
hierarchies. Native launchers retain their `cwd`; scientific inputs and immutable
publication are unchanged. See [scope and checks](V118_PC_SHOOTING_LAUNCH.md).
It also preserves compatible pilot fields as common-basis atlas initialization,
fits remaining specimens against that fixed basis and pauses after up to 10 joint
iterations for checkpoint-bound human review. Older pilots have an explicit
separate configuration upgrade. Existing atlas/PCA results are untouched. Full
QC adds non-mutating next-specimen navigation; original lines are orange and
reconstruction is blue in both pilot and atlas viewers. See
[handoff behavior, verification and limits](V118_PILOT_ATLAS_HANDOFF.md).
Build 01 is verified and installed locally as dev118 after a complete dev117
backup and fresh application/backend idle checks. Frozen GUI/workers, installed
files/companions, registry version and startup passed; tracked critical research
files remained unchanged. No owner run or Drive upload was started. See
[delivery evidence](V118_DELIVERY.md). Owner first-use and scientific acceptance
remain separate.

v117 fixes completed-result import for a verified export-only successor by using
its hash-bound original optimizer history, retaining the unchanged-state receipt
and distinguishing original-run duration from final export. Unknown duration
stays unknown. Full output verification is shared only within one open operation;
each reopening verifies again. See [contract and checks](V117_EXPORT_ONLY_RESULT_IMPORT.md).
The final build is installed locally as dev117, including the v116 features.
The normal full-cohort result-import check passed without additional optimization;
the recorded original tolerance stop and critical source files were retained.
Complete import still took about 14.5 minutes in the retained-cohort test.
See [build and installation evidence](V117_DELIVERY.md). Owner anatomical
acceptance and public-release gates remain separate.

The source-only saved-state final-export support tool recovers a verified stopped
atlas whose final output failed, without re-entering gradient ascent. It retains
the complete native trajectories in a separately protected successor. Fifty-one
scoped tests passed, and a native two-subject CPU test reproduced all nine final
VTKs byte-identically with unchanged state and source bytes. See
[contract and limits](REFERENCE_FINAL_EXPORT_RECOVERY.md). No desktop version bump,
installer rebuild or scientific acceptance is implied.

v116 adds a lightweight live objective plot to full-reference execution and an
explicit +300-iteration successor for a completed capped gradient-ascent run.
The action is available in the Run card, QC footer and after reopening results;
source checkpoints/results/QC
are preserved. Launch request 0.3 retains 0.2 reading, and worker progress uses
the actual protected effective successor limit. See [scope and checks](V116_LIVE_OPTIMIZER_AND_CONTINUATION.md).
Native synthetic continuation restored iteration 4 and stopped at 131 under a
304 limit, with unchanged source bytes. Owner/scientific acceptance remains open.
The corrected frozen GUI/workers and installer were verified; the separate v116
installation was deferred while the owner app/full atlas were active. These
features are now installed through v117. Historical build evidence remains in
[v116 delivery](V116_DELIVERY.md); current installation is in [v117 delivery](V117_DELIVERY.md).

v115 separates native optimizer checkpoints from complete mesh-trajectory output.
New preparations and immutable resume successors declare compact output scheduling
and protect the run-local adapter. Checkpoints replace atomically at the original
cadence; the unchanged final mesh export runs once with subject progress. Legacy
evidence and science settings are preserved. Actual reference-runtime synthetic
parameter arrays and final VTK hashes match the native schedule exactly; resume
restored the saved iteration. See [scope and limits](V115_COMPACT_REFERENCE_CHECKPOINTS.md).
Ninety-two scoped regressions, frozen packaging, full prior backup, fresh idle
checks and installed startup/file verification passed. Installed dev115 includes
the v114 desktop fix. Recorded owner run files remain unchanged; a verified
checkpoint can resume through a new compact-output successor. No private atlas
was started. See [local delivery](V115_DELIVERY.md). Native owner/scientific
acceptance remains open; Drive intentionally retains v98.

v114 removes repeated complete saved-pilot verification from GUI status updates
and native template-preview callbacks. Background status checks use an invalidated
UI cache; explicit pilot opening verifies again and supplies its snapshot to the
dialog. Project-switch/close callbacks cannot apply old results. Eighty-one scoped
regressions passed, with one dependency skip, plus read-only offscreen preview
profiling and Ruff. See [scope and limitations](V114_DESKTOP_RESPONSIVENESS.md).
Frozen packaging and installer verification passed; the v114 setup is ready.
Its standalone installation was deferred while the owner was working; this fix
is now installed as part of v115. See the historical [delivery state](V114_DELIVERY.md)
and current [v115 delivery](V115_DELIVERY.md). Native owner acceptance remains
open; no private fit or QC decision was performed. Drive retains v98.

v113 distinguishes the learned pilot seed from the original aligned cohort
template, retaining the same subjects through configuration review and atlas
preparation. Bound template/control hashes, original GPA evidence and cohort
counts are checked. Existing completed pilots need no rewrite or rerun; scientific
parameters and provisional warnings are unchanged. See
[scope](V113_PILOT_COHORT_HANDOFF.md). Sixty-four scoped regressions, frozen
packaging, full prior backup, fresh idle checks and installed startup/file
verification passed. See [delivery](V113_DELIVERY.md). Native owner/scientific
acceptance remains open; no atlas was started. Drive intentionally retains v98.

v112 fixes final-decision verification to restore atomic desktop preview-QC
records with their exact output binding. Existing completed studies reopen
unchanged. Completion runs in the background and hands parameters back to atlas
setup without a new fit or automatic atlas. Missing/changed review evidence stays
blocked; provisional warnings remain. See [scope](V112_PILOT_COMPLETION_HANDOFF.md).
Fifty scoped regressions, read-only completed-study verification, frozen packaging,
full backup, fresh idle checks and installed startup/file verification passed.
See [delivery](V112_DELIVERY.md). Native first-use/scientific acceptance remain open.

v111 separates native optimizer convergence, fixed-state integration and joint
anatomical QC. The default final check does not optimize; original failed receipts
keep their meaning. Explicit provisional completion of an approved, integration-
checked iteration-capped fit is disclosed throughout configuration/report/audit.
The full-cohort configuration restores the original project optimizer tolerance.
See [completion contract](V111_PILOT_COMPLETION.md). Frozen packaging, full prior backup, fresh idle checks, installation/startup
and installed-file/companion hashes passed. Saved pilot files are unchanged.
See [delivery evidence](V111_DELIVERY.md). Scientific and native owner acceptance
remain open; Drive distribution stays request-only.

v110 corrects the legacy declared Stage 4 queue verifier after an independent
qualification checkpoint is appended. Reopening, anatomical inspection and
resuming the existing declaration preserve all prior results and criteria.
Missing/reordered/extra candidates still fail verification. Viewer failures
replace stale preparation text. See [scope and checks](V110_SAVED_PILOT_COMPATIBILITY.md).
Frozen build, full prior backup, fresh idle checks, installation/startup and all
installed-file/companion checks passed; all recorded pilot files are unchanged.
See [delivery evidence](V110_DELIVERY.md). Native owner acceptance remains open.

v109 integrates specimen feedback, retained joint baselines, early Stage 2/3
screening, explicit blockers and reproducible audit export with a new final
qualification protocol. It continues one saved joint model with a tighter
optimizer criterion and separately shoots that immutable checkpoint on three
nested grids. Every specimen must pass; human anatomy approval is separate and
the new checkpoint needs its own review. Earlier trials and approvals are kept.
Clear progress and deduplicated attention notifications accompany the workflow.
See [method, acceptance and verification](PILOT_OVERHAUL_V109.md).
These are prospective engineering checks, not validated scientific thresholds
or a guarantee of optimal parameters. No private fit or QC decision was made.
Frozen packaging, full prior backup, fresh idle checks, installation/startup,
installed file/companion hashes and saved-pilot preservation passed; see
[delivery evidence](V109_DELIVERY.md). Drive intentionally retains v98.

v108 adds one explicit next-finer full-cohort comparison to a saved Stage 4,
preserving prior results and prospective numerical tolerances. It executes only
the added option and verifies its learned initialization and unchanged settings
on reopening. A nonconverged finer run cannot certify coarser stability. Human
anatomical QC stays separate. Earlier provisional choices remain disclosed;
later convergence does not prove a global optimum. See
[scope and checks](V108_FINER_TIMEPOINT_COMPARISON.md). Frozen packaging, full prior
backup, fresh idle checks, local installation/startup and all recorded saved pilot
files are verified; see [delivery evidence](V108_DELIVERY.md). Drive retains v98.
No private fit, stage selection or QC decision was performed.

v107 repairs retained-fit verification after several alternatives or continuation
attempts in one stage have been reviewed. The selected result's complete decision
history is validated separately; other reviews do not block it and withdrawal
still prevents reuse. Existing saved stages can use the unchanged keep action;
provisional warnings and strict Stage 4 checks persist. See
[scope and checks](V107_RETAINED_REVIEW_HISTORY.md). Frozen packaging, full backup,
fresh idle checks and installed startup/file verification are complete; all
recorded saved pilot files are unchanged. See [delivery evidence](V107_DELIVERY.md).
No private fit or stage selection was made. Drive intentionally retains v98.

v106 corrects the mandatory artifact count for cold frozen-singleton screening
and adds preparation-only retry for technical failures. Human decisions and
retained baselines remain bound; old failure evidence is preserved and verified.
See [behavior and verification scope](V106_SCREENING_RECOVERY.md). Verified build,
full backup, fresh idle checks and local installation/startup are complete. All
recorded saved pilot files remain unchanged; no private fit or retry was started.
See [separate delivery evidence](V106_DELIVERY.md). Drive intentionally retains v98.

v105 permits explicit provisional selection of a valid, whole-pilot visually
approved joint fit stopped only at the iteration limit in stages 1–3. Original
convergence evidence and automatic ranking remain unchanged. Exact retained
baselines carry the warning through stages 2/3; stage 4 remains strict. Reports
and exported provenance disclose earlier provisional decisions. See
[scope and synthetic checks](V105_PROVISIONAL_FIT_SELECTION.md).
Build, full prior-application backup, idle checks, safe installation and installed
startup/file verification are complete. Current saved pilot files remain unchanged.
See [separate delivery evidence](V105_DELIVERY.md). Runtime/build source remains
827b302; documentation commits do not require another build. Drive retains v98.

v104 offers persistent optional fixed-reference screening in stages 2/3: one or
two chosen specimens per option, a human decision before the next screen, then
only retained options in the joint comparison. Joint QC remains separate; the
approved baseline stays available. Stage 4 runs all timepoint options on the
complete pilot and records prospective engineering tolerances for the smallest
adequate next-finer comparison. Saved-series labels and reopening distinguish
individual approvals from current joint status. No private scientific run is
started. See [scope, compatibility and checks](V104_EARLY_PILOT_REVIEW.md).
Build, safe local installation and unchanged saved studies are verified; see
[separate delivery evidence](V104_DELIVERY.md). Prospective first-use, anatomical
acceptance and actual runtime savings remain open. Drive intentionally retains v98.

v103 retains exact approved joint fits across stages 2/3 and uses compatible
learned initialization for ordinary as well as adaptive transitions. Explicit
keep restores an already completed older comparison without refitting, modifying
old evidence or inventing QC. Stage 4 and full-cohort visual confirmation remain
required. See [scope and verification](V103_PILOT_TRANSITIONS.md). Build, safe
local installation and unchanged saved studies are verified; see
[separate delivery evidence](V103_DELIVERY.md). No private fit or parameter tuning
was started. Drive intentionally retains v98.

v102 releases the pilot controller on every terminal worker path, keeps errors
visible, and adds hash-bound Maybe / Plan B persistence, exact restoration and
fresh-review enforcement. Persisted specimen counts distinguish individual fits
from combined confirmation. Short alignment status and nearby PC-axis meshes
improve navigation; method labels explain the tangent approximation without
rewriting scientific evidence. See [scope and verification](V102_PILOT_WORKFLOW.md).
No private fit was started. Build and safe local installation passed; see
[separate delivery evidence](V102_DELIVERY.md). Saved approvals and fits remain
unchanged. Drive intentionally retains v98.

v101 retains approved individual fits while exhausted or rejected attempts enter
recorded broad-to-fine recovery using verified saved momentum fields. Explicit
saved-series selection avoids unintended resets. A separate denser common grid
starts with the difficult specimen and requires fresh approvals for the complete
pilot. No private fits are computed for this software update. See
[behavior, compatibility checks and limits](V101_PROGRESSIVE_SPECIMEN_FIT.md).
Build and safe local installation are verified; saved evidence remains unchanged.
See [separate runtime and delivery identities](V101_DELIVERY.md). Drive remains v98.


v100 removes the guided fit-search wall-clock limit and its minute selector.
Existing immutable studies and exhausted legacy budget files are accepted without
rewriting their evidence or resetting approved fits. Individual approval/rejection,
finite parameter alternatives, explicit cancellation, iteration limits and the
joint-confirmation requirements are unchanged. See [scope and compatibility checks](V100_NO_FIT_DEADLINE.md).
Build and safe local installation are verified; saved evidence and approvals
remain unchanged and reopen read-only. See [separate delivery identities](V100_DELIVERY.md).
Drive intentionally retains v98 under the request-only policy.


v99 contains native mesh filters in supervised hidden helper processes after a
reported Windows heap-corruption crash during individual-fit preparation.
Sequence children reuse exact parent working meshes and controls instead of
repeating reduction. Saved fitting evidence and scientific settings remain
unchanged. The precise native fault origin remains unproved; see
[containment, regression checks and limits](V99_MESH_FILTER_ISOLATION.md).
Build and local installation are verified; the saved rejected checkpoint was
reopened read-only after archiving its abandoned coordinator lock. See
[separate delivery identities and checks](V99_DELIVERY.md). Drive intentionally
retains v98 under the explicit-request policy. No private parameter-tuning or
new scientific run is started by this fix.

v98 replaces the guided first-stage grid with an explicit time-bounded **Find fit**
action: one attempt, then a visual checkpoint. Rejection tries the next parameters
for the same animal; approval starts the next specimen. A common deformation
basis is retained, with separate matching-weight trials for initialization.
All recorded individual
approvals precede a new shared-template original-target confirmation.
Scientific working targets remain distinct from display proxies; ranking measures
the worst specimen against original triangles. Human anatomy approval remains
required. See [implementation and verification](V98_FIT_SEARCH.md). Packaging,
installation and complete Drive distribution are verified separately; see
[delivery evidence](V98_DELIVERY.md). v97 remains recoverable.
Independent fields initialize the joint run; its results still
need new convergence evidence and whole-pilot visual approval.

v97 addresses slow and blocked pilot QC, overly strong numerical presentation,
and the loss of promising iteration-limited fits. Preview-based bulk approval,
completed-option inspection during calculation, source-bound display caches and
one-option warm continuation are implemented. Recorded rejection/acceptance now
affects automatic search centers; extra search is off by default. See
[behavior, verification and scientific limits](V97_PILOT_REVIEW.md). Built,
installed and Drive-distributed v97 are separately verified; see
[delivery evidence](V97_DELIVERY.md). A complete v96 backup/package remain recoverable.

v96 adds a bounded adaptive pilot search with compatible learned-state reuse,
per-specimen regression protection, persistent budgets and explicit stop reasons.
See [behavior and verification](V96_ADAPTIVE_PILOT.md). The v96 build, local
installation and complete Drive distribution are verified. A complete v95
installation backup and its Drive package remain recoverable. See the separate
[v96 delivery identities and checks](V96_DELIVERY.md). No new private scientific
run was started by the implementation.

v95 persists content-bound mesh inspections and recorded GPA review state in the
project folder. Explicit history loading verifies saved state without starting
missing computations; existing projects can resume their published alignment.
See [v95 behavior, migration and tests](V95_PROJECT_CHECKPOINTS.md). Build,
installation and complete Drive distribution are verified; see
[v95 delivery evidence](V95_DELIVERY.md).

v94 makes geometric pilot ranking fit-first and requires recorded acceptance of
every specimen before stage advancement. Local bounded refinement preserves old
runs and the complete cohort. See [v94 scope and limits](V94_SURFACE_FIT.md).
v94 was delivered before this checkpoint update. Its separate historical
verification remains in [v94 delivery evidence](V94_DELIVERY.md).

## Verified software baseline

v93 source starts with empty paths and offers **Load last project paths**.
**Run deep mesh validation** is the only preflight trigger; input/focus changes,
errors and stale results never restart it. Landmark CSV compatibility is checked
before mesh topology. All 178 scoped tests passed; 46 affected tests passed again
after final layout review. Ruff and synthetic visual inspection passed. Build,
installation and complete Drive distribution are verified. See
[v93 workflow and acceptance limits](V93_INPUT_VALIDATION.md).

v92 fixes a v91 appearance regression: the independent pilot explicitly
receives the existing main-window stylesheet, restoring the former fonts, cards
and green buttons without restoring modal ownership. Nine focused regressions,
Ruff, synthetic visual inspection and frozen-build checks passed. See
[v92 delivery and installation verification](V92_DELIVERY.md).

v91 source adds hidden PC-shooting launch, an independent minimizable pilot
window, contextual cost labels and persistent anatomy-first pilot decisions.
See [implementation and acceptance limits](V91_PILOT_REVIEW.md) and
[verified build and distribution](V91_DELIVERY.md).

The latest packaged, installed and Drive-distributed application is **v97 /
0.0.0.dev97**, built from `8350fc73489a143b124f4f0e605fc59b7c59dc83`.
110 scoped regressions, Ruff, synthetic UI and frozen packaging checks passed.
After confirmed closure, fresh idle checks and a verified 2,688-file v96 backup
preceded installation. Registry, startup and 2,679 bundle files passed; 3,630
checked study files remained unchanged. All six Drive files and both downloaded
installer reconstructions passed before updating the stable current README;
its authenticated/anonymous downloads and unchanged sharing were verified.
No private scientific fit or atlas was started. See [v97 delivery](V97_DELIVERY.md).

The historical v96 packaged, installed and distributed application was **v96 /
0.0.0.dev96**, built from `5a069968d5f8adee639ad60f347a9f6e4767b2fe`. Installation
on 2026-09-29 followed the owner's closure confirmation, fresh idle checks and
a complete 2,688-file v95 backup. Registry version, all 2,679 installed bundle
files and startup smoke passed; 2,101 checked completed-study files remained
unchanged. All six Drive package files and both installer reconstructions were
verified before the stable current README was updated. Stable IDs and sharing
remain unchanged; v95 remains recoverable. No private scientific run was started.
Later documentation commits do not change the runtime identity.
See [v96 delivery evidence](V96_DELIVERY.md).

For v91, 174 targeted regressions passed; after generalizing the dataset-specific
feature checks, all 49 affected study/dialog/lifecycle tests passed again.
Focused Ruff, layout, native minimize/restore with simulated progress, frozen
GUI/worker and build integrity checks passed. Actual cross-application foreground
acceptance remains open; no automatic anatomy detector is claimed. Broader legacy
desktop-test failures are disclosed in the implementation note.

- v90 adds searchable mesh selection with Add/Remove in pilot design. Required
  subjects occupy slots within the selected total; the remaining slots retain
  automatic coverage. Manual inclusion does not label a subject as a biological
  outlier. Optional CSV coverage is deduplicated, provenance is hash-bound and
  canonical input conversion/study reopening retain the selection.
- v89 adds normalized surface-shape coverage and a separate, bounded QC-concern
  recalibration route. Recorded concerns remain required; this is adaptive
  calibration with visual gates, not independent validation. A changed final
  configuration requires its own full-cohort atlas and QC, not replacement of
  individual old results.
- v88 fixes queued atlas-to-QC result handoff and exposes preparation progress.
  v87 fixes AFK/outward-search startup and visible failure handling. v86 addresses
  near-zero agreement-metric roundoff without relaxing hashes or changing scores.
- Earlier work includes opt-in AFK, display-only proxies, reduced-view landmark
  placement, synchronized mesh/landmark frames, natural rotation, overall
  Validation Lab progress, reference-engine defaults and shape-space reports.

For v90, 185 targeted tests and Ruff passed; synthetic GUI layout was inspected.
Frozen worker/startup and installer checks passed; 2,679 installed bundle files
were verified. This is not a fresh full-suite or native multiplatform acceptance
claim. No scientific run or anatomical approval was performed by the update.

## Completion policy

Follow the root `AGENTS.md`: each completed change includes a scoped GitHub push,
a verified English Project log entry, and installer distribution only on explicit
owner request. Track source, installed and distributed versions independently.
Documentation-only work does not create a new application version. Private-alpha
Drive distribution is not a GitHub Release, manuscript submission or authorization
to expose research data. Do not change existing sharing permissions implicitly.

The recorded v71 distribution lag was closed on 2026-09-25 using the unchanged
tested v90 installer. The complete four-part package, reconstruction and downloads
were verified before switching the existing current-README link; v71 remains
recoverable. See [v90 distribution evidence](V90_DRIVE_DELIVERY.md).

## Next work, in priority order

1. Finish the already verified v120 local delivery only when the owner's app and
   scientific backends are idle: verify the installer, make a complete dev119
   backup, install and verify files/startup without stopping an owner job. No
   identical rebuild or renewed installation permission is needed. Source,
   installed runtime and Drive distribution remain separate; v98 distribution
   is already complete and later installer uploads require an explicit request.
2. Implement the new roadmap request for a three-minute engine-activity reminder,
   keeping real progress and important events immediate. Keep this display
   cadence separate from worker supervision, cancellation and resource sampling.
   Also retain the open completed-pilot reopen/refine action; no implementation is
   claimed for either item. Do not replay old version-specific backlog entries
   without checking their later implementation/delivery records.
3. Continue the remaining usability/performance acceptance: concise main screens,
   immediate busy/error feedback, full completed-run loading time/peak memory and
   representative large-mesh viewer interaction. Do not weaken integrity checks.
4. Consolidate the four existing manuscript applications and independent review;
   reconcile historical linear-PCA and later same-atlas comparison evidence.
   Additional private development datasets are not automatically publishable case
   studies. No blanket rerun of existing atlases is required.
5. Close preprint acceptance gates with a public/synthetic end-to-end example,
   independent first-use and mathematical review, accurate claims, licensing and
   provenance. Then request the separate release/submission decisions.

Authoritative worklists and evidence:

- [Preprint readiness](PREPRINT_READINESS.md)
- [Roadmap](../ROADMAP.md)
- [Next-version scope](NEXT_VERSION_PLAN.md)
- [Manuscript outline](MANUSCRIPT_OUTLINE.md)
- [Annotated references](MANUSCRIPT_REFERENCES.md)
- [Parameter calibration](PARAMETER_CALIBRATION.md)
- [Build history](BUILD_HISTORY.md)
- [Release checklist](RELEASE_CHECKLIST.md)
- [Platform qualification](PLATFORM_COMPATIBILITY.md)

Roadmap checkboxes mix implemented substeps with still-open acceptance gates.
Read the evidence under each item; neither an old unchecked parent nor a passing
source test is enough to declare a feature unimplemented or fully qualified.

## Longer-term work (not all preprint prerequisites)

Native macOS/Linux distribution qualification, NVIDIA GPU qualification, actual
HPC/Apptainer deployment, Modern/reference numerical and performance comparison,
prospective pilot-selection and multiresolution sensitivity, calibrated runtime
and memory guidance, external usability and archived release/DOI work remain
evidence-gated. Do not equate hosted/offscreen CI with native interactive support,
or storage on a NAS/LSDF with remote computing.

## Starting a new task

Read the owner's latest private handoff, inspect current source/remote state,
then check only the live status needed for the next requested action. Historical
PIDs, elapsed-time estimates, old monitor messages and past installation approvals
are not current execution state. Do not restart jobs, reapprove QC or replay
finished build work just because it appears in an earlier transcript.

The October continuation handoff consolidates the v90-v120 development sequence,
current delivery boundaries, owner preferences, private evidence locations and
methodological caveats in the owner's private artifact workspace. It supersedes
historical runtime/process snapshots. Handoff preparation is documentation only:
it neither installs v120 nor launches, cancels or approves a scientific run.
