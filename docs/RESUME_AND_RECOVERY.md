# Checkpoint, interruption, and resume

Status: **experimental Deformetrica 4.3.0 reference workflow**

DiffeoForge treats interruption as a recorded scientific event, not as permission
to reuse or silently alter an existing run directory. A resumed calculation is
always a new immutable successor run with an explicit link to its source.

## Normal interruption

Pressing `Ctrl+C` while `diffeoforge execute`, `run`, or `resume` streams the
backend log terminates the child process and finalizes the run as `interrupted`.
DiffeoForge records the partial log, convergence rows, output inventory, and
checkpoint metadata in `result.json` and `events.jsonl`. The command exits with
code 130.

Check the terminal state and create a partial result report with:

```powershell
diffeoforge status runs\pilot-001
diffeoforge report runs\pilot-001
```

An interrupted run is terminal. It is never executed a second time.

## Unclean stop recovery

A power loss, operating-system crash, or forcibly killed parent process can leave
the last event as `started` without `result.json`. First verify outside
DiffeoForge that no Deformetrica process is still writing to the directory. Then
finalize the evidence explicitly:

```powershell
diffeoforge recover runs\pilot-001 `
  --reason "workstation lost power" `
  --confirm-process-stopped
```

`recover` never launches Deformetrica. It inventories the files that already
exist and records an `interrupted` terminal result with an unknown return code
and duration. It refuses to run without the confirmation flag or on a lifecycle
other than `started`.

The desktop exposes the same guarded path through **Recover after crash**.
Select either the exact nonterminal run or the project that contains it.
During read-only discovery, DiffeoForge verifies the manifest, every protected input,
the latest `started` event, and any checkpoint before asking for confirmation.
Recovery starts only after the researcher confirms that no DiffeoForge,
Deformetrica, WSL, or container process is still writing to the run. Hashing and
finalization run outside the GUI thread. If a checkpoint is available, the normal
immutable-successor review opens automatically; a run without a checkpoint is
recorded honestly but cannot be continued.

Terminal publication is crash-tolerant. Convergence CSV, output inventory, and
`result.json` are flushed and published as complete files. If recovery or normal
execution stopped after publishing a complete inventory or result but before the
final lifecycle event, the next explicit recovery verifies the retained bytes and
reconciles them instead of overwriting them. Any mismatch between current output,
the retained inventory, result, checkpoint, log, or protected source artifacts
fails closed.

## Resume as an immutable successor

If the terminal source run contains exactly one inventoried, non-empty checkpoint:

```powershell
diffeoforge resume runs\pilot-001 --run-id pilot-001-resume-01
```

This command atomically prepares a new sibling directory, verifies its immutable
inputs and the checkpoint's recorded integrity, and then executes it. To inspect
the generated successor before committing compute time:

```powershell
diffeoforge resume runs\pilot-001 `
  --run-id pilot-001-resume-01 `
  --prepare-only
diffeoforge execute runs\pilot-001-resume-01
```

The successor contains:

- `resume/resume.json`: versioned provenance linking the source manifest,
  terminal result, output inventory, and checkpoint by SHA-256;
- `resume/source-checkpoint.p`: a protected byte-for-byte copy that is never
  given to the numerical engine for in-place modification;
- `engine/optimization_parameters.xml`: a freshly generated file that names
  `../output/deformetrica-state.p` explicitly;
- `output/deformetrica-state.p`: an execution copy created only after the
  successor passes pre-execution verification.

The source run and protected checkpoint copy remain unchanged. A successor that
is itself interrupted can be the source of another successor, producing an
auditable chain rather than a mutable working directory.

### Which parts of the fit continue?

Check the resume review before starting. The saved iteration can be earlier
than the last iteration displayed on screen. The successor starts from the
verified checkpoint and leaves the interrupted run intact.

| Saved evidence | What happens when fitting resumes |
| --- | --- |
| Native Gradient Ascent checkpoint | Deformetrica 4.3 restores the model parameters and iteration. It computes a new gradient and initializes the line-search step sizes. |
| Compatible compact joint checkpoint with optimizer state | DiffeoForge can also restore the accepted gradient, next step sizes and objective baseline. |
| Verified joint objective history | An interrupted optimizer-convergence run can retain its original objective reference even if the interruption happened before the next gradient was saved. |
| Verified morphospace measurements | A compatible joint fit can reuse measurements through the restored iteration. |

The objective reference and the next optimizer step are separate. A fit
can keep its reference from iteration 0 and still follow a different path
after a restart. Read the resume review and the successor's
`resume/resume.json` for the state actually available. Without a verified
reference, the native optimizer uses a new baseline.

## When resume is unavailable

Deformetrica writes `deformetrica-state.p` at its configured save interval and
at normal completion. If a process stops before the first
`save_every_n_iterations` boundary, no checkpoint may exist. DiffeoForge records
that fact and refuses resume rather than restarting while claiming continuity.

For a completed atlas, open the result and use
[Continue from this checkpoint](ATLAS_MORPHOSPACE_STOP.md#continue-a-saved-atlas-in-stages)
when available. **Resume interrupted run** requires an interrupted or failed
run and a verified checkpoint. Its byte count and SHA-256 must match the
entry in the terminal output inventory.

## Compatibility and security boundary

`deformetrica-state.p` is a Python Pickle file. Loading an untrusted Pickle can
execute code. Resume only trusted projects. DiffeoForge checks the byte
count and SHA-256 and can inspect the saved iteration and optimizer marker
without deserializing checkpoint objects. The configured Deformetrica 4.3.0
backend loads the checkpoint during successor execution.

Checkpoint portability across Deformetrica, Python, Torch, PyKeOps, operating
system, precision, model, or configuration versions is not claimed. Resume keeps
the source run's complete protected input/configuration contract and requires
the same frozen backend version. Moving a checkpoint into a different model or
manually editing its XML is outside the supported contract.

Keep the source and every successor together as research evidence. Check
convergence, fit quality and anatomical suitability separately.
