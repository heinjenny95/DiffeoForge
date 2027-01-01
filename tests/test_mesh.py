from __future__ import annotations

import struct
from pathlib import Path

import pytest

from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import (
    inspect_vtk,
    read_vtk_arrays_with_metadata,
    read_vtk_points,
    read_vtk_polydata,
    write_vtk_polydata,
)


def write_tetrahedron(path: Path) -> Path:
    path.write_text(
        """# vtk DataFile Version 3.0
tetrahedron
ASCII
DATASET POLYDATA
POINTS 4 float
0 0 0
1 0 0
0 1 0
0 0 1
POLYGONS 4 16
3 0 2 1
3 0 1 3
3 1 2 3
3 2 0 3
""",
        encoding="ascii",
    )
    return path


def test_ascii_vtk_geometry_is_inspected(tmp_path: Path) -> None:
    mesh_path = write_tetrahedron(tmp_path / "mesh.vtk")
    metadata = inspect_vtk(mesh_path)
    geometry = read_vtk_polydata(mesh_path)

    assert metadata.encoding == "ASCII"
    assert metadata.points == 4
    assert metadata.cells == 4
    assert metadata.triangular is True
    assert metadata.bounds == (0.0, 1.0, 0.0, 1.0, 0.0, 1.0)
    assert metadata.bounding_box_diagonal == pytest.approx(3**0.5)
    assert geometry.vertices[1] == (1.0, 0.0, 0.0)
    assert geometry.triangles == ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))


def test_metadata_reuse_is_content_bound_and_does_not_reparse_geometry(tmp_path, monkeypatch):
    from diffeoforge import mesh

    path = write_tetrahedron(tmp_path / "warm.vtk")
    first = inspect_vtk(path)
    monkeypatch.setattr(mesh, "_inspect_vtk_uncached",
                        lambda *_args: pytest.fail("Unchanged mesh reparsed"))
    assert inspect_vtk(path) == first
    copied = tmp_path / "identical.vtk"
    copied.write_bytes(path.read_bytes())
    assert inspect_vtk(copied).path == str(copied.resolve())
    assert inspect_vtk(copied).sha256 == first.sha256


def test_changed_bytes_with_preserved_size_and_mtime_are_not_trusted(tmp_path):
    import os

    path = write_tetrahedron(tmp_path / "changed.vtk")
    first = inspect_vtk(path)
    before = path.stat()
    path.write_bytes(path.read_bytes().replace(b"1 0 0", b"2 0 0", 1))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    second = inspect_vtk(path)
    assert first.sha256 != second.sha256
    assert second.bounds[1] == 2


def test_non_triangular_polygons_are_rejected(tmp_path: Path) -> None:
    mesh = tmp_path / "quad.vtk"
    mesh.write_text(
        """# vtk DataFile Version 3.0
quad
ASCII
DATASET POLYDATA
POINTS 4 float
0 0 0  1 0 0  1 1 0  0 1 0
POLYGONS 1 5
4 0 1 2 3
""",
        encoding="ascii",
    )

    with pytest.raises(ConfigurationError, match="not exclusively triangular"):
        inspect_vtk(mesh)


@pytest.mark.parametrize(
    ("version", "encoding"), (("3.0", "BINARY"), ("5.1", "ASCII"), ("5.1", "BINARY")),
)
def test_vtk_cell_array_encodings_are_inspected(tmp_path: Path, version, encoding) -> None:
    mesh = tmp_path / "tetrahedron.vtk"
    header = (
        f"# vtk DataFile Version {version}\ntetrahedron\n{encoding}\n"
        "DATASET POLYDATA\nPOINTS 4 double\n"
    ).encode("ascii")
    points = (
        struct.pack(">12d", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1)
        if encoding == "BINARY"
        else b"0 0 0\n1 0 0\n0 1 0\n0 0 1"
    )
    if version == "3.0":
        polygons = b"POLYGONS 4 16\n" + struct.pack(
            ">16i", 3, 0, 2, 1, 3, 0, 1, 3, 3, 1, 2, 3, 3, 2, 0, 3,
        )
    else:
        offsets = (struct.pack(">5q", 0, 3, 6, 9, 12) if encoding == "BINARY" else b"0 3 6 9 12")
        indices = (
            struct.pack(">12q", 0, 2, 1, 0, 1, 3, 1, 2, 3, 2, 0, 3)
            if encoding == "BINARY"
            else b"0 2 1 0 1 3 1 2 3 2 0 3"
        )
        polygons = (
            b"POLYGONS 5 12\nOFFSETS vtktypeint64\n" + offsets
            + b"\nCONNECTIVITY vtktypeint64\n" + indices
        )
    mesh.write_bytes(header + points + b"\n" + polygons + b"\n")

    metadata = inspect_vtk(mesh)
    geometry = read_vtk_polydata(mesh)

    packed, vertices, faces = read_vtk_arrays_with_metadata(mesh)
    assert packed == metadata
    assert tuple(map(tuple, vertices)) == geometry.vertices
    assert tuple(map(tuple, faces)) == geometry.triangles
    assert vertices.dtype.name == "float64"
    assert faces.dtype.name == "int64"
    assert metadata.vtk_version == version
    assert metadata.encoding == encoding
    assert metadata.points == 4
    assert metadata.cells == 4
    assert metadata.triangular is True
    assert geometry.vertices[1] == (1.0, 0.0, 0.0)
    assert geometry.triangles == ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))


def test_deterministic_vtk_writer_is_exclusive_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "written.vtk"
    vertices = ((0.0, -0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    triangles = ((0, 1, 2),)

    written = write_vtk_polydata(path, vertices, triangles, title="round trip")

    assert written == path.resolve()
    assert b"\r\n" not in path.read_bytes()
    assert "POINTS 3 double" in path.read_text(encoding="ascii")
    assert read_vtk_points(path) == vertices
    assert read_vtk_polydata(path).triangles == triangles
    assert inspect_vtk(path).cells == 1
    with pytest.raises(FileExistsError):
        write_vtk_polydata(path, vertices, triangles)


@pytest.mark.parametrize(
    ("vertices", "triangles", "message"),
    [
        (((0.0, 0.0),), ((0, 1, 2),), "vertices"),
        (((0.0, 0.0, float("nan")),), ((0, 0, 0),), "finite"),
        (((0.0, 0.0, 0.0),), ((0, 0, 0),), "repeated"),
        (
            ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            ((0, 1, 3),),
            "out-of-range",
        ),
    ],
)
def test_vtk_writer_rejects_invalid_geometry(
    tmp_path: Path,
    vertices: tuple,
    triangles: tuple,
    message: str,
) -> None:
    with pytest.raises((TypeError, ValueError), match=message):
        write_vtk_polydata(tmp_path / "invalid.vtk", vertices, triangles)


def test_vtk_writer_rejects_non_ascii_title_before_creating_file(tmp_path: Path) -> None:
    path = tmp_path / "invalid-title.vtk"

    with pytest.raises(ValueError, match="ASCII"):
        write_vtk_polydata(
            path,
            ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            ((0, 1, 2),),
            title="Käfer",
        )

    assert not path.exists()


def test_vtk_reader_rejects_invalid_triangle_indices(tmp_path: Path) -> None:
    path = write_tetrahedron(tmp_path / "invalid.vtk")
    path.write_text(
        path.read_text(encoding="ascii").replace("3 2 0 3", "3 2 0 9"),
        encoding="ascii",
    )

    with pytest.raises(ConfigurationError, match="out of range"):
        read_vtk_polydata(path)
