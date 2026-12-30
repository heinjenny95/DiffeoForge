"""One connectivity gate for metadata, surface readers and reference launches."""

import json
import struct
import tracemalloc
from dataclasses import replace

import pytest
from test_runs import write_run_config

from diffeoforge import mesh, runs
from diffeoforge.config import ConfigurationError
from diffeoforge.report import collect_preflight
from diffeoforge.surface_io import load_surface_mesh


def _surface(*, binary=False, split=False, indices=(0, 1, 2), offsets=(0, 3),
             polygon_size=3, width=8):
    def data(values, code):
        if binary:
            return struct.pack(f">{len(values)}{code}", *values)
        return b" ".join(str(value).encode("ascii") for value in values)

    lines = [
        b"# vtk DataFile Version 5.1" if split else b"# vtk DataFile Version 3.0",
        b"synthetic mesh", b"BINARY" if binary else b"ASCII",
        b"DATASET POLYDATA", b"POINTS 3 double",
        data((0, 0, 0, 1, 0, 0, 0, 1, 0), "d"),
    ]
    if split:
        kind = b"vtktypeint32" if width == 4 else b"vtktypeint64"
        code = "i" if width == 4 else "q"
        lines.extend([b"POLYGONS 2 3", b"OFFSETS " + kind, data(offsets, code),
                      b"CONNECTIVITY " + kind, data(indices, code)])
    else:
        lines.extend([b"POLYGONS 1 4", data((polygon_size, *indices), "i")])
    return b"\r\n".join(lines)


@pytest.mark.parametrize("binary", [False, True])
@pytest.mark.parametrize("split", [False, True])
def test_preflight_validates_every_declared_triangle(tmp_path, binary, split):
    path = tmp_path / "input.vtk"
    cases = [
        dict(indices=(-1, 1, 2)), dict(indices=(0, 1, 3)), dict(indices=(0, 2, 2)),
        dict(indices=(0, 1)), dict(indices=(0, 1, 2, 0, 1, 2)),
        dict(offsets=(0, 2)) if split else dict(polygon_size=4),
    ]
    for case in cases:
        path.write_bytes(_surface(binary=binary, split=split, **case))
        for read in (mesh.inspect_vtk, mesh.read_vtk_polydata, load_surface_mesh):
            with pytest.raises(ConfigurationError):
                read(path)


@pytest.mark.parametrize("binary", [False, True])
def test_extra_records_and_inconsistent_cell_counts_are_rejected(tmp_path, binary):
    path = tmp_path / "mixed.vtk"
    data = _surface(binary=binary)
    for malformed in (
        data.replace(b"POLYGONS 1 4", b"POLYGONS 2 8"),
        data.replace(b"POLYGONS 1 4", b"POLYGONS 2 4"),
        data.replace(b"POINTS 3 double", b"POINTS 2 double"),
        data + b"\n" + (struct.pack(">4i", 3, 0, 1, 2) if binary else b"3 0 1 2"),
        data + b"\nPOLYGONS 1 4\n3 0 1 2",
    ):
        path.write_bytes(malformed)
        with pytest.raises(ConfigurationError):
            mesh.inspect_vtk(path)


@pytest.mark.parametrize("binary", [False, True])
@pytest.mark.parametrize("width", [4, 8])
def test_split_arrays_preserve_order_and_allow_point_data(tmp_path, binary, width):
    path = tmp_path / "annotated.vtk"
    data = _surface(binary=binary, split=True, width=width, indices=(2, 1, 0))
    path.write_bytes(data + b"\nPOINT_DATA 3\nSCALARS label int\nLOOKUP_TABLE default\n"
                     + (struct.pack(">3i", 1, 2, 3) if binary else b"1 2 3\n"))
    metadata = mesh.inspect_vtk(path)
    assert metadata.sha256 == mesh.sha256_file(path)
    assert metadata.cells == 1
    assert mesh.read_vtk_polydata(path).triangles == ((2, 1, 0),)
    assert mesh.read_vtk_topology(path) == (metadata, ((2, 1, 0),))


@pytest.mark.parametrize("role", ["template", "subject-a"])
def test_invalid_connectivity_cannot_reach_reference_preparation(tmp_path, role):
    config = write_run_config(tmp_path)
    checked = collect_preflight(config)
    path = tmp_path / f"meshes/{role}.vtk"
    path.write_bytes(path.read_bytes().replace(b"3 0 2 1", b"3 0 2 4"))
    # Even a supplied metadata record with updated hashes cannot vouch for geometry.
    bad = replace(checked.template if role == "template" else checked.subjects[0],
                  sha256=mesh.sha256_file(path))
    supplied = (replace(checked, template=bad) if role == "template" else
                replace(checked, subjects=(bad, checked.subjects[1])))
    for preflight in (None, supplied):
        with pytest.raises(ConfigurationError, match="out of range"):
            runs.prepare_run(config, run_id="invalid", preflight=preflight)
        assert not (tmp_path / "runs").exists()
    with pytest.raises(ConfigurationError, match="out of range"):
        collect_preflight(config, cache_project=tmp_path)


@pytest.mark.parametrize("binary", [False, True])
def test_legacy_field_data_and_component_names_do_not_change_topology(tmp_path, binary):
    path = tmp_path / "fields.vtk"
    field = struct.pack(">i", 11) if binary else b"11"
    data = _surface(binary=binary).replace(
        b"POINTS", b"FIELD FieldData 1\nfield 1 1 int\n" + field + b"\nPOINTS"
    ).replace(b"POLYGONS", b"METADATA\nCOMPONENT_NAMES\nX\n\n\n\nPOLYGONS")
    path.write_bytes(data)
    assert mesh.inspect_vtk(path).sha256 == mesh.sha256_file(path)
    assert mesh.read_vtk_polydata(path).triangles == ((0, 1, 2),)


@pytest.mark.parametrize("role", ["template", "subject-a"])
def test_nonmanifold_input_cannot_skip_preflight(tmp_path, role):
    from diffeoforge.initialization import initialize_project
    from diffeoforge.reference_preparation_plan import plan_reference_preparation

    config = write_run_config(tmp_path)
    checked = collect_preflight(config)
    plan = plan_reference_preparation(config, run_id="before")
    path = tmp_path / f"meshes/{role}.vtk"
    # All indices are valid. A repeated face also puts three faces on one edge.
    path.write_bytes(path.read_bytes().replace(b"3 0 2 1", b"3 0 1 3"))
    changed = mesh.inspect_vtk(path)
    supplied = (replace(checked, template=changed) if role == "template" else
                replace(checked, subjects=(changed, checked.subjects[1])))
    with pytest.raises(ConfigurationError, match="non-manifold edges"):
        initialize_project(
            path.parent, units="unitless", template=checked.inputs.template,
            config_path=tmp_path / "new.yaml", subject_pattern="subject-*.vtk",
        )
    assert not (tmp_path / "new.yaml").exists()
    with pytest.raises(ConfigurationError, match="non-manifold edges"):
        plan_reference_preparation(config, run_id="after")
    with pytest.raises(ConfigurationError, match="non-manifold edges"):
        runs.prepare_run_against_plan(config, plan)
    for preflight in (None, supplied, replace(supplied, mesh_quality=())):
        with pytest.raises(ConfigurationError, match="non-manifold edges"):
            runs.prepare_run(config, run_id="invalid", preflight=preflight)
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("protected", [False, True])
@pytest.mark.parametrize("replacement, message", [
    (b"3 0 2 4", "out of range"), (b"3 0 1 3", "non-manifold edges"),
])
def test_previously_prepared_invalid_mesh_is_blocked_before_launch(
    tmp_path, protected, replacement, message,
):
    run = runs.prepare_run(write_run_config(tmp_path))
    manifest = json.loads((run / "manifest.json").read_bytes())
    record = manifest["inputs"][1]
    path = run / record["staged_path"]
    path.write_bytes(path.read_bytes().replace(b"3 0 2 1", replacement))
    digest = mesh.sha256_file(path)
    record["geometry"]["sha256"] = digest
    for row in manifest["protected_artifacts"]:
        if row["path"] == record["staged_path"]:
            row["sha256"] = digest
            if not protected:
                manifest["protected_artifacts"].remove(row)
            break
    (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run / "manifest.sha256").write_text(mesh.sha256_file(run / "manifest.json"))
    with pytest.raises(ConfigurationError, match=message if protected else "missing"):
        runs.verify_prepared_run(run)


def test_legacy_desktop_cache_cannot_hide_undeclared_cells(tmp_path):
    from diffeoforge.mesh_inspection_cache import prime_vtk, vtk_key
    from diffeoforge.project_checkpoint import save_checkpoint

    config = write_run_config(tmp_path)
    checked = collect_preflight(config)
    path = checked.inputs.template
    # Older full readers stopped after the declared array, leaving this cell unseen.
    path.write_bytes(path.read_bytes() + b"3 0 1 2\n")
    digest = mesh.sha256_file(path)
    old = replace(checked.template, sha256=digest, bytes=path.stat().st_size)
    save_checkpoint(tmp_path, vtk_key(digest, legacy=True), (old, checked.mesh_quality[0].result))
    prime_vtk((path,), (tmp_path,))
    with pytest.raises(ConfigurationError, match="Unexpected data"):
        collect_preflight(config, cache_project=tmp_path)
    with pytest.raises(ConfigurationError, match="Unexpected data"):
        runs.prepare_run(config, run_id="invalid")


def test_terminal_metadata_verifies_protected_bytes_without_loading_surfaces(tmp_path, monkeypatch):
    run = runs.prepare_run(write_run_config(tmp_path))
    manifest = runs._read_manifest(run)
    monkeypatch.setattr(runs, "inspect_vtk", lambda *a, **k: pytest.fail("Geometry reloaded"))
    runs._verify_protected_artifacts(run, manifest)
    (run / manifest["inputs"][0]["staged_path"]).write_bytes(b"changed")
    with pytest.raises(ConfigurationError, match="checksum mismatch"):
        runs._verify_protected_artifacts(run, manifest)


def test_preflight_cannot_change_inventory_with_correct_hash(tmp_path):
    config = write_run_config(tmp_path)
    checked = collect_preflight(config)
    stale = replace(checked, template=replace(checked.template, cells=123))
    run = runs.prepare_run(config, run_id="verified", preflight=stale)
    manifest = runs.verify_prepared_run(run)
    assert manifest["inputs"][0]["geometry"]["cells"] == checked.template.cells


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("defect", ["out of range", "duplicate faces"])
def test_regional_surface_checked_separately_from_landmark_clouds(tmp_path, staged, defect):
    import yaml
    from test_reference_finite_accepted_guard import config_fixture

    config = config_fixture(tmp_path, warm=False)
    config["runtime"]["launcher"] = dict(type="native", executable="deformetrica")
    entry = config["project"]["parameter_provenance"]["regional_fit"]
    path = tmp_path / "atlas.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    if staged:
        run = runs.prepare_run(path, run_id="legacy-regional")
        root = run / "input/regional"
        plan = root / "plan.json"
    else:
        root = tmp_path / "regional"
        plan = root / "regional-plan.json"
    data = json.loads(plan.read_bytes())
    target = next(o["target"] for o in data["objects"] if o["kind"] == "SurfaceMesh")
    broken = root / target["copy"]
    if defect == "duplicate faces":
        from test_runs import write_tetrahedron

        write_tetrahedron(broken)
        broken.write_bytes(broken.read_bytes().replace(b"3 0 2 1", b"3 0 1 3"))
    else:
        broken.write_bytes(_surface(indices=(0, 1, 3)))
    target.update(bytes=broken.stat().st_size, sha256=mesh.sha256_file(broken))
    plan.write_text(json.dumps(data), encoding="utf-8")
    entry["sha256"] = mesh.sha256_file(plan)
    if staged:
        manifest = json.loads((run / "manifest.json").read_bytes())
        manifest["effective_config"]["project"]["parameter_provenance"]["regional_fit"] = entry
        for row in manifest["protected_artifacts"]:
            artifact = run / row["path"]
            if artifact in (broken, plan):
                row.update(sha256=mesh.sha256_file(artifact), bytes=artifact.stat().st_size)
        (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (run / "manifest.sha256").write_text(mesh.sha256_file(run / "manifest.json"))
        with pytest.raises(ConfigurationError, match=defect):
            runs.verify_prepared_run(run)
    else:
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        with pytest.raises(ConfigurationError, match=defect):
            runs.prepare_run(path, run_id="invalid")


def test_large_ascii_inventory_is_streamed_even_for_unwrapped_arrays(tmp_path):
    path = tmp_path / "large.vtk"
    count = 180_000
    with path.open("wb") as stream:
        stream.write(_surface().split(b"POINTS")[0] + f"POINTS {count+2} double\n".encode())
        for i in range(count + 2):
            stream.write(f"{i // 2} {i % 2} 0 ".encode())
        stream.write(f"\nPOLYGONS {count} {4 * count}\n".encode())
        for i in range(count):
            a, b = (i, i + 1) if i % 2 == 0 else (i + 1, i)
            stream.write(f"3 {a} {b} {i + 2} ".encode())
    assert path.stat().st_size > 4 * 1024**2
    tracemalloc.start()
    try:
        metadata = mesh.inspect_vtk(path)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert (metadata.points, metadata.cells) == (count + 2, count)
    assert peak < 4 * 1024**2
