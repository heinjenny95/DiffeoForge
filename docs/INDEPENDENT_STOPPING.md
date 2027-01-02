# Comparing joint atlas stopping rules

## Choose a question first

The version 3 policy applies to full-cohort production GradientAscent with
compact final export. The observer starts when the joint optimization starts.
The initial controls, momentum field and objective are those after any
individual fits. The pilot, calibration and validation optimizers keep their
own rules. A new eligible joint atlas defaults to **Morphospace stability**
with **No joint iteration limit** selected. Clear this option to impose a
joint cap. Stability may never occur. Checkpoints, cancellation and safety
stops remain active. If an optional budget expires first, record an iteration-limit stop and
check the two windows. A budget shorter than 400 accepted steps cannot
establish stability from a fresh start.

For an open-ended stability run, the observer checks that the distance
measurements remain usable. It stops with a technical failure if three
successive scheduled matrices after the joint origin are unusable. For a
fresh run the earliest such stop is at step 75. A missing or zero baseline
alone does not trigger this check. If intermittent gaps prevent every
complete comparison for an additional 400 steps after both windows are
due, the observer also stops. A valid measurement outside the thresholds
does not count as a missing comparison.

The stopping ledger records `terminal.monitor_error` as `missing_distances`
or `missing_comparisons` for these failures. Stability remains unconfirmed
and no final mesh export begins. Preserve the run directory and inspect
the specimen order, momenta, control points and distance evidence before
attempting a verified continuation. Capped runs and runs monitoring
stability as a secondary rule keep their own stopping policies.

This recommendation targets the pairwise distances used in morphometrics.
In the four-surface synthetic controls, both windows first passed at 925
accepted steps for Current and Varifold. The respective scaled gradient
measures were approximately 0.001992 and 0.002019, around 2,000 times the
standard gradient threshold. Continuing until that threshold may add work
with uncertain benefit for a distance analysis. These two trajectories
establish neither a general stopping time nor biological adequacy. Inspect
reconstructions and assess biological sensitivity separately.

New eligible project files and completed pilot handoffs store the open-ended
choice. For a fresh run from YAML with no joint policy the preparation plan
and effective configuration record the default without rewriting the source.
Such a file alone cannot identify a previous run's policy. For comparisons
use the original manifest. Existing choices, including the earlier v3
gradient default, remain bound to their runs. Compatible continuations keep
that policy unless a change is requested.

| Primary rule | Earliest possible decision | What a hit establishes |
| --- | --- | --- |
| Deformetrica convergence | First accepted update with a known predecessor | Small latest gain relative to total gain. Strict inequality. A first nonzero gain alone gives a ratio of one. |
| Gradient convergence | Joint origin, including a restored accepted state | The scaled maximum raw derivative meets its own inclusive bound. Its value depends on coordinate units. |
| Morphospace stability | First scheduled measurement with both full and measurable lags | Both cohort and maximum individual changes satisfy the two strict thresholds at that measurement. |
| Fixed iteration limit | Selected total number of accepted joint iterations | The requested budget was reached. It establishes no numerical convergence property. |

See the [mathematical definitions and source verification](STOPPING_NATIVE.md).
The implementation keeps the qualified binary64 numerical profile, search,
derivative and RK2 rules. Selecting Deformetrica convergence reproduces its
decision on this trajectory. A full historical optimizer rerun can follow a
different trajectory. Never identify the mathematical test from a number alone.

## Configure and run

In the GUI use [Review parameters](USER_GUIDE.md#review-and-compute-the-atlas).
For a YAML-based workflow the following is a complete policy inside the
existing project section. Leave the model and the preliminary optimization
settings unchanged.

```yaml
atlas_stop:
  version: 3
  mode: morphospace_stability
  unlimited_iterations: true
  monitor: true
  check_interval: 25
  window_iterations: 200
  long_window_iterations: 400
  cohort_threshold_percent: 1.0
  specimen_threshold_percent: 2.0
```

Choose `deformetrica_convergence` with `tolerance: 1.0e-4` or
`tolerance: 1.0e-6`, `gradient_convergence` with its positive finite
`tolerance` (standard gradient threshold 1e-6), or
`iteration_target` without a tolerance. The cap comes from
`optimization.max_iterations`. The two convergence modes and morphospace
stability accept `unlimited_iterations: true`. Omit that key for a capped
policy. A fixed iteration target always requires a count.
The absence of the flag **in a saved policy**
continues to mean bounded. This differs from creating a new joint atlas
with no policy at all. Individual fits keep their own budgets.
The internal `monitor: false` control is for
paired experiments. It evaluates the primary rule and retains the normal
final export without producing first-hit directories. Keep monitoring
enabled throughout a study.

For configurations linked to a completed pilot, preserve the original file.
Use the GUI or the policy writer to create a linked sibling.

```python
from diffeoforge.reference_atlas_stop import choose_atlas_stop
from diffeoforge.runs import prepare_run, execute_run

chosen = choose_atlas_stop("atlas.yaml", "morphospace_stability")
run = prepare_run(chosen, run_id="joint-a")
code = execute_run(run)
```

```console
diffeoforge run atlas.yaml --run-id joint-a
diffeoforge analyse-snapshot RUN --iteration 19
diffeoforge resume RUN --joint-stop deformetrica_convergence --joint-tolerance 1e-6 --iteration-limit 2000 --run-id joint-b
diffeoforge resume RUN --joint-stop morphospace_stability --run-id joint-c
diffeoforge resume RUN --joint-stop morphospace_stability --iteration-limit 2000 --run-id joint-d
diffeoforge init MESHES --units unitless --joint-stop deformetrica_convergence --joint-tolerance 1e-4 --unlimited
diffeoforge resume RUN --joint-stop gradient_convergence --joint-tolerance 1e-6 --unlimited --run-id joint-e
```

When choosing stability for the first time, both the API and CLI default
to open-ended measurement. For either convergence rule, request an open-ended
joint fit explicitly with `--unlimited` or pass `unlimited_iterations=True`
to `choose_atlas_stop`. For a new full-cohort configuration use
`diffeoforge init MESHES --units unitless --iteration-limit 2000`
or pass `joint_iteration_limit=2000` to `initialize_project` to set a cap.
Use `unlimited_iterations=False` in the Python policy writer to
choose the configured cap. Selecting an already recorded policy
again in the writer preserves its limit unless a change is specified.
Resuming an interrupted run without a policy change preserves its choice.

These are independent examples. Replace RUN with a verified run directory.
Use only your own trusted native checkpoints. The reference runtime restores
Python pickle files. A checksum detects accidental changes but cannot establish
the trustworthiness of a foreign project. The host numeric reader accepts a
restricted Float64 representation for inspection and reconstruction.

The generated joint worker checks that the optimizer and the stopping
history have the same model signature at startup and again before replacing
a checkpoint. A mismatch stops the worker and leaves the previous checkpoint
intact. Keep the original run directory if this happens. Do not edit the
signature or import checkpoints from experimental engines into a desktop run.

The 1% and 2% limits are strict. Equality fails, even when a floating-point
norm rounds the ratio just below the limit. The current observer checks
borderline ratios against the exact binary values of the distance matrices.
On completion and before resuming, the host replays comparisons from the
retained matrices and checks the optimizer checkpoint against the run and
its final recorded field when available. A previous observer's decisions
must agree before they can be carried forward. If a disagreement blocks
continuation, keep the old evidence intact and investigate the discrepancy.

## Read the evidence

Inside the run's output directory, keep the following artifacts together
with the manifest, protected inputs and engine, logs, result and inventory.

* `Stopping criteria summary.csv` records one row per criterion, including
  earlier tracked rules. `primary` identifies the policy for the current
  stage. `stop_reason` always refers to the containing run. Check the
  terminal criterion in the JSON before interpreting a budget stop. A
  convergence run can finish at its cap without meeting the primary rule.
* `stopping-criteria.json` binds thresholds and IDs, first-hit indices,
  original state digests, tracking intervals, active settings, implementation
  hash, software version, source revision when available and parent provenance.
  The protected native adapter captures the actual source executed. After a
  hard kill its last live journal can precede the terminal host status. The
  sealed run result and inventory govern recovery.
* `stopping-states/iteration-K/` contains the exact checkpoint and a JSON
  state description. The initial and final states are retained even if no
  convergence test passed. Multiple hits at one index share the state.
  The arrays include all free and frozen blocks. Fixed model and integration
  settings come from the bound run manifest. The state references the
  preceding verified fields in `morphospace-checkpoints/`. Copying only the
  pickle omits required evidence.
* The usual native files describe the run's terminal state. The separate
  [analysis bundle](SNAPSHOT_ANALYSIS.md) reconstructs the selected saved
  state from its own parameters. Its SHA-256 directory, measurements,
  provenance and review status remain distinct from all other states.

The CSV uses unrounded binary64 round-trip representations and `NA` for
missing values. Time columns are cumulative seconds from joint entry along
the retained chain. The optimization clock excludes measured observer and
write sections. The elapsed clock includes them. Initialization, downtime,
replayed work before the restored boundary, final export and later analysis
require separate accounting. The weighted fit error is the negative
attachment term. Neither elapsed time nor repeated state serialization is
expected to be bit-identical across invocations.

A reached row describes the first observed hit. Otherwise check
`measurement_iteration` to identify the last observed state. Incomplete
windows and off-grid rows have missing percentages. `not_evaluable`,
`not_reached`, `unknown_before_tracking` and `evaluation_failed` distinguish
insufficient observations, measured misses, incomplete history and technical
failure. When `history_unknown` is true use `first_observed_iteration`
only as an upper bound on the first possible hit. `first_iteration` stays
empty (NA). A custom gradient threshold introduced at a later stage is
subject to this rule. Inspect `storage_status` before using a hit. An
unconfirmed or failed save requires recovery. Discarding an interrupted
run or its parent before recovery may lose evidence.

## Continue and interpret

A rule change creates a separate successor at the last suitable accepted
checkpoint. If setting a total cap, choose one greater than its index. The first decision
uses the restored point itself when the required quantities are available.
A previously reached but now violated predicate remains a recorded first
hit. The new stage continues until a current measurement passes, a limit
is reached or a safety condition intervenes. There is no implicit rewind
to a past hit. Restore after an unsuccessful run with `diffeoforge resume RUN`.
Use the existing [abandoned run recovery](RESUME_AND_RECOVERY.md) after
confirming an uncontrolled process exit.

Compatible successors retain the verified objective origin, raw gradient,
next step sizes and distance fields. They copy first-hit evidence into a
protected seed and verify it before reuse. An interrupted writer can leave
an ignored staging directory. A complete directory published just before a
kill is checked against the exact recovery checkpoint before inclusion. If
publication failed earlier, the decision is retried at the same accepted
state. Incompatible, missing or corrupted evidence blocks reuse. Prior
unversioned projects keep their old semantics. A compatible Phase 11
production checkpoint can enter the new policy by explicit continuation,
with earlier first hits unknown. Missing historical predecessors cannot
support a relative-gain decision.

Use one trajectory per fixed combination of dataset, start, model and
numerical environment. If another criterion remains unreached at the
primary stop, report it as censored there. Extend that same trajectory
when possible. A stable distance matrix cannot certify satisfactory surface
fit, correct anatomical correspondence, an optimal objective or a stable
phylogenetic conclusion. Record the cohort and inspect the same individuals
at each compared state. Keep missing or excluded subjects explicit.

The [prospective protocol](STOPPING_VALIDATION_PROTOCOL.md) defines the
synthetic controls. The [validation results](INDEPENDENT_STOPPING_VALIDATION.md)
give the measured differences, recovery checks and limitations for these
computations.
