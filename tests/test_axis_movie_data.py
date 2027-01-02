"""PC movie clocks, display vertex correspondence and export source integrity."""

import json

import numpy as np
import pytest

pytest.importorskip("vtk")
pytest.importorskip("PySide6")

from diffeoforge.desktop.axis_movie_data import FPS, SCORES, read_axis_movie
from diffeoforge.mesh import write_vtk_polydata
from diffeoforge.pca_media import _record

_GRID = np.linspace(-2, 2, 17)
_MEAN = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
_FULL = [[0, 1, 2], [0, 2, 3]]
_IDS = [3, 0, 2]


def _shape(sd):
    # A nonlinear path distinguishes sample interpolation from endpoint blending.
    return _MEAN + sd**2 * np.arange(4)[:, None] * [0.0, 0.0, 0.25]


def _fixture(tmp_path, error=None):
    run, base = tmp_path / "run", tmp_path / "media"
    native = base / "native-display-samples"
    run.mkdir()
    (native / "source").mkdir(parents=True)
    (native / "output").mkdir()
    write_vtk_polydata(run / "mean-momenta.vtk", _MEAN, _FULL)
    for direction, sd in (("plus", 2), ("minus", -2)):
        write_vtk_polydata(run / f"pc-0002-{direction}.vtk", _shape(sd), _FULL)
    write_vtk_polydata(native / "source/estimated-template.vtk", _MEAN[_IDS], [[0, 1, 2]])
    for i, sd in enumerate(_GRID):
        coords = _shape(sd)[_IDS]
        if error == "anchor" and i == 8:
            coords[0, 0] += 0.01
        write_vtk_polydata(
            native / f"output/Shooting_{17 + i}__endpoint.vtk",
            coords,
            [[0, 1, 2]],
            reverse_winding=error == "winding" and i == 7,
        )
    receipt = {
        "return_code": 0,
        "components": [1, 2],
        "samples_per_axis": 17,
        "precision": "float64",
        "anchor_tolerance": 1e-14,
        "sd_coordinates": _GRID.tolist(),
    }
    if error == "grid":
        receipt["sd_coordinates"][4] += 0.1
    if error == "tolerance":
        receipt["anchor_tolerance"] = 1e6
    (native / "samples.json").write_text(json.dumps(receipt))
    render = {
        "components": [1, 2],
        "samples_per_axis": 17,
        "sd_sample_spacing": 0.25,
        "movie_frames": 128,
        "movie_fps": 12,
        "display_vertices": 3,
        "source_vertices": 4,
        "display_triangles": 1,
        "camera_bounds": [0, 1, 0, 1, 0, 4],
        "displacement_range": [0, 1 if error == "range" else 3],
    }
    (base / "rendering.json").write_text(json.dumps(render))
    np.save(base / "proxy-source-vertex-ids.npy", [3, 0, 0] if error == "ids" else _IDS)
    records = {p.relative_to(base).as_posix(): _record(p) for p in base.rglob("*") if p.is_file()}
    return base, records, run, [_record(p) for p in run.glob("*.vtk")], 2


def test_native_clock_interpolation_and_vertex_mapped_colours(tmp_path):
    from matplotlib import colormaps

    movie = read_axis_movie(*_fixture(tmp_path))
    movie.verify()
    assert FPS == 12 and len(SCORES) == 128
    np.testing.assert_array_equal(movie.center, [0.5, 0.5, 2])
    assert movie.limit == 3 and movie.scale == 4
    for frame, score in ((0, -2), (64, 0), (127, 2)):
        assert SCORES[frame] == score
        np.testing.assert_array_equal(movie.layer(frame).vertices, _shape(score)[_IDS])
    layer = movie.layer(9)
    expected = ((41 * _shape(-2) + 8 * _shape(-1.75)) / 49)[_IDS]
    np.testing.assert_allclose(layer.vertices, expected)
    np.testing.assert_array_equal(layer.indices, [[0, 1, 2]])
    magnitude = np.linalg.norm(expected - _MEAN[_IDS], axis=1).mean() / 3
    np.testing.assert_array_equal(layer.face_colors, colormaps["viridis"]([magnitude], bytes=True))
    with pytest.raises(IndexError):
        movie.layer(-1)


@pytest.mark.parametrize("error", ["grid", "winding", "anchor", "tolerance", "ids", "range"])
def test_malformed_path_cannot_be_animated(tmp_path, error):
    with pytest.raises(ValueError):
        read_axis_movie(*_fixture(tmp_path, error))


def test_changed_intermediate_sample_invalidates_live_data_and_export(tmp_path):
    args = _fixture(tmp_path)
    movie = read_axis_movie(*args)
    sample = args[0] / "native-display-samples/output/Shooting_21__endpoint.vtk"
    sample.write_bytes(sample.read_bytes().replace(b"ASCII", b"XXXXX"))
    with pytest.raises(ValueError, match="changed"):
        movie.verify()
    with pytest.raises(ValueError, match="changed"):
        read_axis_movie(*args)
