# Bounded retained-history verification

A pilot view can inspect context, common-model approvals, retained working fits
and next-form proposals from the same history. Previously only context collection
shared ancestor verification; subsequent parts could rebuild the same long
lineage repeatedly. Resolving a retained run could repeat nested verification
again, including immediately before keeping an already approved joint result.

The complete read-only state view, retained-reference check and run-resolution
walk now share one existing verification scope. Retained records also have an
operation-local cache keyed by the complete record and current study path.
Returning a cached candidate uses a deep copy. In-progress entries reject cycles.

Every cache hit checks the manifest/input witnesses and the retained evidence
witnesses: event and visual-review journals, candidate configuration, run
manifest/result/inventory and retained evidence. An absent optional journal is
also witnessed, so creating one during the read cannot go unnoticed. Nothing
survives the end of the read action. A new Run, decision or later view performs
fresh verification; writes stay outside the read scope.

Controlled cases count full ancestor checks across the complete state view and
multi-stage retained run resolution, then require new checks on the next call.
Mutation cases cover inputs, ancestor assets, journals, newly created visual
reviews, configs, outputs and caller-owned returned metrics. Ordinary withdrawal,
same-output retention and end-to-end completion tests remain required. No new
optimizer, anatomical approval or scientific parameter is introduced.

## Saving reviews from concurrent pilot windows

The desktop keeps the revision of the candidate that was actually inspected.
Saving locks the study directory across processes and checks the current
candidate revision against the event and visual-review journals. Search
extensions share the original study's visual-review journal. Decisions on
different candidates can be saved independently. A repeat of the same
decision leaves the chain unchanged while the evidence is unchanged.
Restoring Plan B or checking input alignment changes the review revision.
The next explicit decision is recorded even if the verdict is the same.
An older window cannot supply that new decision.

If another reviewer changed the same decision, reload the pilot and inspect
the current evidence before revising it. Each journal update replaces the
file atomically and preserves the earlier hash chain. A writer that exits
before replacement leaves the prior journal readable.
