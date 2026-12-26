# Bounded adaptive correction

## Continue from the first review in dev293

When the first trial pauses, **Inspect fit** shows the original area count,
the starting test for the next trial and its iteration cap. **Continue with
the same areas** starts the next comparison directly. Later trials can
follow automatically within the remaining search budget. The displayed
fit stays available. This action records no rating or approval.

Use **Edit areas** to revise the marks. A changed set of areas belongs to
a separate correction. If you have unsaved edits, you can return to them
before deciding whether to discard them and use the original areas.
**Suitable fit** remains a separate decision about the displayed result.
Closing the review or pressing Escape leaves the search paused.
The pilot window also retains **Continue adaptive search**.

## Edited areas at the first review in dev291

The original areas define every comparison in a search. A later review may
include marks on triangles that only exist on the refined reconstruction.
If the starting fit cannot represent those marks, **Continue adaptive search**
uses the original areas and remaining budget. The pilot checks the saved
review and search history again when starting. Reopening alone starts no work.

The later review keeps its own marks. To prepare a separate correction on
the starting fit, choose **Review marks on the selected starting fit** and
check each area that needs placing again.

## Review after repeated check failures in dev284

New width searches record a review rule in their contracts. Three completed
comparisons must start from the same retained field in the same round, with
the same iteration allowance. They must test three distinct settings across
at least two movement widths. If the retained field has not improved and
at least two comparisons encounter the same specific quality problem, the
pilot returns the retained fit for inspection. Whole-surface P95 or P99
regressions count only where the contract requires those safeguards.

An interrupted or incomplete trial cannot supply this evidence. A general
failure label alone is insufficient. Repeating an unchanged search can
show the existing repeat warning. This rule makes no anatomical judgement
and leaves previously prepared searches unchanged.

## Review after cancelling the first correction in dev282

Wait for the pilot to confirm cancellation. **Review saved fit** opens
the original and the completed starting fit. If the anatomy is suitable,
choose **Suitable fit** followed by **Use approved Test …** to prepare the
next step. This choice leaves the partial preview out of the review and
starts no computation. Surface warnings and common-model checks still apply.

The pilot verifies the stopped worker event, attempt, first reservation,
latest link, specimen and saved field. It keeps the reservation with the
stopped correction. A running attempt, pending checks, inconsistent evidence
or an unconfirmed stop cannot expose this shortcut. Later comparisons retain
their existing route to the previous completed stage.

## Review before running a correction in dev281

**Review saved fit** opens the preceding fit when it supplied the exact
starting field for a newly prepared correction. Check the original and the
reconstruction together. **Suitable fit** records a visual decision for
that earlier test. **Use approved Test …** then prepares the next pilot
step without spending correction iterations. **Needs improvement** keeps
the prepared correction available. The review leaves its areas unchanged.

The pilot verifies the source, specimen, result, forward link and unused
ledger before accepting this route. An attempted or reserved correction
cannot use it. Preparing a successor holds the execution lease and leaves
the unrun test in history. Numerical warnings remain visible and the
common model still requires its own checks.

## Desktop review in dev280

The desktop pilot waits after the first completed correction and its checks
if another comparison is available. The same rule applies when the first
stage begins with a short comparison or finishes through resumed checks.
Closing and reopening keeps this review point. The pilot neither prepares
the next child nor reserves iterations for it while waiting.

**Suitable fit** records a visual decision and ends the offer to continue
the search. **Continue adaptive search** explicitly starts the remaining
comparisons under the original policy, budget and optional deadline. Further
stages can run consecutively. A changed review, ledger or successor
invalidates the pending request. Batch execution keeps its serial behavior.

If a later comparison stopped before it could be checked, **Review completed
fit** can reopen the immediately preceding verified result. Its visual review
uses the original fit's separate journal. A further explicit choice prepares
the next step from an approved fit. The stopped child, numerical warnings
and iteration accounting are preserved. No visual decision overrides
numerical selection or approves the common model.

For display only, when native decimation exceeds the face budget, the
viewer rebuilds a bounded preview from the verified source by clustering.
This can merge nearby thin features. Full detail remains optional. Neither
the optimizer nor the surface checks use the preview.

## Resuming regional checks in dev279

**Resume checks on saved fit** keeps the fitted field. The pilot can now reuse
completed fixed-field evaluations and contact measurements when verifying
the same candidate again. This includes the contact check already performed
on the final refinement grid. Each attempt writes separate evidence and
recomputes the quality decision. No reuse grants anatomical approval.

Receipts live in the local user cache. They bind the build, worker, study,
candidate and native result. Fixed-field reuse also checks the integration
grid, ordered input, field chain, protected files and endpoint bytes. MeshLab
face indices require identical ordered coordinates and connectivity. A missing
or invalid receipt causes fresh measurement. Earlier versions did not write
these receipts, so the first check after upgrading still needs to run.

Large before/after meshes use separate supervised filters. Two filters can
run concurrently if the pair fits the existing 64 MiB input budget. Larger
pairs run in sequence. Each filter has a 300-second watchdog through 500,000
faces, scaling with face count up to 600 seconds. The pilot's cancellation,
optional overall deadline, optimizer budget and numerical criteria still apply.

## Choosing correction areas in dev278

After choosing Current or Varifold in the paired review, the same saved fit
offers **Automatic** and **Interactive**. These options also appear after
**Needs improvement** on eligible unmarked individual fits. Automatic
prepares detection. Interactive opens the marking editor once the selected
preview has settled. Closing the editor without saving preserves the
previous review. Choosing a method alone does not rate any fit.

The progress line reports the number of detected areas for Automatic.
Letters refer to interactive marks. Expand **Correction details** for
the objective, settings and per-area measurements. An active search
keeps its original area source and budget. Existing marks, pending reviews,
recovery, common-model checks and explicit input concerns keep their own
actions. An extension keeps the existing settings and regions.

**Show detected areas** displays the saved search brushes in the live
preview and in the individual fit review. The numbered outlines are
projections of the original 3D search spheres. Rotate to check their depth.
These are locations inspected by the search, not measurements of remaining
error or anatomical correspondences. The overlay requires the matching
source mesh and region digest. Live frames also require a matching regional
plan. Turning it off leaves feedback, fitting and approval unchanged.

**Better** is a comparison rating. In dev278, **Use this fit and prepare correction**
selects that exact inspected field for further work despite any displayed
quality warnings. It records **Needs improvement**. The pilot rechecks the
field, red areas and eligibility before preparing the standard protected
correction. This can switch from a local objective to fitting the whole
surface as well. **Run** remains separate. Saving feedback alone leaves
an unresolved quality conflict available for explicit starting-fit choice.

## Matched area selection

From dev289, the primary action after saving eligible red brushes is
**Prepare interactive correction**. Check **Interactive · local fit** before
starting. The standard alternative includes the whole surface. A local
comparison no longer offers the shortcut to prepare a standard correction
after a **Better** rating.

**Continue adaptive search** keeps the saved objective, marks and remaining
budget. The search can retain an earlier test when the latest result failed
checks. A new protected correction from a compatible refined high-precision
fit keeps the previous deformation and starts a residual at zero. If the
field or measurements are incompatible, the pilot withholds that option.

In a restored study, the editor can offer saved red brush locations on an
identical original mesh. Choose **Reuse saved areas**, inspect the locations
and save them to use them. Cancel discards the draft. The draft carries
centres and radii, never a previous reconstruction's face IDs or approval.
Preparation binds each area to the current reconstruction. Existing marks
and explicit clear decisions take precedence.

For a comparison, use the same inspected ordinary Varifold fit on CUDA
with KeOps in separate study branches. Check the template, target, control
grid, starting deformation, model settings and budget before comparing.
Choose **Needs improvement** in each review.

* With no marks, choose **Automatic**.
* Choose **Interactive**, save red surface brushes and choose **Prepare
  interactive correction**. Use the same time
  settings in both branches. The standard protected correction remains
  available separately and includes the whole-surface fitting term.

Confirm the stated area source and local objective before choosing **Run**.
Both matched options fit the selected patches on a fixed starting
deformation, regularize movement and protect the surroundings. Both begin
with up to 40 iterations on the existing grid within 600 total iterations.
Both use the same adaptive control, width and weight search. A rise in
either whole-surface P95 or P99 relative to the starting fit prevents
automatic selection. The full numerical checks and anatomical review apply.

The matched path uses the location and radius of each red brush. It
binds reconstruction faces at their centres in the same frame used by
automatic detection and uses the same detail objective. Saved edits keep
their original identity. Preparation checks existing material bindings and
requires support on both surfaces. A box, green constraint, positional
guide or unresolved input issue cannot silently become a matched brush.
If the option is unavailable or detection fails, record that outcome.
Recheck the objective after editing a stopped search.

The shared policy does not guarantee equal trial counts or identical
anatomical targets. For evaluation, use the same independently specified
regions on both original surfaces and report whole-shape outcomes, effort
and failed attempts. Synthetic tests verify equal proposals and saved
search settings for the same regions. Anatomical accuracy requires
separate evaluation.

## Local residual in dev273

For a new automatic single-specimen Varifold correction on the guarded
Float64 CUDA/KeOps path, the first trial fixes the saved deformation,
starts an additional field at zero on the existing control grid and fits
the detected patches while protecting the surrounding shape. The local
objective includes regularization and omits the whole-surface Varifold
term during optimization. Its values cannot be compared directly to those
of a whole-surface fit. The matched control replaces the initial warm trial
within the same 600-iteration budget. Subsequent comparisons can vary control
density, movement width and patch weights according to the measured response.

The full reconstruction and the original surface remain available for
independent evaluation. For P95 and P99 separately, take the larger of the
two whole-surface measurements. Neither may exceed the corresponding value
on the starting field for automatic selection. The regional, protection and
numerical checks also apply. A failed trial stays available for inspection.
Only the reviewer can approve anatomy. Export and full checks can still take
minutes after the optimizer stops. Manual marks, other runtimes and saved
actions retain their declared fitting method.

## Automatic area selection in dev272

Choose **Needs improvement** on a completed individual fit without drawing
marks, or choose **Use Current** or **Use Varifold** after inspecting both
previews. **Prepare automatic correction** becomes the primary action when
the selected field supports protected adaptive fitting. The pilot still
requires an explicit choice between unresolved alternatives. Manual marks,
deliberately cleared areas, alignment or topology concerns, and unresolved
quality checks keep their own review paths. The original study and existing
search budgets are unchanged.

Preparation rechecks both review journals and the selected field. It samples
each full triangle surface twice with fixed seeds, using 12,288 points
stratified by area per draw. Each point is measured against the opposite
triangle surface. In each direction the detector considers the largest
distances above the 90th percentile, a median-based floor and the protection
tolerance. At least six high-error samples per repeat and connected support
on multiple faces must persist near a proposed centre. The pilot ranks
patches by the smaller of the two median high errors. It keeps up to three
non-overlapping patches with support on both meshes and records their
original coordinates and reconstructed face identities.

The prepared search binds those regions and their origin to the saved
field. All candidates use the same areas and separate bidirectional P95
measurements, including checks on the surrounding surface. Automatic areas
identify geometric discrepancies. They do not establish anatomical
correspondence. Inspect the result, especially small projections and gaps.
If no supported area can be isolated, the pilot offers manual marking.
Changing areas on an interrupted search starts a separate action and drops
the previous automatic designation.

**Run** starts the native fit with up to 40 initial iterations and a shared
limit of 600 across stages. The time limit is optional. Full-resolution
double-precision tests can be much slower than the initial screen. Each
line search may evaluate the full surfaces several times. Choosing a method,
detecting areas and finishing numerical checks never grant anatomical approval.

## First marked correction in dev271

For a first same-method protected correction, an inspected ordinary
GradientAscent export can seed a new adaptive search. This includes a single
problem area or a mixture of original and reconstruction marks. Before
offering the search, the pilot checks for a successful result, the inventory
and a normal stop in the native log. Protected marks must still refer to the
selected fit. Preparation rechecks the stop, frozen template and ordered controls, source
binding and material frame. It remeasures both surface directions for every
problem area. The export remains a reference with no native acceptance claim.

These new searches use blocks of up to 40 iterations on the selected field
within the shared 600-iteration ceiling. The existing policy compares controls,
movement width and weights against a matched reference. Each problem area
keeps its own measurements. Fixed regions, surrounding surfaces and numerical
checks still constrain selection. An incompatible material frame or a missing
measurement direction keeps the existing protected single-test route.

For a cancelled first single test, the pilot checks the terminal cancellation,
absence of pending checks and the exact inspected source and marks again
before preparing a separate search. Partial output is never a seed. Retrying
the original single test remains a separate choice. Preparation starts no
optimizer and records no anatomical approval.

## CUDA execution

New iterative Varifold corrections on CUDA with KeOps seal the
`fused-varifold-f64-v1` execution profile at preparation. The search ledger,
candidate configuration and worker policy must agree. Each prepared attempt
includes the run-local implementation. Its receipt is checked before field
reuse. Continuations and extensions retain the exact parent profile, including
its absence in historical actions. After cancelling an older search, inspect
the retained fit and prepare a new correction to use the new path.
See [performance checks](REFERENCE_FIT_PERFORMANCE.md#adaptive-cuda-varifold).

## Agreed behavior

An eligible single-form correction can prepare one adaptive action with a shared
allowance of at most 600 native optimizer iterations. The preparation records the
exact selected field, template, ordered control basis, red/fixed surface marks,
physical attachment/protection objective and evaluation protocol. It does not
rewrite a prepared legacy trial. Landmark guides and unsupported native scopes
keep their existing explicit workflow.

For two or more red original-surface marks, each target patch has an independent
varifold attachment in one deformation. Source patches use the fit surface
inside the brush or nearby free material when the brush misses the fit.
Disjoint targets use distinct source faces. The adaptive pilot measures each
pair in both directions on the evaluated surface. Its largest repeated P95
distance determines that mark's error. This geometric assignment needs visual
review. Older contracts and other marking modes retain their recorded protocol.

The pilot also compares the bound warm-start mesh to the verified saved material
frame. On a finer nested frame the multi-mark action keeps the complete
selected deformation as a prefix and fits a zero-initialized residual. Its
first stage preserves the starting control basis and movement width. Compatible
reviewed frozen-template gradient-ascent exports can seed a newly guarded
action. New stages use the guarded native optimizer.

The first stage continues the selected field for at most 100 updates.
For actions prepared before dev262, if a red
region stalls, three short, controlled residual tests compare the original
basis, a nested basis with additional controls, and that same nested basis with
a narrower movement kernel. The attachment objective stays fixed. All three
tests start from the same retained field; new residual coefficients start at
zero. An improving feasible field can continue in bounded blocks. Stalling alone
does not establish that control-point count caused a poor fit.

### Local controls and progress in saved actions

In dev259 and dev260, actions sealed the `wide-local-v1` profile. The reference
comparison reuses the exact ordered control points. Automatic material
coverage cannot add or reorder points in a declared comparison. The second
test fills unoccupied grid cells at every unresolved mark on the source
and target surfaces. Initial spacing is one fifth of the movement width.
The grid can be finer for occupied patches or coarser to stay within 2,000
total controls. If no complete grid fits, preparation stops. The third test
reuses the second grid and halves the incoming movement width. Older actions
without this profile keep their original decision and kernel rules.

A plateau requires either all three tests from the same field or two
successive continuation blocks after the comparison, with the first result
used to start the second. Each counted stage must have accepted updates,
pass numerical and preservation checks and have no quality warnings. For
each unresolved mark the worst repeated bidirectional P95 must stay within
2% of its own starting value per stage. Crossing a target or a larger change
in either direction rules out that diagnosis. The percentage is relative
to the starting distance. It is separate from atlas stopping criteria.

The pilot recommends inspecting the retained fit and moving on if its anatomy
is suitable. Failed preparation, exhausted effort and checks that rule out a
fit have their own reasons. The display reports missing comparisons and lets
the researcher choose a retained fit without approving a later failed attempt.
These comparisons cannot establish a global optimum or anatomical adequacy.

### Matched surface comparisons from dev261

Actions prepared in dev261 record `stable-local-v2`. A later check can refine the surface
used to measure an error. Previously that refinement could also change the
mesh supplied to the next optimization. The starting comparison now defines
the original grid, the retained and automatic positions, the marked patches
and their weights for all three tests. Preparation and verification check
the common material and objective against that comparison. The denser test
changes the control basis. The last test uses that same basis at half the
movement width. Independent surface checks may still refine their own grids.

These protected fits use double precision from the initial reading of each
triangle through the evaluation of moving surfaces. A genuine collapse
stops evaluation before normalizing the triangle. No face is discarded to
make a fit pass. The optimizer uses a fixed coordinate scale based on the
actual control locations and kernel widths. See
[regional coordinates](PILOT_REGIONAL_COORDINATES.md). A higher-precision
individual fit needs a separate transfer check for the shared model.

Existing plans keep their recorded profiles. When a previous wide comparison
stopped with a nonfinite objective or gradient, the pilot can offer a new
correction from the verified original starting field and marks. This requires
the failed comparison to remain current with that same retained field.
Preparation rechecks the old failure and reservation. It creates a separate
action and requires a separate Run decision. It does not import failed
coefficients, spend the old reservation again or approve a fit. A failure
under the new profile does not offer a repeat of that same correction.

### Adaptive search from dev262

Actions prepared in dev262 seal `local-search-v3`. If targets remain unmet after the initial
block and the evidence permits a comparison, the pilot prepares up to six
trials of at most 40 updates each. They all start from the same retained field
with a zero residual. The search stops early on reaching all red targets or
if a required input, numerical result or verification is unavailable.

1. Compare the original basis, the denser local basis and the dense basis at
   half the original movement width. The starting frame is common to all arms.
2. Test an additional movement width on the best qualified grid. A winning
   half-width trial prompts a quarter-width trial. A winning dense full-width
   trial prompts a three-quarter-width trial. On the original grid, use 1.25
   times the width if the qualified dense pair favours full width, otherwise
   use three quarters.
3. Keep the chosen grid and width. Double the weight on all red surface terms.
   If this improves on both the equivalent unweighted fit and the common
   starting field with all checks passed, test four times the original weight.
   Otherwise test half the original weight. If no eligible setting improved
   the start, the original grid and width remain the reference.

The multiplier divides each red term's noise scale by its square root, after
area normalization. The objective changes and is recorded with each child.
Likelihoods across these trials cannot rank the fits. Compare the worst
bidirectional repeated P95 distance per mark, normalized by that mark's
original target. Minimize the maximum ratio, breaking ties by the sum.
To replace the common start a trial must have an accepted update, pass all
checks, improve at least one red area and worsen none relative to that start.
The protection limits, unmarked surface checks and evaluation protocol stay
unchanged. An eligible winner continues using the same weighted objective.
Plateau reporting requires all six matched trials or two consecutive
continuations with the evidence described above. No automatic approval follows.

Every stage, including a discarded test, consumes the same action allowance.
With all blocks at their caps, 100 initial updates plus 240 comparison updates
leave 260 of the 600 for continuation. **Limit correction time** is optional
and off by default. If selected, 1 to 10,080 whole minutes cover preparation,
fixed-field evaluation, fitting and checks from the start of preparation.
Earlier actions retain their original two-hour deadline. An explicit +300
continuation inherits the parent's duration choice. Cancellation and numerical
stops always remain available.
A hash-chained durable ledger reserves work before native dispatch. An unresolved
failed stage retains its reservation. Reopening, cancellation or a process failure
does not grant a fresh allowance or authorize a silent rerun. Line-search
evaluations and elapsed time remain separate from optimizer iteration counts.

New bounded candidate configurations also declare isolation of compiler-helper
Python processes. After installing its protected hooks, the parent removes the
run-local `PYTHONPATH` environment value. Its current import paths and hooks stay
loaded, while a later compiler query cannot initialize that active run again.
The declaration has an exact schema value. Unknown or mis-scoped declarations
fail closed. Without it, legacy startup assets render byte for byte as before.
Derived fixed-field evaluations clear the declaration on a configuration copy.

### Iterative search from dev263

Corrections from dev263 through dev267 record `iterative-local-v4`. Preparation records whether the
red areas have individual surface terms. On a joint surface, each weight uses
the original mark index, even when protected marks occur between red marks.
Each multiplier (½, 1, 2 or 4) applies to that term's original area-normalized
weight. A combined surface with a single term uses a common multiplier.
Green, surrounding and whole-shape checks keep their original definitions.

For eligible marks on a reconstruction, preparation uses each mark's
original material selection and corresponding target support. The unions
must reproduce the original coverage. Target areas normalize the separate
terms and the tightest focus noise scale sets the protected optimizer
coordinates regardless of mark order. All terms still drive one deformation.
Overlapping patches may contribute to more than one term. Splitting a
combined varifold changes its cross terms even at unit weights. Compare
surface distances across settings, never raw objective values. The checks
still use the saved reconstruction material and the original evaluation
protocol. Guided moves and earlier prepared actions keep their own rules.

After up to 100 initial updates, each round measures a reference fit and
compares alternatives from that same field. Each comparison allows up to 40
updates. The first round tests extra controls and a narrower movement kernel
when the initial basis has fewer than 1,900 controls. At or above that threshold
the search uses the existing grid to avoid exhausting the 2,000-control
allowance. A winning width can lead to a narrower test. If that overshoots,
the pilot can test an intermediate width. The width stays between one
quarter and 1.25 times the original width.

The pilot gives priority to areas that still miss their target and have
improved by at most 2%. It can raise or lower the weight for one such
area, compare the same weighting on another grid, or recenter the search
on a partially improved fit. Each new comparison must pass the same checks
and improve at least one red area without worsening any relative to the
round's reference field. The worst target-relative bidirectional P95 decides
between qualified alternatives, followed by the sum of those ratios.
A new round uses the verified winner as its reference, preserving its
deformation, control basis and weight for each mark.

The pilot can continue the winner in blocks of up to 60 updates. If progress
slows on even one unresolved mark or a completed comparison fails protection
checks, the last qualified field remains available. A stalled continuation
can trigger another search round. Missing evidence and invalid numerical
results stop the action for review. Each round permits up to ten distinct
comparisons. Up to four rounds share the same 600 updates. These additional
bounds also cover unusually short native stops. Ten qualified comparisons
with changes within 2% at every unresolved mark support a plateau message.
Running out of alternatives, budget or time alone does not establish a
plateau. A separate +300 continuation, when available, retains the objective
and weights of the selected fit. The user still reviews anatomy.

### Reading marked patch distances

For joint surface corrections, **Retained fit by area** reports Patch P95.
It compares the same material faces at each endpoint with the marked target
faces. If a tip was missing at the start, the pilot can infer a source patch
by growing it across adjacent faces. After deformation that patch can extend
past the target mark even when the complete surfaces coincide. The reverse
distance can then remain above target. Inspect the patch boundary and the
whole fit before interpreting the residual as a protrusion. This distinction
does not change the measured distances, selection rules or review requirement.

### Movement width coverage in dev270

New corrections record `width-local-v7`. The previous policy could stop after
six flat comparisons that only used full and half width. On some synthetic
surfaces a narrower kernel moved nearby features more independently.

After at least two distinct, qualified comparisons in the same round, if
every unresolved area has changed by at most the recorded threshold in
every trial, the pilot prioritizes missing width comparisons. A first round
with added controls checks the standard three settings first. Matched trials
have equal iteration limits. A native tolerance stop can use fewer updates.
The pilot uses the
round's starting field and weights on the nested control grid when present,
otherwise on the starting grid. It tries half width and then the smallest
allowed narrower width. The first round can reach one quarter of the
original width. After recentering, the factor must still lie on the existing
eighth-step grid and the resulting width must stay within the original bounds.

The pilot tests remaining individual weights before repeating a flat weight
contrast on another grid. The usual plateau conditions still apply, including
at least six qualified comparisons. Missing width coverage prevents a plateau
claim. A short remaining budget can end the search without that claim.
Every comparison needs its full allowance to start. The action still has
at most 600 updates, ten comparisons per round and four rounds. Each trial
gets independent checks and a new residual. The existing ranking, protection
limits and explicit anatomical review still apply.

This is a search rule, not evidence that smaller widths fit every structure
better. Saved actions, including separate continuations, use their recorded
profile. The tests cover ledger replay, budget boundaries, dense grids,
weight coverage, rejected fits, cancellation and synthetic surface contrasts.

### Matched trial history in dev269

Actions prepared in dev269 record `history-local-v6`. The v5 budget, stopping rules,
protection checks, target distances and review requirements still apply.
Older actions and their extensions use the policy recorded at preparation.

A weight probe that worsens an unresolved area beyond the improvement
threshold without helping another area can prompt a probe in the opposite
direction. This shortcut only applies after a movement width probe. It leaves
room for the first width comparison on an already dense control grid.
After a new baseline, history can redirect a proposed repeat of
a measured loss. The evidence must come from qualified pairs in this action
with identical starting fields within each pair, equal iteration allowances
and equal accepted effort. The physical grid and all settings except one
width or weight change must match. Conflicting directions or a trade-off
prevent the history hint. A past improvement alone does not justify another
step in that direction.

Every proposed setting still needs a fresh fit and its own checks. No
distances or optimizer state are transplanted across rounds. Synthetic
search comparisons include ties and regressions. They do not establish
a better anatomical fit or a globally optimal setting.

### Response to local errors from dev268

Actions prepared in dev268 record `response-local-v5`. The control limit, 600-update budget,
optional deadline, protection checks, target distances, ranking and explicit
review are unchanged. Existing actions, including their separate extensions,
retain their original profile. Decisions use the original measurement units.

Within a round, the pilot compares distinct settings using the same starting
field, objective family, surface checks and iteration cap. Actual accepted
iteration counts can differ. The pilot tracks unresolved marks and gives
priority to those with little improvement, including weights still untested
at that starting point. For a single combined attachment, all weights change
together. The search can extend a useful change in movement width or try an
intermediate width. At tied error scores a smaller grid can guide the next
test. Duration and likelihood never determine the retained fit.

If two checked siblings improved different marks relative to another checked
setting, the pilot can test their compatible parameter changes together.
The new residual starts at zero on the common field. Every combination
gets its own measurements. A rejected or previously tried setting cannot
be proposed again in that round. A useful setting for one area can still
worsen a different area or fail protection when combined.

**Retained fit by area** reports the initial and retained P95, target,
measured trade-offs and isolated contrasts when available. New receipts
also store the maximum of the repeats for each direction. The larger value
must equal the error used for ranking. Earlier iterative actions can show
their recorded per-area distances without inferring missing directions.

Three distinct, qualified comparisons within 2% of the round start can flag
little change at one unresolved mark. This observation alone never ends the
search. The early plateau stop requires at least six distinct comparisons,
all qualified and locally flat at every unresolved mark. Movement width
must vary and every unresolved weight must have been varied. A target
crossing, larger change or failed check prevents that stop. Stopping for
lack of a qualified alternative is separate from measuring a plateau.
The search cannot establish a global optimum or identify a unique cause
for an anatomical discrepancy.

### Interrupted corrections

After cancellation, review the retained fit and save the desired marks.
**Prepare new adaptive correction** uses the latest explicit selection, even
after reopening the pilot. Editing remains available separately. The pilot
checks the stopped attempt, reserved stage, retained field and saved selection
again before creating a new study. Changed areas require new baseline
measurements. Pending checks on a completed native fit keep their own recovery
path. An existing successor or a stale selection blocks a duplicate action.

The old ledger and its held iterations remain unchanged. The new correction
gets its own 600-iteration budget and optional deadline. Preparation does not
approve anatomy or start fitting. Choose **Run** after inspecting the plan.

## Preservation and review

### Recovering post-fit checks

If qualification failed or was interrupted after normal native completion,
the pilot offers a check-only retry for the latest reserved stage. The
study, action, original attempt, saved control basis and native evidence
must match. The writer verifies the binding again at dispatch. The new
qualification event links to the previous stop in the append-only journal.
This operation cannot launch a replacement fit. A repeated failure keeps
the reservation and the original evidence. Successful checks reconcile the
recorded iteration count once, including when numerical quality is poor.

Subsequent comparisons may run only within the original time and iteration
limits. After the deadline a separate explicit review can still finish
the saved checks under its own timer, limited to the original wall allowance.
This review cannot run an optimizer, extend the action or approve anatomy.

### Ordered material grids

Some refined triangles have positive area in double precision but zero
area when their normals are computed in single precision. The native
surface reader can remove these faces before fixed-field evaluation. For
affected grids the pilot uses ordered coordinate transport in the native
shooting step, with the original polygons, fields, time grid and RK2
integration. This does not add landmarks to the fitting objective. The
pilot verifies the ordered native start and end coordinates and the exact
face sequence. A real double-precision collapse, changed connectivity or
failed correspondence blocks the check. No faces are filled in afterward.

### Fit qualification

The incoming deformation is verified against finite accepted native state and
normal terminal/export/checkpoint evidence. Ordinary and regional objectives
have separate supported proof scopes. Legacy regional digests keep their exact
meaning. Changed inputs, material support, control order, coefficients, native
proofs or action declarations fail closed.

The controller measures every red region and checks explicit fixed regions and
the surrounding surface. It does not promote a newly failed quality result as a
continuation seed. Production children use the normal spatial, temporal,
intersection and preservation checks. These checks replay fixed fields; they
do not add hidden optimizer updates. A numerical recommendation is viewable,
but is distinct from an inspected starting-fit choice and anatomical approval.
The retained result is offered for explicit review even if the latest child
failed. Earlier fields, journals and approvals remain unchanged.

## Evidence for an extra 300 iterations

After a normally completed 600-iteration action, the pilot can recommend one
extra block of up to 300 optimizer iterations. The last stage must have reached
its optimizer cap and produced the retained fit by continuing the same
objective, control basis and movement scale. Each red area that still exceeds
its target must have reduced its worst bidirectional P95 surface distance by
more than the existing 2% progress floor. The fit must also pass the numerical
qualification and protection checks, including explicit green regions and the
surrounding surface. A stalled or regressed area, a failed stage, an unverified
check or an exhausted wall deadline alone provides no recommendation.

**Prepare +300 iterations** names this next step in the fixed footer and the
pilot explains the measured gains. The retained fit is also available for
review. Preparation verifies the saved field and the evidence again, recording
one separate continuation with the same marks and settings. The optimizer
starts when the researcher selects **Run +300 continuation**. The original
action keeps its 600-iteration ceiling; the extension has its own allowance,
normal cancellation and full fit checks. The extension leads back to review
after it finishes.

## Related interface and evaluation fixes

An unfinished saved pilot emphasizes Open saved pilot. Review/apply is primary
only after verified completion. Closed combo boxes forward wheel scrolling to
their surrounding scroll area; an open popup and keyboard selection retain their
normal behavior. A marking tool can set a sphere or 3D box and its dimensions
before the first point, retaining those settings for the next point.

Exact repeated fixed-field endpoints can reuse an explicitly passed cache. Its
key binds verified field/prefix bytes, source geometry, integration grid and
surface/point mode. Changed assets reject reuse; changed settings miss the cache.
Each request gets its own wrapper evidence. Mesh/filter cancellation propagates
through preparation and fixed-field evaluation, including the adaptive deadline.
Display proxies remain separate from scientific surfaces.

## Acceptance and limits

Automated software tests exercise cumulative budgets, failed reservations,
tampering, cancellation, source identity, ordinary/regional guard separation,
exact endpoint reuse and Qt interaction. These tests do not establish anatomical
accuracy, a general speedup, first-use usability or platform qualification.

Prospective native experiments use isolated copies and retain an explicit
evaluation scope. A reduced physics/ROI experiment with unassessed spatial,
temporal or intersection checks cannot supply a trusted production seed, claim
full qualification or grant anatomical approval. Scientific validation and
installed/distributed package verification must be recorded separately.
