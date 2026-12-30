"""Compare complete reports with the original independently launched queries."""

from types import SimpleNamespace

import numpy as np
import pytest
from test_shape_descriptor import cube

from diffeoforge import mesh_filter_worker as worker
from diffeoforge import pilot_regions as regions
from diffeoforge import reference_attachment_comparison as attachment
from diffeoforge import reference_fit_search as search
from diffeoforge.regional_protected_capture import patch_capture_width


def _separate(requests):
    return [search.grouped_surface_distances(groups, vertices, faces)
            for groups, vertices, faces in requests]


@pytest.mark.parametrize("kind", ["screen", "ordinary", "patch", "free"])
def test_worker_reuse_keeps_original_and_reverse_reports_exact(monkeypatch, kind):
    v, f = cube()
    v = np.asarray(v, float)
    f = np.asarray(f, int)
    w = v * [1.01, .98, 1.03] + [.02, .04, .02]
    original = SimpleNamespace(vertices=v, triangles=f)
    fitted = SimpleNamespace(vertices=w, triangles=f)
    marks = [dict(center=p.tolist(), radius=.18) for p in v[f[:2]].mean(axis=1)]
    checks = {
        "screen": lambda: search.surface_fit(original, fitted),
        "ordinary": lambda: attachment.compare_geometry(original, fitted),
        "patch": lambda: regions.measure(original, fitted, marks),
        "free": lambda: patch_capture_width(w, f, v, f, np.arange(len(f)) < 2, marks),
    }
    sizes = []
    native = worker.run_mesh_filter

    def trace(operation, **arrays):
        sizes.append(arrays.get("batch_size", 1))
        return native(operation, **arrays)

    monkeypatch.setattr(worker, "run_mesh_filter", trace)
    with monkeypatch.context() as legacy:
        legacy.setattr(search, "independent_surface_distances", _separate)
        expected = checks[kind]()
    assert sizes == [1, 1]
    sizes.clear()
    assert checks[kind]() == expected
    assert sizes == [2]


def test_empty_reverse_direction_stays_unmeasured():
    v, f = cube()
    v, f = np.asarray(v, float), np.asarray(f, int)
    original = SimpleNamespace(vertices=v, triangles=f)
    fitted = SimpleNamespace(vertices=v + [10., 0, 0], triangles=f)
    region = dict(center=v[f[0]].mean(axis=0).tolist(), radius=.01)
    result, = regions.measure(original, fitted, [region])
    for repeat in result["repeats"]:
        assert repeat["forward_count"] == 2048 and repeat["original_to_fit_p95"] > 0
        assert repeat["reverse_count"] == 0 and repeat["fit_to_original_p95"] is None

    from copy import deepcopy

    global_fit = dict(repeats=[dict(p95=1, p99=1, regional_tail=1)] * 2)
    nearer = deepcopy(result)
    for r in nearer["repeats"]:
        r["original_to_fit_p95"] *= 0.5
        r["original_to_fit_p99"] *= 0.5
    assert regions.comparison([result], [nearer], global_fit, global_fit) == "unclear"
    assert regions.comparison([nearer], [result], global_fit, global_fit) == "regression"
