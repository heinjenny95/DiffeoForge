"""Only grid capacity can select the complete direct reduction automatically."""

from types import SimpleNamespace

import numpy as np
import pytest

from diffeoforge import reference_grid_guard as guard


class Array:
    def __init__(self, value):
        self.data = np.asarray(value, dtype=float)

    def detach(self):
        return self

    def numpy(self):
        return self.data

    def __float__(self):
        return float(self.data)


def test_combined_grid_and_extreme_sizes_checked_before_allocation():
    a = guard.bounds([[0., 0., 0.], [1., 1., 1.]])
    b = guard.bounds([[190., 190., 190.], [191., 191., 191.]])
    assert guard.direct_reason(a, a, [guard.MAX_FACES, 1], 1.) is None
    assert guard.direct_reason(b, b, [1, 1], 1.) is None
    assert "combined" in guard.direct_reason(a, b, [1, 1], 1.)
    assert "triangle" in guard.direct_reason(a, a, [1, guard.MAX_FACES + 1], 1.)
    extreme = guard.bounds([[2**20 - 10.] * 3])
    assert "combined" in guard.direct_reason(a, extreme, [1, 1], 1.)
    assert "scaled" in guard.direct_reason(a, a, [1, 1], 1.e-9)
    with pytest.raises(ValueError):
        guard.bounds([[np.nan, 2, 1]])
    with pytest.raises(ValueError):
        guard.direct_reason(a, a, [1, 1], 0.)
    with pytest.raises(ValueError):
        guard.direct_reason(a, a, [0, 1], 1.)


def test_direct_trial_then_grid_restores_matching_norm_and_cache():
    t = SimpleNamespace(points=np.eye(3), connectivity=np.array([[0, 1, 2]]))
    k = SimpleNamespace(kernel_width=1.)
    events, calls = [], []

    def calculator(key, norm, value):
        def calc(points, source, target, kernel):
            assert source is t and target is t and kernel is k
            calls.append(key)
            if target._df_target is not None:
                assert target._df_target[0] == key
            target._df_target = key, t.points.copy(), t.connectivity.copy(), None, norm
            return Array(value)
        return calc

    direct = calculator("direct", 2., .1)
    trial = guard.guarded_varifold(
        direct, calculator("grid", 3., .2), lambda _, label, reason: events.append(label),
    )
    for n in (1, 1000, 1, 1000):
        trial(Array(np.eye(3)*n), t, t, k)
        assert t._df_target[-1] == (3. if n == 1 else 2.)
    assert events == calls == ["grid", "direct", "grid", "direct"]
    k.kernel_width = .5
    with pytest.raises(ValueError, match="width changed"):
        trial(Array(np.eye(3)), t, t, k)
    k.kernel_width = 1.
    t.points[0, 0] += .1
    with pytest.raises(ValueError, match="Fixed surface"):
        trial(Array(np.eye(3)), t, t, k)

    near = guard.guarded_varifold(direct, calculator("grid", 3., 1.e-15), lambda *_: None)
    assert float(near(Array(np.eye(3)), t, t, k)) == .1
    assert calls[-2:] == ["grid", "direct"]
    old = t._df_target
    fail = guard.guarded_varifold(direct, calculator("grid", 3., np.nan), lambda *_: None)
    with pytest.raises(FloatingPointError):
        fail(Array(np.eye(3)), t, t, k)
    assert calls[-1] == "grid" and t._df_target is old
    for norm, value in [(0., .1), (-1., .1), (2., -.01), (np.inf, .1)]:
        fail = guard.guarded_varifold(
            direct, calculator("grid", norm, value), lambda *_: None,
        )
        with pytest.raises(FloatingPointError):
            fail(Array(np.eye(3)), t, t, k)
        assert calls[-1] == "grid" and t._df_target is old
