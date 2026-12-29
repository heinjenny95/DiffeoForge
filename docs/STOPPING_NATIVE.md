# Joint stopping rules in the native optimizer

## Audited behavior of Deformetrica 4.3.0

The CPU and CUDA Python 3.8 environments used for the synthetic comparisons
both reported distribution version 4.3.0. Their source digests matched.

| Installed source | SHA-256 |
| --- | --- |
| `deformetrica/core/estimators/gradient_ascent.py` | `30c9b85d41624b67018ac31b0f7b1bd593e4c11226ceb05e6d981a0f770e7a25` |
| Dedented `inspect.getsource(GradientAscent.update)`, lines 81–189 | `4a4a368201436a40f4e4977d14763830be01345f4ba43a9c61c00b61db705aab` |
| `deformetrica/core/default.py` | `e496c54fce78b06d85e2140b4b37bb1ed326c22221e5e144fd515acce555cfc2` |

The estimator constructor uses the defaults in `core/default.py`, lines
49–64. The convergence tolerance is 1e-4. The maximum is 100 iterations,
with up to 10 line-search rounds. Initial step size is unspecified, scaling
is enabled, and shrink and expansion factors are 0.5 and 1.5. These defaults
describe the original estimator. The atlas run retains its recorded budget
and the [qualified optimizer](SAFEGUARDED_ASCENT.md).

In `GradientAscent.update`, lines 88–95 initialize the objective and two
references. Write F for the maximized sum of attachment and regularity.
The search increments its loop counter before trying proposals. Only an
accepted improvement reaches lines 156–167. Exhaustion restores the model
and leaves the loop at lines 151–154. Individual rejected trials never
trigger the convergence test. The successful proposal is installed first.
Even on the last allowed iteration the test precedes periodic output, the
callback and replacement of the previous objective at line 181.

For accepted joint update k, the implemented predicate is

```text
abs(F[k-1] - F[k]) < tolerance * abs(F[0] - F[k])
```

Equality is false. There is no test at the joint origin. At the first
strict improvement the ratio is one. A zero denominator makes the strict
comparison false and the displayed ratio unavailable. A very small nonzero
denominator is used without a floor. A product that rounds to zero still
uses the strict comparison. The displayed quotient never drives the
decision. The production profile rejects invalid arithmetic.

The original estimator assigns both references from its local starting
point on each call. A compatible DiffeoForge continuation preserves F[0]
and the accepted predecessor F[k-1]. This intentional difference allows
the same stopping question to be asked across stages. The Deformetrica
choice reproduces the mathematical test on the production trajectory.
It does not reproduce the original search, arithmetic or loop counter.

## Observation and stopping

Version 3 joint policies name a rule independently of the tolerance used
in individual initialization. Pilot fitting, individual initialization and
the pre-existing solver payloads retain their original contracts. The
native observer receives the already accepted derivative and next step
sizes before a new search can begin. It performs no likelihood evaluation,
smoothing, random draw or model update. The two Deformetrica thresholds
use separate identifiers. The standard gradient threshold is 1e-6 and
a different selected gradient threshold is tracked separately.

The gradient test uses the raw derivative of the free coordinates in
the [production formula](SAFEGUARDED_ASCENT.md). With
`M = max_i abs(g_i) max(1, abs(x_i))` and
`S = max(1, abs(F[k] - F[0]))`, it compares `M <= tolerance * S`. The
displayed measure is M/S. This predicate can already hold at the origin.
An exactly zero derivative with an unmet primary rule ends optimization
as `exact_stationarity`. A tiny nonzero derivative at a rounded optimum can
instead lead to `numerical_stagnation`. Neither creates a synthetic update.
Line-search exhaustion, insufficient numerical resolution, cancellation
and backend failure each remain distinct from a regular convergence stop.

[Morphospace stability](ATLAS_MORPHOSPACE_STOP.md) is assessed only on
the 25-step grid relative to the joint origin. It requires the complete
200- and 400-step windows, each with cohort change strictly below 1% and
maximum specimen change strictly below 2%. Diagnostic observations at
other terminal iterations cannot certify stability. The stopping table
shows unavailable entries between scheduled measurements. For the fixed
rule, the identifier contains the selected number of accepted iterations.
A budget cap in a convergence run leaves the primary criterion unset in
the terminal record unless it passed at that endpoint.

The first qualifying accepted state is retained even if the predicate
later becomes false. A successor evaluates its new primary rule at the
restored boundary wherever the required measurements exist. A prior
transient hit remains a historical observation. Only a current positive
test can stop the new stage. Missing previous objectives cannot certify a
Deformetrica hit. The CSV separates first observed from first known hits
when earlier observations are unavailable.

## Storage, recovery and timing

Each immutable state directory contains the complete native checkpoint,
including frozen parameter blocks, and a JSON description binding its
digest to the run, measurements and available field history. Keep the
whole run. Its protected inputs, configuration and retained field files
provide dependencies for re-evaluation. Multiple hits at a single step
share a state. The original, first-hit and terminal records use the same
state index. Separate successor directories preserve the source evidence.

The writer first updates the recoverable optimizer checkpoint. It then
copies and verifies the bytes in an adjacent temporary directory, flushes
the state record, and publishes the populated directory by rename. The
journal and CSV are each replaced atomically. An interrupted writer may
leave a temporary directory. Recovery uses the last complete optimizer
state and rechecks the current predicate, or verifies a committed state
whose journal publication was interrupted. Each state must agree with
its digest. A failed save is an execution error. The internal unmonitored
control retains the ordinary final checkpoint and primary decision while
omitting the additional immutable directories and secondary predicates.

Cumulative elapsed time uses the host monotonic performance counter in the
joint optimizer. The clock starts on entering the joint session, after any
individual fits. The terminal timing freezes before the mesh export.
Measurement timestamps precede publication of the associated state. Each
new immutable publication has its own duration in the journal. Observer
time includes accepted-state checks and scheduled field measurement.
Storage time covers the stopping writer, native checkpoint serialization
and inherited state verification. Nested measurements subtract already
accounted durations. Optimization time is the remaining joint elapsed
time, including ordinary loop and logging costs. These categories describe
host elapsed time. Use a separate external
clock for full process execution, startup, export and lazy analysis.
After a hard interruption only recorded times on the retained trajectory
can carry forward. Uncommitted work, downtime and intentionally repeated
work before a recovered boundary cannot be inferred from that checkpoint.

## Rechecking the implementation

The numerical criteria are fixed in the [prospective protocol](STOPPING_VALIDATION_PROTOCOL.md).
The following focused checks complement the separate native comparisons.

```sh
python -m pytest -q tests/test_reference_stopping_native.py tests/test_reference_gradient_search.py
```

To audit an installed Deformetrica environment, run the following in its
Python interpreter and compare the results with the table above.

```python
import hashlib
import inspect
import textwrap
from importlib.metadata import version
from pathlib import Path
from deformetrica.core import default
from deformetrica.core.estimators.gradient_ascent import GradientAscent

print(version("deformetrica"))
for obj in (GradientAscent, default):
    path = Path(inspect.getsourcefile(obj))
    print(path.name, hashlib.sha256(path.read_bytes()).hexdigest())
update = textwrap.dedent(inspect.getsource(GradientAscent.update))
print(hashlib.sha256(update.encode("utf-8")).hexdigest())
```
