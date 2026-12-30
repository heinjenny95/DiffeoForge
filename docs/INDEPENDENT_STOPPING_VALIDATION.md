# Independent stopping and saved states | Synthetic qualification

## Scope and versions

The [prospective protocol](STOPPING_VALIDATION_PROTOCOL.md) was recorded
in `c2f625e`. The reference was `ba2304f` (executable tree of `9b1f86b`).
The final full suites and the additional open-ended default series used
`3684253a5d4906690d63394ed951266619c683ff`. The long paired runs began
during integration, before the final GUI and default changes. They used
explicit stopping rules and the same qualified arithmetic. The paired
script retains a finite budget for its explicitly capped stability case.
The final default was tested in a separate series.

The retained four-surface synthetic direct atlas used 162 vertices and
320 triangles per surface, 36 initial controls, ten integration points,
binary64 arithmetic and a single host math thread. The two attachments
and two backends are separate comparisons. The native runtime used
Deformetrica 4.3.0, Python 3.8.20, Torch 1.6.0 and PyKeOps 1.4.1 on an
AMD Ryzen 9 7950X or an RTX 4080 via WSL2. No biological data entered
these comparisons.

## Decisions and endpoints

| Attachment | Relative gain 1e-4 | Relative gain 1e-6 | Short window alone | Both windows | Scaled gradient at both |
| --- | ---: | ---: | ---: | ---: | ---: |
| Current | 19 | 227 | 475 | 925 | 0.00199182 |
| Varifold | 22 | 249 | 475 | 925 | 0.00201940 |

These are first qualifying accepted indices. CPU and CUDA agreed on
the indices in this experiment. The default gradient threshold of 1e-6
was still unmet at 926 on the main controls. Record that comparison as
censored. A separate custom threshold, stationary inputs and small
translations exercised actual gradient hits. On CPU the Current cohort
change over 400 updates was 1.048290% at 900 and 0.999941% at 925.
Use the unrounded measurement to decide. Other hardware and datasets can
move this crossing.

The independent replay used the installed Deformetrica comparison, the
stored accepted gains and objectives, coordinate-wise derivative checks
and direct Gaussian contractions of momentum differences. All 45,182
objective decisions and 32,588 gradient decisions matched. Dividing first
would have changed 116 deliberately constructed objective decisions across
the two tolerances. The original decision on the modern trajectory does not
reconstruct historical optimizer behaviour.

The frozen and current runs agreed at the supported stability endpoint.
Additional CPU controls used the frozen optimizer at fixed counts equal
to the observed relative-gain crossings. The monitored long controls
continued to 926. Fixed-budget pairs ended at 926 on CPU and 32 on CUDA.

All 24 principal pairs matched for accepted search prefixes, numeric
checkpoint blocks and the selected endpoint. Within the same environment,
1,152 native and 380 derived scientific file comparisons were byte-exact.
This includes the reconstructions, PCA where defined, distance matrix,
neighbour sets and surface quality measurements. The counts cover paired
files and exclude administrative metadata. We checked the recorded trial
numbers and accepted search decisions. Complete rejected parameter
vectors were unavailable.

Peak absolute differences in independent reductions were about 3.15e-14
percentage points for stability, 6.94e-17 for pairwise distances, 8.95e-16 for
sign-aligned PCA scores and 1.91e-17 for point-to-surface distances.
The comparison uses score Gram matrices for tied eigenspaces.
These values were within the prespecified 1e-10 scaled bound. This
agreement concerns the same endpoint. Between the first
Current relative-gain hit at 1e-4 and stability, the first component's
share of variance changed from 96.73% to 96.00% in the CPU control.

In six additional translated-surface pairs, the standard gradient rule
was met after a positive number of updates. At the smaller amplitude,
both devices and both attachments first met it at 1. The fixed control
accepted another step before reporting numerical stagnation at 2.
On identical curved surfaces the fixed control stopped at 0 on both
devices. The CPU derivative was small but nonzero and the search
stagnated. CUDA recorded exact stationarity. These different numerical
states justify separate terminal reasons.

## Default, continuation and faults

In 20 additional CPU runs with the final default, selecting stability
implicitly or explicitly and continuing through a change to stability
gave the same 925 accepted decisions and 926 observations per attachment.
Explicit caps at 32 still stopped at 32. Adding 300 without changing the
rule stopped at 332. The gradient and both relative-gain definitions
remained observable in the open-ended run. Source files with a saved
bounded policy retained their meaning.

All 16 directed rule transitions per attachment were exercised on CPU.
The initial joint reference followed the preparatory fit. Direct and
individual-fit controls were compared within initialization. In 42
interrupted and resumed cases, the final retained values agreed with
the corresponding continuous controls. Faults included signals around
checkpoint and snapshot writes, abrupt exit and simulated ENOSPC. The
CPU interruption series was repeated after correcting the host handling
of an unfinished live CSV. Physical power loss and a real disk filling
to capacity were outside these experiments.

## Resource observations

Four matched pairs per device ran for 32 steps, reversing order for
each attachment. The paired difference in time attributed to observation
and storage ranged from 2.64 to 3.88 ms per accepted step on CPU and
5.31 to 7.04 ms on CUDA. These short runs include publication costs.
The complete execution differences ranged from -0.53 to 0.23 s on CPU
and -0.52 to 1.23 s on CUDA. Concurrent load and storage differences
preclude claims about speedups. The four CPU process high-water
differences ranged from -1.71 to 2.79 MiB. On CUDA they ranged from
-0.72 to 0.21 MiB. Global device peaks differed by -3 to 3 MiB at
approximately 100 ms sampling. This is insufficient to resolve the
observer's own device allocation. The monitored output was about 68 kB
larger in these pairs. The five stored states in each 926-step control
totalled about 184 KiB. Median on-demand analysis times across the 12
paired endpoints were 4.36 s on CPU and 4.79 s on CUDA. Write times
varied under load. One CUDA control took 21 s to publish its last state.

## Full regression and interpretation

| Host or supplementary run | Passed | Skipped |
| --- | ---: | ---: |
| Windows 11 full repeat | 6,752 | 23 |
| Ubuntu 24.04.3 under WSL2 | 6,737 | 38 |
| Pinned native tests | 226 | 0 |
| Qt-free Windows and Ubuntu | 1 each | 0 |

One earlier Windows run of the same revision failed in the existing
pilot guard while replacing `best-latest.json`. A controlled open reader
reproduced WinError 5. The guard reported the persistence failure and
preserved the previous verified pointer. The original lock owner is
unknown. Fifty isolated repetitions and the full Windows repeat passed.
This operational risk remains. Exclude failed runs from scientific use.

**Subsequent Windows regression check.** Newly generated guarded pilot
candidates with `guard_pointer_policy` set to `atomic-windows-retry-v1`
retry the atomic replacement of the same synchronized pointer for Windows
errors 5, 32 and 33. The delays total at most 1.81 seconds. A persistent
lock still ends the attempt with a recorded failure and leaves the previous
pointer intact. Earlier prepared runs keep their original code. This retry
does not re-evaluate the objective or restore an optimizer. See
[`test_guard_pointer_publication.py`](../tests/test_guard_pointer_publication.py).

Use [the configuration and interpretation guide](INDEPENDENT_STOPPING.md)
and [the saved-state procedure](SNAPSHOT_ANALYSIS.md) with the complete
run and trusted inputs. Keep each data and initialization combination
separate. Further compatible iterations may be needed for criteria still
unreached when stability occurs. Reassess anatomy and scientific
sensitivity on biological data before drawing biological conclusions.
