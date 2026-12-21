# Retained pilot completion and retry

## Resume an interrupted stage change

If preparation stops after a choice in stages 1–3, reopen the saved pilot
and choose **Resume stage preparation**. The window shows the recorded
candidate. Reopening only reads the study. Resuming verifies the same choice,
prepares the missing files and leaves the next stage waiting for **Run**.
Any provisional warning and the original review remain in force.

On the command line, run `diffeoforge reference-calibration-study-status STUDY`.
When the status is `preparation_pending`, use the displayed candidate ID with
`diffeoforge reference-calibration-study-review STUDY --select CANDIDATE_ID`.
This action cannot change the choice or start a fit. The JSON status lists
the reviewed stage under `current_stage` and its saved choice under
`selected_candidate_ids`.

The same recovery works for earlier studies with a complete local decision
and a missing next-stage record. It checks the source, reviews, learned
field and candidate configurations against the bound study. Existing files
must match byte for byte. Conflicting files, damaged history and incomplete
imports block reuse. Preserve those files for inspection. After a storage
failure, restore free space and repeat the same preparation.

The next stage and any retained fit become visible in one ledger update.
Synthetic checks cover interrupted copies, partial directories, a full disk,
repeated retries, changed evidence and retained choices. A recovered stage
still requires the usual numerical checks and visual decisions.

## Finish a retained pilot

A pilot can retain the same approved joint fit through deformation, noise and
time-resolution stages. Completing that path records one actual optimizer timing,
not three duplicate observations. The configuration schema accepts that evidence;
the runtime estimator continues to use its broad engineering estimate until at
least three usable measurements exist. No optimizer, tolerance, integration rule
or iteration-budget policy changes in this repair.

Final-decision verification follows the retained-output chain to its original
bound human review, including later withdrawals. A stage-selection summary cannot
substitute for that review. The reconstruction, cohort, integration receipt and
source hashes remain checked.

If final serialization fails after the owner's decision was recorded, reopening
returns the same saved fit to the finish screen. Retrying reuses that exact
decision and verifies any existing seed, configuration and report before reuse.
Different existing bytes are rejected rather than overwritten. Completed finish
calls remain idempotent. No fit or numerical check needs restarting.

Regression checks cover a single optimized joint candidate retained through all
later stages, inherited preview approval, missing approval, injected schema,
report and completion-ledger failures, repeated finish and sparse timing estimates.
Real project checks are read-only; packaging and installation qualification are
tracked separately. Scientific success and full-cohort anatomical approval remain
separate from successful pilot serialization.
