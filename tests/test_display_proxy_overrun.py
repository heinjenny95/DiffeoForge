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
