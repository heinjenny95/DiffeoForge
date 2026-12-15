# Pilot workflow and recovery checks

## Pilot transitions in dev269

- Repeatedly inspect the same comparison before loading completes. The
  pending request should finish once, even if the user keeps clicking.
- Navigate to a different fit, change the next action, or close the pilot
  during loading. Late results and failures must leave the new view intact.
- Request a comparison from chat. Check both fit identities and confirm
  that inspection alone never records an approval.
- Compare settings on multiple forms. Check that reversals identify the
  affected forms and measures, missing retries remain visible, and unmatched
  protocols and duplicate inputs cannot count as independent evidence.

## Pilot transitions in dev268

- Save an unchanged fit and its unchanged marks twice. When an adjustment
  exists, expose it. When no adjustment remains, explain the pause and
  leave editing and earlier results available.
- Ask about a worse fit, then ask for an explicit comparison. Verify the
  first request follows current guidance and the second opens comparison.
  Change the selected adjustment while chat or a saved-fit chooser is open.
  A stale click must leave the new action untouched.
- Open **Compare settings across forms** after ordinary checks on at least
  two specimens. Check the same settings on matched forms, a missing form,
  a reversal in the worst area and an unreviewed result. The table shows
  repeated P95 distances, high P99 and regional error in percent of the
  original diagonal. Learned starts stay descriptive. Only comparable
  reviewed, qualified fresh starts support a preference. No selection
  updates a common-model approval or starts a fit.
- Exercise a flat area alongside an improving one and a trial that improves
  both at the expense of protected material. Inspect the retained fit and
  its per-area summary after reopening. Missing evidence cannot establish
  a plateau. Verify the recorded decision again before the next dispatch.

## Repeated decisions and corrections

1. Reject a result. Compare the highlighted working-fit action and the chat
   callback, including the field they open. On an interrupted correction
   without a red area both should lead to the editor. After saving a valid
   selection the next step should prepare a separate correction.
2. Inspect the template overlay. Close without saving, then repeat with each
   explicit alignment verdict. Only the latter writes a decision. Reopen
   with the same inputs to check changed advice. A different field, changed
   marks or new fit feedback must invalidate the previous advice.
3. Check two consecutive saves of identical areas against a real edit. If
   another adjustment is available, the alternative must reveal the selector
   for that candidate, including inside collapsed common-model sections.
4. Compare a qualified plateau with a cancellation, a technical failure and
   missing checks. Only qualified evidence supports a plateau. The history
   panel compares retained distances against initial values per marked area.
   It can follow up to three prior linked actions. Different contracts,
   baselines, marks or settings cannot establish a duplicate.
5. Prepare the same search after a verified plateau or exhausted budget with
   no retained gain. Inspecting the starting fit must leave the prepared
   trial untouched. Run remains a deliberate choice. Neither the warning
   nor the inspection may approve anatomy or add an iteration.
6. After confirming alignment or saving the same marks twice, choose an
   adjustment, switch to another and clear the choice. The footer and chat
   must follow each choice together. Clearing it restores the prior action
   and any optional time limit. Preparing the selection twice in quick
   succession must produce only one new plan and no fit.
7. Cancel immediately after the final check, including on a checks-only
   retry. Verified iterations count once, including an early numerical stop.
   No further child should appear. Incomplete evidence must keep its
   reservation. After preparing a successor, reopen its parent before
   starting the successor and check that the parent cannot launch again.

## Reopening saved pilots

Verify a shared metadata file referenced by two paths, a changed ancestor
and a circular reference separately. The shared file should be visited once
per traversal. The latter two must fail explicitly. Retrying a failed load
in the same read action must still report the original error. Check that
editing an in-memory copy cannot affect a subsequent read.

These are workflow checks with synthetic outcomes. They do not establish
anatomical accuracy or the optimality of any parameter search.

## Check a complete user journey

A usable next step must open the right saved fit, prepare a successor that can
actually be constructed, or explain which evidence is needed to continue.
Rendering an enabled button exercises only the first part of this path.

When replaying a decision, ask “What next?” in Pilot chat and compare its answer
with the highlighted action. Follow the action and check the specimen, method,
starting field, marks and recorded effort in the destination.

- After reviewing both methods, reopen the method used by the proposed repair.
  If a required review is outstanding, complete that review first.
- When the marked correction is unavailable, open the other adjustments and
  input checks for the selected fit. After inspecting the original alignment,
  the same controls are available on return.
- After a numerical stop, inspect the retained fit from the footer. Closing its
  mesh view returns to the adjustment selector when a different test is
  available. Select a change, clear it, select again and prepare it. Reopen the
  prepared test and verify its initialization and iteration limit before Run.
  If the parent cannot be verified, inspect the recorded attempt details.

| Starting situation | What to verify |
| --- | --- |
| New pilot or new specimen | Compare the prepared candidates. Verify the specimen, shared settings, start field, and separate Run action. |
| The latest fit improved but still needs work | Save the relative rating and anatomical decision. Reopen, then prepare from the inspected fit and its current red and green marks. |
| A reconstruction mark belongs to a coarser material grid | Follow the marked faces through recorded subdivisions for the editor, source patch, target support and later quality measurements. Rewriting the diagnosis alone preserves the inspected faces. Moving or resizing a mark requires a selection on the current surface. |
| The material relationship cannot be verified | Explain which correction is blocked. Keep access to the saved surfaces and the mark editor. |
| A correction ends with a numerical recommendation | An outstanding choice of starting fit takes priority. After an explicit choice or approval the next action follows that decision. A qualifying extension still requires an explicit preparation and Run. |
| Retry, interruption or checks stopped after fitting | Reopen the latest attempt. When a supported worker exited after recording normal native completion, verify its lease, attempt and output evidence before offering to run the remaining checks on that candidate alone. An active or unidentified worker requires inspection. |
| A marked fit stopped at a numerical guard with a retained parent | Open the saved pilot and retry verification. Read the recorded reason and iteration when available. Inspect the named earlier fit and its marked locations. Every offered adjustment must independently resolve to that same verified parent, even when an intervening control-point test succeeded. |
| The reviewer scrolls through a long assessment | At laptop size and increased display scaling, open an individual or common fit. Show and hide an alternative, rotate or zoom, then scroll to the last action and back. The meshes should stay in place throughout. |
| Individual reviews, shared checks, joint fit and finish | Use the approved field only on a compatible basis for the same specimen. Verify the shared settings on the remaining forms and require the separate joint review. Reopening the completed pilot must return to its saved result. |

The tests use synthetic controllers for branching outcomes. Read-only replays on
saved studies exercise real mesh identities and mark histories. A passing
workflow check establishes that the researcher can take the indicated step.
The anatomy of a newly computed result needs its own review.

For an independent first-use check, give a new reviewer a saved example with
one improved feature that still needs work. Ask them to record both judgments
and return to the marked fit after closing the pilot. Ask which fit and marks
will start the next test. Record the answer, any prompts they needed, and
whether the earlier approval is still present. A scripted GUI replay verifies
the saved state and navigation. Evidence of first-use clarity requires a
person to complete these tasks.

When a saved brush has moved with the reconstruction, the editor places its
letter on a verified current face and reports the number of faces it tracks.
The original brush position would be misleading on the deformed surface.
Losing a worker before a start is recorded, an older unidentified lock, or
incomplete native evidence can still require manual inspection. Open the
saved results and review the recorded attempt before retrying.

## Earlier qualification (dev174)

The owner requested checks of whole navigation paths before receiving another
pilot update. Qualification covers 119 distinct source workflow/UI cases,
including 38 additional dead-end cases, plus exact-product interface checks and
a read-only replay of an existing approved pilot state. Controller results in
these workflow tests are synthetic; they are not new anatomical fit evidence.

| Path | Checked outcome |
| --- | --- |
| Suitable composed regional fit | Current result remains reviewable; explicit next-animal action prepares one separate check without transferring another animal's field or approval. |
| Repeated click / reopen | Twenty clicks dispatch one preparation; closing and reopening the new plan retains the same animal and leaves Run available without starting it. |
| Unreviewed or rejected result | Review stays available; rejected results expose the saved starting-fit work route, while approval cannot be bypassed. |
| Method preference / failed or exhausted search | Preference is distinct from approval; another declared hypothesis and saved fields remain reachable without repeating an identical rejected calculation. |
| Individual reviews / common model / joint | Individual shape records do not count as common-model coverage. The complete synthetic sequence reaches separately reviewed common checks, joint review, time resolution, final completion and return to atlas setup. |
| Joint regression | A retained accepted individual field can be selected explicitly; the rejected joint field cannot silently become that single-form seed. |
| Interrupted or numerical-guard stop | Retry permissions remain bound to the actual stop evidence; unknown or changed scientific input is explained rather than approved automatically. |
| Finalization failure | Injected schema, HTML and completion-event failures can be retried using saved evidence, with no new fit, duplicated final decision or lost review. |
| Converged / capped final result | Integration, anatomical approval and convergence remain separate. An eligible capped result requires explicit provisional finish; repeated finish is idempotent and the completed dialog returns to atlas setup. |

Exact-product checks cover light/dark and larger-font progress actions,
settled-preview review, intermediate-review and export states, saved-fit
recovery and direct cancellation of a harmless isolated process session. That
cancel check took 17.672 seconds, preserved its test checkpoint and left an
outside test process alive. It started no optimizer.

The existing owner state was read without preparing a trial, fitting again or
changing its approval. Source identity and numerical protocol were verified; the
full presentation was also prepared using isolated read-only distance helpers.
The next-form action targets a different animal while retaining the suitable
individual result. An incompatible source remains a deliberate input-review
stop, with result inspection available. One common model may still fail to
reproduce an independently refined local fit; its quality needs separate review.
