"""Keep independent repeat scores bit-identical while sharing native query startup."""
from unittest.mock import patch

import numpy as np
import pytest

from diffeoforge import mesh_filter_worker
from diffeoforge import reference_attachment_comparison as comparison
from diffeoforge import reference_fit_search as search
from diffeoforge.mesh import TriangleMesh


@pytest.mark.parametrize('scale,tip', [(1., 2.), (.25, 1.)])
def test_two_repeat_comparison_matches_independent_queries_in_one_batch(
    monkeypatch, scale, tip
):
    vertices = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0],
                         [0, -1, 0], [0, 0, 1], [0, 0, -1]], float)
    faces = np.array([[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4],
                      [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]])
    fitted = vertices.copy() * scale
    fitted[0, 0] *= tip
    original = TriangleMesh(vertices, faces)
    result = TriangleMesh(fitted, faces)

    def independent_queries(queries):
        return [
            [search.distances_to_surface(points, v, f) for points in groups]
            for groups, v, f in queries
        ]

    # Run each repeat and direction separately, then trace the real batched dispatch.
    with patch.object(mesh_filter_worker, "run_mesh_filter",
                      wraps=mesh_filter_worker.run_mesh_filter) as dispatch:
        with monkeypatch.context() as baseline:
            baseline.setattr(search, "independent_surface_distances", independent_queries)
            expected = comparison.compare_geometry(original, result)
        assert dispatch.call_count == 4
        for call in dispatch.call_args_list:
            assert call.args == ("distances",)
            assert "batch_size" not in call.kwargs
            assert len(call.kwargs["points"]) == comparison.SAMPLES

        dispatch.reset_mock()
        actual = comparison.compare_geometry(original, result)
        dispatch.assert_called_once()
        assert dispatch.call_args.args == ("distances",)
        batch = dispatch.call_args.kwargs
        assert batch["batch_size"] == 2
        assert len(batch["points_0"]) == len(batch["points_1"]) == 2 * comparison.SAMPLES
    assert actual == expected
    assert len(actual['repeats']) == 2
    assert np.array_equal(original.vertices, vertices)
    assert np.array_equal(result.vertices, fitted)
