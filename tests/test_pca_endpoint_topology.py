"""Synthetic PCA Shooting results must preserve the atlas vertex correspondence."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from test_reference_pca import _completed_reference_run

from diffeoforge import reference_pca_deformations as deformation
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata
from diffeoforge.reference_pca import read_deformetrica_momenta, write_reference_pca_bundle


@pytest.fixture(scope="module")
def design(tmp_path_factory):
    run = _completed_reference_run(tmp_path_factory.mktemp("synthetic-pca"))
    return deformation.create_reference_pca_deformation_design(
        run, pca_bundle=write_reference_pca_bundle(run), components=1,
    )


def _geometry(template, change):
    vertices = np.asarray(template.vertices) + [0.1, 0.2, 0.3]
    triangles = list(template.triangles)
    a, b, c = triangles[0]
    if change == "diagonal":
        # Flip the shared diagonal b-c of two adjacent triangles to a-d.
        i = next(i for i, face in enumerate(triangles) if i and {b, c} <= set(face))
        (d,) = set(triangles[i]) - {b, c}
        triangles[0], triangles[i] = (a, b, d), (a, d, c)
    elif change == "reorder":
        triangles.reverse()
    elif change == "rotate":
        triangles[0] = (b, c, a)
    elif change == "reverse":
        triangles[0] = (a, c, b)
    elif change == "extra-point":
        vertices = np.vstack([vertices, [1.0, 0.0, 0.0]])
    elif change == "missing-face":
        triangles.pop()
    else:
        assert change == "coordinates"
    return vertices, triangles


def _execute(design, destination, monkeypatch, change="coordinates"):
    monkeypatch.setattr(deformation, "ensure_launcher_available", lambda _: None)
    precision = json.loads((design / deformation.DESIGN_NAME).read_text(encoding="utf-8"))[
        "runtime"]["precision"]

    def shoot(_argv, *, cwd, **_kwargs):
        root = Path(cwd)
        template = read_vtk_polydata(root / "source/estimated-template.vtk")
        fields = read_deformetrica_momenta(root / "source/endpoint-momenta.txt")
        count = deformation._number_of_time_points(root / "engine/model.xml")
        for index, field in enumerate(fields):
            grid = dict(
                times=np.linspace(0, 1, count).tolist(), timepoints=count,
                exported_time=1, precision=precision,
                momenta_sha256=hashlib.sha256(field.astype(precision).tobytes()).hexdigest(),
            )
            (root / f"output/Shooting_{index}__grid.json").write_text(json.dumps(grid))
            write_vtk_polydata(
                root / f"output/Shooting_{index}__endpoint.vtk",
                *_geometry(template, change if index == 1 else "coordinates"),
            )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    return deformation.execute_reference_pca_deformation_design(
        design, destination, process_runner=shoot
    )


def test_cpu_override_stops_shooting_before_publishing(tmp_path, monkeypatch, design):
    monkeypatch.setenv("MKL_DEBUG_CPU_TYPE", "5")
    target = tmp_path / "axis"
    with pytest.raises(ConfigurationError, match="MKL_DEBUG_CPU_TYPE"):
        _execute(design, target, monkeypatch)
    assert not target.exists()
    assert not list(tmp_path.glob(".axis.tmp-*"))


@pytest.mark.parametrize(
    "change", ["diagonal", "reorder", "rotate", "reverse", "extra-point", "missing-face"]
)
def test_incompatible_axis_is_never_published(tmp_path, monkeypatch, design, change):
    target = tmp_path / "axis"
    with pytest.raises(deformation.ReferencePCADeformationExecutionError, match="topology"):
        _execute(design, target, monkeypatch, change)
    assert not target.exists()
    assert not list(tmp_path.glob(".axis.tmp-*"))


@pytest.mark.parametrize("change", ["coordinates", "diagonal", "reverse", "replace-basis"])
def test_endpoint_reopen_checks_against_bound_template(tmp_path, monkeypatch, design, change):
    root = _execute(design, tmp_path / "result", monkeypatch)
    manifest = root / deformation.RESULT_NAME
    result = json.loads(manifest.read_text(encoding="utf-8"))
    template = read_vtk_polydata(root / "source/estimated-template.vtk")
    mean = read_vtk_polydata(root / result["endpoints"][0]["path"])
    assert mean.vertices != template.vertices and mean.triangles == template.triangles
    if change == "coordinates":
        assert deformation.verify_reference_pca_deformation_result(root) == result
        return

    # Even freshly sealed endpoint records, inventory and sidecar cannot authorize
    # a different triangulation or supply a replacement for the verified template.
    paths = {result["endpoints"][0]["path"]}
    if change == "replace-basis":
        paths.update(e["path"] for e in result["endpoints"])
        paths.add("source/estimated-template.vtk")
        change = "diagonal"
    for relative in paths:
        path = root / relative
        path.unlink()
        write_vtk_polydata(path, *_geometry(template, change))
        for record in [*result["artifacts"], *result["endpoints"]]:
            if record["path"] == relative:
                record.update(sha256=sha256_file(path), bytes=path.stat().st_size)
    manifest.write_text(json.dumps(result), encoding="utf-8")
    (root / deformation.RESULT_SIDECAR).write_text(
        f"{sha256_file(manifest)}  {manifest.name}\n", encoding="ascii"
    )
    with pytest.raises(deformation.ReferencePCADeformationError, match="topology|template"):
        deformation.verify_reference_pca_deformation_result(root)


@pytest.mark.parametrize("change", ["coordinates", "diagonal", "reverse", "extra-point"])
def test_media_correspondence_uses_ordered_faces_and_point_count(tmp_path, change):
    pytest.importorskip("vtk")
    from diffeoforge.analysis.pca_media_rendering import read_mesh, topology

    vertices = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
    source = write_vtk_polydata(tmp_path / "source.vtk", vertices, [(0, 1, 2), (1, 3, 2)])
    endpoint = write_vtk_polydata(
        tmp_path / "endpoint.vtk", *_geometry(read_vtk_polydata(source), change)
    )
    reference = topology(read_mesh(source))
    assert reference.matches(topology(read_mesh(endpoint))) == (change == "coordinates")
