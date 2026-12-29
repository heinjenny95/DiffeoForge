"""Read-only GradientAscent step diagnostics for unrounded CPU Current evaluations.

Re-evaluate the same three parameter states on each nested time grid. Never use
rounded log entries or separately fitted endpoints as substitutes. This does
not alter the optimizer, qualify a pilot, or predict subsequent search rounds.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypeVar

State = TypeVar("State")


@dataclass(frozen=True)
class StepEvaluation:
    timepoints: int
    gain: float
    threshold: float
    decision: Literal["reject", "continue", "tolerance_threshold"]


@dataclass(frozen=True)
class GridSensitivity:
    evaluations: tuple[StepEvaluation, ...]

    @property
    def decision_changed(self) -> bool:
        return len({row.decision for row in self.evaluations}) > 1


def compare_step(
    timepoints: int,
    log_likelihood: Callable[[State, int], float],
    *,
    initial: State,
    previous: State,
    proposal: State,
    tolerance: float,
) -> GridSensitivity:
    """Compare acceptance and the strict native tolerance test at n, 2n−1, 4n−3."""
    if type(timepoints) is not int or timepoints < 2:
        raise ValueError("The time grid needs at least two points")
    if isinstance(tolerance, bool) or not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("A positive finite convergence tolerance is required")
    rows = []
    for count in (timepoints, 2 * timepoints - 1, 4 * timepoints - 3):
        values = [log_likelihood(state, count) for state in (initial, previous, proposal)]
        if any(isinstance(v, bool) or not math.isfinite(v) for v in values):
            raise ValueError("Expected finite log likelihoods on every grid")
        start, before, after = map(float, values)
        gain = after - before
        threshold = tolerance * abs(after - start)
        if not math.isfinite(gain) or not math.isfinite(threshold):
            raise ValueError("Nonfinite step gain or threshold")
        if gain <= 0:
            decision = "reject"
        elif gain < threshold:
            decision = "tolerance_threshold"
        else:
            decision = "continue"
        rows.append(StepEvaluation(count, gain, threshold, decision))
    return GridSensitivity(tuple(rows))
