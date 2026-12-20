"""The guarded Current worker uses the unchanged binary64 objective."""

import ast

import numpy as np
import pytest

from diffeoforge.reference_varifold import CURRENT_SOURCE


def adapter():
    ns = {}
    tree = ast.parse(CURRENT_SOURCE, feature_version=(3, 8))
    exec(compile(tree, "fused_varifold.py", "exec"), ns)
    return ns


@pytest.mark.parametrize("scale", [0.03, 1., 15.])
@pytest.mark.parametrize("same", [True, False])
def test_current_full_gradient_includes_moving_normals_and_self(scale, same):
    torch = pytest.importorskip("torch")
    rng = torch.Generator().manual_seed(523)

    def geometry(n, grad):
        v = torch.randn(n, 3, 3, generator=rng, dtype=torch.float64, requires_grad=grad)
        a, b, c = v.unbind(1)
        return v, ((a + b + c) / 3, torch.cross(b - a, c - a, dim=1) / 2)

    points, src = geometry(11, True)
    tgt = src if same else geometry(7, False)[1]
    gamma = torch.tensor([scale], dtype=torch.float64)

    def moments(g, x, y, u, v, device_id):
        assert device_id == -1
        d = x[:, None, :] - y[None, :, :]
        weights = torch.exp(-g * d.square().sum(2))
        return torch.cat((weights @ v, ((weights * (u @ v.T))[:, :, None] * d).sum(1)), 1)

    product = adapter()["current_product"](torch, moments)
    actual = product(*src, *tgt, gamma, same)
    x, nx = src
    y, ny = tgt
    distances = (x[:, None, :] - y[None, :, :]).square().sum(2)
    expected = ((nx @ ny.T) * torch.exp(-gamma * distances)).sum()
    assert torch.allclose(actual, expected, rtol=2e-14, atol=2e-14)
    dx, = torch.autograd.grad(-3.7 * actual, points, retain_graph=True)
    ref, = torch.autograd.grad(-3.7 * expected, points)
    assert torch.allclose(dx, ref, rtol=2e-12, atol=2e-12)


def test_ranges_cover_close_pairs_in_both_directions_even_for_partial_tiles():
    ns = adapter()
    rng = np.random.default_rng(108)
    x, y = rng.normal(size=(263, 3)), rng.normal(size=(127, 3))
    x[-1] += 100
    y[-1] -= 200
    a, b = ns["tiles"](x, 5), ns["tiles"](y, 4)
    gamma = 900.
    plan = ns["schedule"](a, b, gamma)
    assert plan is not None
    assert ns["schedule"](a, b, .000001) is None
    assert all(t.dtype == np.int32 for t in plan)
    for left, right, X, Y, (bounds, ends, ranges) in [
        (a, b, x, y, plan[:3]), (b, a, y, x, plan[3:])
    ]:
        mask = np.zeros((len(X), len(Y)), dtype=bool)
        start = 0
        for (i, j), end in zip(bounds, ends, strict=True):
            assert end > start
            for k, stop in ranges[start:end]:
                assert 0 <= k < stop <= len(Y) and not mask[i:j, k:stop].any()
                mask[i:j, k:stop] = True
            start = end
        dist2 = ((X[left[0]][:, None, :] - Y[right[0]][None, :, :])**2).sum(2)
        assert not mask.all() and (gamma * dist2[~mask] > 81).all()


def test_sparse_fallback_recomputes_uncertain_rows_in_original_order():
    torch = pytest.importorskip("torch")
    ns = adapter()
    rng = np.random.default_rng(138)
    x, y, u, v = (torch.from_numpy(rng.normal(size=(n, 3))) for n in (4123, 4300, 4123, 4300))
    # Separate two clouds so that the schedule has genuinely distant blocks.
    x[2048:] += 30.
    y[2048:] += 30.
    g = torch.tensor([200.], dtype=torch.float64)
    calls = []

    def spy(g, a, b, c, d, *, device_id, ranges=None):
        calls.append(len(a))
        if ranges is not None:
            result = torch.cat((a + 9, c + 9), 1)
            result[(a[:, 0] == x[11, 0]) | (a[:, 0] == x[27, 0]), 3] = 1.e-28
            result[a[:, 0] == x[3801, 0], 1] = 0.
            return result
        assert torch.equal(a, x[[11, 27, 3801]])
        assert torch.equal(b, y) and torch.equal(d, v)
        return torch.cat((a + 9, c + 9), 1)

    rows = ns["current_rows"](torch, spy, g, x, u, y, v, False)
    assert calls == [len(x), 3]
    assert torch.equal(rows, torch.cat((x + 9, u + 9), 1))


def test_flow_scratch_remains_bounded_and_device_aware(monkeypatch):
    from types import SimpleNamespace

    torch = pytest.importorskip("torch")
    gpu = SimpleNamespace(total_memory=4 * 1024**3)
    monkeypatch.setattr(torch.cuda, "get_device_properties", lambda device: gpu)
    module = adapter()
    assert not module["skew"](450_000, 1700)
    gpu.total_memory = 16 * 1024**3
    assert module["skew"](450_000, 1700)
    assert not module["small_skew"](450_000, 1700)
    assert not module["skew"](900_000, 1700)
    assert not module["skew"](450_000, 450_000)
