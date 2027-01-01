# Desktop reference-runtime readiness

Status: **launcher-neutral read-only evidence; no reference execution**

Desktop step 2 verifies the exact Deformetrica 4.3 launcher named by one
completed project review. Normal Windows projects use the installer-managed WSL
runtime; same-owner alpha projects may reuse a separately verified existing WSL
runtime. Container and native launchers remain supported configuration routes
for developers and other operating systems.

## Exact binding

The Qt-independent service reads the reviewed configuration bytes, requires
their SHA-256 to match the completed review, validates those bytes in memory,
and extracts the complete launcher mapping. It never substitutes a GUI default.

Launcher-independent observations cover:

- the frozen application runtime and operating system;
- logical CPU count and physical memory;
- project-folder writability and free disk space.

For WSL the service additionally verifies:

- availability of the Windows WSL command;
- presence of the exact configured distribution;
- executability of the exact absolute Linux path; and
- exact Deformetrica version 4.3.0 from a real process probe.

Container diagnostics retain their command, service, and image checks for
developer/CI configurations. Native diagnostics verify the executable and
version. The configuration SHA-256 is checked again after the observations; a
changed or unreadable file discards the result.

## Large surfaces and available memory

Before starting an atlas, the desktop compares the estimated size of its
main arrays with available host RAM when the operating system reports it.
Refresh the run page after closing other applications. A notice appears
from 512 MiB of arrays or when the estimate reaches half the available
RAM. These are planning thresholds. They do not reduce the geometry,
change the model or block a run. Free disk space and the checkpoint
reserve are separate requirements.

The estimate uses the larger of two stages.

- Fitting includes one copy of each full mesh, triangle centres, normals,
  Varifold weights where applicable, and the template vertex trajectory
  for each specimen and time point. Float64 production includes the fixed
  target copies retained for consistency checks. The new v2 CPU estimate reserves
  seven scalars per pair in one dense tile for coordinate differences,
  squares and their sum. Older profiles budget one dense matrix. For an
  unblocked run the estimate uses the whole operand.
- Point-to-surface QC budgets one spatial tree at a time in each direction.
  The allowance uses 48 bytes per vertex and 180 per triangle for the
  indexed mesh, including the parent and worker copies, connectivity,
  sorted indices and bounding boxes. The other mesh adds 24 bytes each
  per vertex and triangle.

For CUDA the separate figure counts just two surface inputs at the
largest planned block size. It excludes device workspace and the rest of
the computation. The planner does not query the GPU. Check available VRAM
and any WSL or container limits before committing to a large run.
Gradients, controls, runtime overhead and other processes can increase
peak use substantially. In particular, a small standalone CPU gradient
can require several times the space of the arrays counted here.

Validation Lab compares the largest host and CUDA estimates across pending
runs independently. Runs execute sequentially, but their exports accumulate
on disk. Resuming a saved atlas retains its recorded surface calculation
even if a new run would use smaller blocks.

## GUI behavior

The check runs outside the Qt event loop. The card shows the reviewed
configuration, hash, project folder, human-readable runtime identity, and every
observed status. A ready result unlocks the supervised reference-execution
step. Advanced approval/status artifacts remain available in internal services
but are not a beginner-facing prerequisite.

The check itself installs, repairs, prepares, and starts nothing. A missing
managed runtime is reported as **repair required**, not as an instruction to
install Docker or manually assemble Python dependencies.

## Non-mutation contract

This service does not modify WSL, a distribution, PATH, the reviewed
configuration, source meshes, run directories, or engine files. Its evidence is
one observation, so the worker re-verifies the configured launcher immediately
before computation.

See [managed Deformetrica reference runtime](MANAGED_REFERENCE_RUNTIME.md) and
[desktop reference prelaunch](REFERENCE_PRELAUNCH.md).
