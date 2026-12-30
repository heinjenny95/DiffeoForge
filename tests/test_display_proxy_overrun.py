"""A native reduction can stop well above the requested pilot display budget."""

import hashlib

import numpy as np
import pytest
from test_display_proxy import grid

from diffeoforge.desktop.display_proxy import build_display_proxy
from diffeoforge.desktop.pilot_preview import load_pilot_preview


@pytest.fixture
def stalled_reducer(monkeypatch):
    filters = pytest.importorskip("vtkmodules.vtkFiltersCore")
    attempts = []

    class Stalled(filters.vtkQuadricDecimation):
        def Update(self):
            output = self.GetOutput()
            output.ShallowCopy(self.GetInput())
            # A partial reduction can lose an extremity. Only the original
            # source is safe to use when constructing the replacement proxy.
            output.GetPoints().SetPoint(0, -100, -100, -100)
            attempts.append(output.GetNumberOfPolys())

    monkeypatch.setattr(filters, "vtkQuadricDecimation", Stalled)
    return attempts


def test_overshoot_restarts_from_verified_source_and_retains_pilot_identity(
    stalled_reducer, tmp_path,
):
    vertices, faces = grid(32)
    path = tmp_path / "surface.vtk"
    text = (
        "# vtk DataFile Version 3.0\nGrid\nASCII\nDATASET POLYDATA\n"
        f"POINTS {len(vertices)} double\n"
        + "".join(f"{x} {y} {z}\n" for x, y, z in vertices)
        + f"POLYGONS {len(faces)} {4 * len(faces)}\n"
        + "".join(f"3 {a} {b} {c}\n" for a, b, c in faces)
    )
    source = text.encode("ascii")
    path.write_bytes(source)
    preview = load_pilot_preview(path, triangle_budget=120)
    assert stalled_reducer == [len(faces)]
    assert path.read_bytes() == source
    assert preview.sha256 == hashlib.sha256(source).hexdigest()
    assert preview.source_triangle_count == len(faces)
    assert preview.geometry_is_proxy and 0 < len(preview.triangles) <= 120
    points = np.asarray(preview.vertices)
    assert np.isfinite(points).all() and np.all(points[:, 2] == 0)
    assert np.all(points.min(axis=0) >= vertices.min(axis=0))
    assert np.all(points.max(axis=0) <= vertices.max(axis=0))
    assert np.all(np.ptp(points, axis=0)[:2] > 1.5)
    cells = points[np.asarray(preview.triangles)]
    normal = np.cross(cells[:, 1] - cells[:, 0], cells[:, 2] - cells[:, 0])
    assert np.all(np.linalg.norm(normal, axis=1) > 0)


def test_overrun_still_fails_if_no_bounded_proxy_is_possible(stalled_reducer):
    vertices, faces = grid(8)
    with pytest.raises(ValueError, match="No bounded display proxy"):
        build_display_proxy(vertices, faces, budget=1)
    assert stalled_reducer == [len(faces)]


def test_empty_native_result_is_not_a_budget_overrun(monkeypatch):
    filters = pytest.importorskip("vtkmodules.vtkFiltersCore")

    class Empty(filters.vtkQuadricDecimation):
        def Update(self):
            pass

    monkeypatch.setattr(filters, "vtkQuadricDecimation", Empty)
    with pytest.raises(ValueError, match="No bounded display proxy"):
        build_display_proxy(*grid(32), budget=120)


def test_large_scan_keeps_native_input_bounded_even_on_overrun(monkeypatch, stalled_reducer):
    from diffeoforge.desktop import display_proxy

    vertices, faces = grid(90)
    original_vertices, original_faces = vertices.copy(), faces.copy()
    # Keep both the production ratio and the process memory used by this test small.
    monkeypatch.setattr(display_proxy, "_NATIVE_INPUT_LIMIT", 20_000)
    monkeypatch.setattr(display_proxy, "_PRECLUSTER_FACES", 2_000)
    proxy = build_display_proxy(vertices, faces, budget=120)
    assert len(stalled_reducer) == 1
    assert 120 < stalled_reducer[0] <= 2_000 < len(faces)
    assert proxy.source_faces == len(faces) and proxy.budget == 120
    assert "preclustered" in proxy.method
    assert 0 < len(proxy.triangles) <= 120
    assert proxy.triangles.min() >= 0 and proxy.triangles.max() < len(proxy.vertices)
    assert np.isfinite(proxy.vertices).all() and np.abs(proxy.vertices).max() <= 1
    assert np.array_equal(vertices, original_vertices)
    assert np.array_equal(faces, original_faces)


def test_large_preview_budget_never_bypasses_the_native_memory_guard(monkeypatch):
    from diffeoforge.desktop import display_proxy

    def forbidden(*args):
        pytest.fail("Native filter received an oversized input")

    vertices, faces = grid(90)
    monkeypatch.setattr(display_proxy, "_NATIVE_INPUT_LIMIT", 20_000)
    monkeypatch.setattr(display_proxy, "_PRECLUSTER_FACES", 2_000)
    monkeypatch.setattr(display_proxy, "_quadric_edge_proxy", forbidden)
    preview = build_display_proxy(vertices, faces, budget=2_001)
    assert preview.source_faces == len(faces)
    assert 0 < len(preview.triangles) <= preview.budget == 2_001
