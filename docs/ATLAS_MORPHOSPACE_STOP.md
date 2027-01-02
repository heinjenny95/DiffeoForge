# Atlas initialization and stopping

On the Deformetrica atlas review page, select an initialization and a stopping
rule. A completed pilot can seed either route. **Direct start** skips the
remaining single-specimen fits. **Start from individual fits** runs those fits
on the fixed pilot basis before joint optimization. Both routes preserve the
approved pilot fields. Individual initialization, calibration, pilot fits
and independent validation arms use their own optimization settings.

**Morphospace stability (Recommended)** is the default for new eligible
joint atlases with **No joint iteration limit** selected. The recommendation is
based on [synthetic distance comparisons](INDEPENDENT_STOPPING.md).
Biological validation is pending.
This rule tests the quantity used to compare specimens. The cohort distance
matrix must change by less than 1% and each specimen's distance profile by
less than 2% over **both 200 and 400 accepted joint iterations**.
Inspect the reconstructed surfaces
separately to assess anatomical fit.

**Deformetrica convergence** compares the latest objective gain to total
progress. Choose the 4.3 default (1e-4) or the stricter threshold (1e-6).
This reproduces the original test on an updated solver. Historical trajectories
can differ in arithmetic, gradients, integration and search decisions.

**Gradient convergence** tests a first-order residual. Its standard
threshold is 1e-6, also monitored when stability is primary.
The numerical tolerances on these two rules are not interchangeable.

Production GradientAscent uses [safeguarded ascent v1](SAFEGUARDED_ASCENT.md).
With free coordinates `x`, raw derivative `g` and objective `F`, it requires
`max_i abs(g_i) max(1, abs(x_i)) <= tolerance max(1, abs(F - F_origin))`.
This first-order test can take longer and can already hold at the initial
state. The objective origin persists through compatible continuations.
Insufficient numerical resolution and an exhausted line search have their
own terminal reasons. Neither establishes convergence.

Historical native GradientAscent used the Deformetrica 4.3 test
`abs(F[k] - F[k-1]) < tolerance * abs(F[k] - F[0])`. A Phase 11 production
run labelled `optimizer_convergence` used the scaled gradient. Check the
recorded numerical profile when reopening these runs.

Neither tolerance measures the error at a particular anatomical feature or
the stability of the distances between specimens. Review shows the actual
tolerance saved for the run. The gradient tolerance can be customized.
Selecting a joint rule preserves the configured tolerance for individual
initialization fits. Previously prepared runs keep their settings.

For a new production atlas or a continuation, **No joint iteration limit**
is available with both convergence rules and morphospace stability. For
example, choose **Deformetrica convergence**, select **1e-4** and check
**No joint iteration limit**. Confirm that the review shows the intended
tolerance and an open-ended budget. Selecting a convergence rule for the
first time keeps the cap until you explicitly remove it. A saved choice
keeps its budget. The stop may take arbitrarily long. Checkpointing and
**Cancel safely** remain available.

**Fixed iteration limit** only ends regularly at the selected accepted count.
Mathematical stationarity or a technical stop can end any run earlier.
Expand **Stopping criteria** to inspect the first hits. See the
[comparison workflow and data dictionary](INDEPENDENT_STOPPING.md).

## Continue a saved atlas in stages

Choose **Open results…** and select the saved reference atlas. Use **Add
project folder…** if the project is missing from the list. Open the selected
result and choose **Continue from this checkpoint…** in Visual QC or Results
to see its accepted iteration and stop reason. Each new stage takes the saved
template, control points and momenta from that checkpoint. You can keep using
the original run and its exports for downstream analysis.

Keep the original project when exporting meshes or PCA tables. Continuation
reads the atlas run folder, which contains the native optimizer checkpoint.
Older atlas output formats are supported when their saved evidence identifies
the last accepted state unambiguously.
If the line search ended the run early, a verified final export can still
serve as the starting point. A new stage may stop at that same iteration if
the optimizer cannot find another acceptable step.

| Next question | Stopping rule to choose |
| --- | --- |
| Would a stricter relative gain change the result? | **Deformetrica convergence** at 1e-6. Choose a total limit above the saved iteration or select **No joint iteration limit**. |
| How small is the scaled derivative? | **Gradient convergence** with its own tolerance and an optional total iteration limit. |
| What does the atlas look like at a particular iteration? | **Fixed iteration limit**. Enter the total iteration you want to reach. A small objective update or stable distance matrix does not end this stage early. |
| Are distances between specimens stable? | **Morphospace stability**. Choose a total iteration limit or select **No joint iteration limit**. |

For example, a researcher can export the atlas that stopped at 1e-4, then
continue it directly to morphospace stability. They can also reopen that same
1e-4 result, choose 1e-6 and compare both branches. Each completed stage with
a verified final joint checkpoint can serve as the source for another stage.
Review the new settings and destination, then choose **Start atlas continuation**.

The total limit includes the saved iterations. Starting at 600 and choosing
850 allows 250 more accepted steps. Cancellation and technical stops such as
an exhausted line search can end any stage sooner. Beginning with dev254,
compact joint atlas checkpoints can store the gradient at the accepted
iteration, the step size for each optimized parameter block, the accepted
objective terms and the original objective reference. A compatible successor
uses them for its first update. This applies when switching stopping rules
as well as when extending an iteration limit. The current production
solver reuses the derivative from the accepted trial. A new stage first
checks the actual saved state. A criterion that was met earlier and then
lost remains in the first-hit table, with a new decision based on current
measurements.

After an interruption, check the last saved iteration in the resume
review. A forced shutdown can require replaying steps since the last
complete checkpoint. See [interruption during a joint step](RESUME_AND_RECOVERY.md#what-happens-if-the-joint-atlas-stops-during-a-step).

Staged numerical continuations carry forward the earliest verified objective
reference available in the chain, including through changes of stopping rule.
For legacy data without a recoverable reference, review identifies the saved
iteration at which the new reference starts. An older checkpoint without
a saved gradient and step sizes restores its parameters and iteration and
initializes its next update afresh. Review identifies the available state
before launch. Floating-point behavior can vary across runtimes and devices.

A successor carries forward the verified joint morphospace observations and
matching field files up to the selected checkpoint. For example, if measurements
started at 0 and a tolerance stop occurred at 211, a successor can use the
measurements at 25 and 225 for its next full 200-iteration comparison. It can
use 0 and 400 for the first full 400-iteration comparison. At 400 the
short comparison is recomputed from iterations 200 and 400. Without usable
earlier measurements the first possible quality stop requires 400 new
accepted iterations. The quality threshold describes
stability of the measured distances over those windows. The final surface fit
still needs anatomical review.

## How morphospace stopping works

**Morphospace stability · with iteration limit** checks every 25 accepted
joint iterations from the first verified joint observation. At check `k`,
compare both `k − 200` and `k − 400` with `k`. Automatic stopping requires
both complete windows to pass at this same check. In each, the cohort change
must be strictly below 1% and every specimen's change strictly below 2%.
Equality fails either test. Until both spans are complete, the display marks
the assessment as provisional. An earlier pass over 200 steps cannot be saved
as evidence for a later stopping decision. Reaching the limit before a
qualifying check gives an iteration-limit stop. Single-specimen initialization
steps, rejected trials and gradient evaluations do not advance these windows.
The optimizer tolerance does not end this mode.

**Morphospace stability · no iteration limit** uses the same
stability checks with an open-ended joint optimizer loop. This is the
initial selection. Clear the checkbox to impose a joint limit. A saved
bounded selection remains bounded. Individual initialization keeps its declared
budget. Cancellation, numerical and line-search failures, and explicitly
enabled anatomical review pauses retain their behavior. Live progress shows
accepted iteration measurements and observed runtime. Completion time is
unknown until the stopping condition is met. The saved policy persists when
resuming an interrupted open-ended run.

In both morphospace stopping modes, the live display and saved result show
the stability comparisons. At termination, both report their available spans. A partial
comparison cannot satisfy a required full window. A successor with retained
measurements keeps their original cadence, including when the previous stage
stopped between scheduled measurements. A final snapshot between checks
records the accepted state for inspection. It cannot trigger a quality stop.

The `morphospace-stability.json` report records the decision rule. Version 2
applies to newly prepared stages, including compatible continuations.
An observation's `stable` flag refers to the short window and
`long_window.stable` to the long window. The terminal reason records the
actual stop. Version 1 reports keep their historical decisions. Some used
only the short window and others required the longer one only after 400
iterations. Reopening them does not revise the decision. When a compatible
successor needs the missing comparisons, it derives them in the successor
from verified fields using the original numerical profile.

## The +300 shortcut

When the joint atlas reaches its iteration cap,
**Continue +300 iterations** restores the accepted parameters and iteration.
The optimizer tolerance test uses the exact objective at the start of the
original joint optimization, normally iteration 0. The source report, origin
field checkpoint and final native checkpoint are verified before preparation.
Subsequent capped extensions and interrupted successors carry the same
reference in their protected provenance and checkpoints. For a legacy run
that already restarted its optimizer before this feature, the first extension
preserves the reference of the recorded segment. The desktop shows its origin
iteration before launch. The successor also uses the saved gradient and
line-search step sizes when present. Final surface export remains enabled.

After a verified native tolerance stop, the
explicit +300 action prepares a new run using the exact saved state and
one-tenth of the source tolerance. The new ceiling is the saved accepted
iteration plus 300. A checkpoint with saved optimizer state retains its
objective reference, gradient and line-search step sizes. The successor
records both settings and binds the source checkpoint and log.

## What the run measures

Each checkpoint contributes its own momenta and control points. The same
ordered cohort and deformation kernel define both original-scale LDDMM
distance matrices. The cohort compares the upper triangle and each specimen
compares its own distance profile, omitting the diagonal. The reported
percentage is 100 times the L2 norm of the change divided by the L2 norm of
the earlier vector. Missing, incompatible and zero-baseline fields leave the
assessment unavailable.

The run retains the observations, field checkpoint hashes, the policy, and
the terminal reason alongside the exact accepted native export checkpoint.
The live plot displays the weighted fit error alongside the stability
measurements. The thresholds describe change over a finite observed window.
Visual QC still assesses reconstruction anatomy, and paired saved atlases
support biological sensitivity analysis across initializations.

This workflow uses the pinned Deformetrica 4.3 GradientAscent interface for
full-cohort atlases with compact checkpoints and final export. The adapter
checks the native optimizer source identity before binding the profile's
search procedure, accepted-step observer and final-export hooks.
