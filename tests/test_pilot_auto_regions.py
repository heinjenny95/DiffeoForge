"""Full-surface proposals are reproducible, material-bound and never an approval."""

from importlib.util import find_spec
from types import SimpleNamespace

import numpy as np
import pytest

from diffeoforge import pilot_auto_regions as auto
from diffeoforge import pilot_regions
from diffeoforge.mesh_filter_worker import mesh_filter_cancellation
from diffeoforge.pilot_adaptive_run import has_bidirectional_baseline, supports_material_terms
from diffeoforge.reconstruction_feedback import bind

NATIVE = pytest.mark.skipif(find_spec("pymeshlab") is None, reason="MeshLab required")


def _mesh(*peaks, n=81):
    line = np.linspace(0, 1, n)
    x, y = (a.ravel() for a in np.meshgrid(line, line))
    z = np.zeros_like(x)
    for centre in peaks:
        z += 0.06 * np.exp(-((x - centre) ** 2 + (y - 0.5) ** 2) / 0.0025)
    i = np.arange(n * n).reshape(n, n)[:-1, :-1].ravel()
    faces = np.vstack(
        (np.column_stack((i, i + 1, i + n)), np.column_stack((i + 1, i + n + 1, i + n)))
    )
    return SimpleNamespace(vertices=np.column_stack((x, y, z)), triangles=faces, sha256="b" * 64)


def _detect(a, b, tol=0.005):
    return auto.detect(a, b, source_sha256="a" * 64, reconstruction_sha256=b.sha256, tolerance=tol)


@NATIVE
def test_both_directions_material_identity_and_independent_measurements():
    original, reconstruction = _mesh(0.23), _mesh(0.77)
    marks = _detect(original, reconstruction)
    assert marks == _detect(original, reconstruction)
    assert len(marks) == 2
    assert supports_material_terms({"symptom": "detail"}, marks)
    left, right = sorted(marks, key=lambda mark: mark["center"][0])
    assert np.linalg.norm(np.subtract(left["center"], right["center"])) > (
        left["radius"] + right["radius"]
    )
    for row, x in ((left, 0.23), (right, 0.77)):
        assert abs(row["center"][0] - x) < 0.02
        assert row["version"] == pilot_regions.EDIT_VERSION
        assert row["source_sha256"] == "a" * 64
        assert row["purpose"] == "problem" and row["symptom"] == "detail"
        assert row["reconstruction"] == bind(row, reconstruction)
    measured = pilot_regions.measure(original, reconstruction, marks)
    assert has_bidirectional_baseline(marks, measured)
    assert all(
        max(r["original_to_fit_p95"], r["fit_to_original_p95"]) > 0.01
        for m in measured
        for r in m["repeats"]
    )


@NATIVE
def test_no_patch_for_agreement_tiny_gap_or_isolated_vertex_error():
    original, reconstruction = _mesh(), _mesh()
    assert not _detect(original, reconstruction)
    reconstruction.vertices[:, 2] += 0.001
    assert not _detect(original, reconstruction)
    reconstruction.vertices[len(reconstruction.vertices) // 2, 2] = 0.08
    assert not _detect(original, reconstruction)


def test_repeated_support_is_required_and_only_three_separate_areas_are_kept(monkeypatch):
    def errors(queries):
        return [[samples[:, 2] for samples in groups] for groups, _, _ in queries]

    original, reconstruction = _mesh(0.1, 0.35, 0.65, 0.9), _mesh()
    monkeypatch.setattr(auto, "independent_surface_distances", errors)
    assert len(_detect(original, reconstruction)) == 3

    def unstable(queries):
        result = errors(queries)
        result[0][1] = np.zeros_like(result[0][1])
        return result

    monkeypatch.setattr(auto, "independent_surface_distances", unstable)
    assert not _detect(original, reconstruction)


def test_no_patch_if_only_one_surface_is_present_in_the_brush(monkeypatch):
    original, reconstruction = _mesh(0.5), _mesh()
    reconstruction.vertices[:, 0] += 2
    monkeypatch.setattr(
        auto,
        "independent_surface_distances",
        lambda queries: [[samples[:, 2] for samples in groups] for groups, _, _ in queries],
    )
    assert not _detect(original, reconstruction)


def test_source_and_reconstruction_use_independent_mesh_indices(monkeypatch):
    a, b = _mesh(0.5), _mesh(n=53)
    monkeypatch.setattr(
        auto,
        "independent_surface_distances",
        lambda queries: [[samples[:, 2] for samples in groups] for groups, _, _ in queries],
    )
    [mark] = _detect(a, b)
    assert mark["reconstruction"] == bind(mark, b)
    assert mark["reconstruction"]["topology_sha256"] != bind(mark, a)["topology_sha256"]


def test_cancellation_and_bad_tolerance_never_produce_a_suggestion():
    shape = _mesh()
    with mesh_filter_cancellation(lambda: True), pytest.raises(InterruptedError):
        _detect(shape, shape)
    with pytest.raises(ValueError, match="tolerance"):
        _detect(shape, shape, float("nan"))
    shape.triangles[0, 0] = -1
    with pytest.raises(ValueError, match="triangles"):
        _detect(shape, shape)
