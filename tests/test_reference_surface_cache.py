"""The reference worker must reuse current surface inspections, one mesh at a time."""

import os
from dataclasses import replace

import pytest
from test_runs import write_run_config

from diffeoforge import mesh, mesh_inspection_cache, report
from diffeoforge.config import ConfigurationError
from diffeoforge.input_preflight import inspect_mesh_input_cohort
from diffeoforge.project_checkpoint import save_checkpoint


@pytest.fixture
def inspected(tmp_path):
    config = write_run_config(tmp_path)
    paths = (tmp_path / "meshes/template.vtk", *sorted((tmp_path / "meshes").glob("subject*")))
    for index, path in enumerate(paths):
        path.write_bytes(path.read_bytes() + b"\n" * index)
    return config, paths, report.collect_preflight(config)


@pytest.mark.parametrize("mixed", [False, True])
def test_execution_reuses_saved_surface_checks_without_reparsing(
    inspected, tmp_path, monkeypatch, mixed,
):
    config, paths, original = inspected
    project, prior = tmp_path / "new", tmp_path / "previous"
    root = prior if mixed else project
    inspect_mesh_input_cohort(paths, cache_project=root)
    before = {p: p.read_bytes() for p in prior.rglob("*") if p.is_file()}
    if mixed:
        save_checkpoint(
            project, mesh_inspection_cache.vtk_key(original.template.sha256),
            (original.template, original.mesh_quality[0].result),
        )

    def forbid(*args, **kwargs):
        pytest.fail("A current surface check already exists")

    monkeypatch.setattr(mesh, "_METADATA_CACHE", type(mesh._METADATA_CACHE)())
    monkeypatch.setattr(mesh, "inspect_vtk", forbid)
    monkeypatch.setattr(report, "_structural_quality", forbid)
    events = []
    actual = report.collect_preflight(
        config, cache_project=project, progress_callback=events.append,
        shared_cache=tmp_path / "shared" if mixed else None, cache_sources=(prior,),
    )
    assert actual == original
    assert [e.state for e in events] == ["hashing", "reused"] * len(paths)
    assert before == {p: p.read_bytes() for p in prior.rglob("*") if p.is_file()}
    mesh_inspection_cache.prime_vtk(paths, (root,))
    for item in (original.template, *original.subjects):
        assert mesh._METADATA_CACHE[item.sha256] == item


@pytest.mark.parametrize("changed", ["content", "version", "settings"])
def test_worker_rechecks_content_and_current_topology_requirements(
    inspected, tmp_path, monkeypatch, changed,
):
    config, paths, _ = inspected
    project = tmp_path / "project"
    inspect_mesh_input_cohort(paths, cache_project=project)
    if changed == "content":
        stat = paths[1].stat()
        paths[1].write_bytes(paths[1].read_bytes().replace(b"3 0 2 1", b"3 0 1 3"))
        os.utime(paths[1], ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert paths[1].stat().st_size == stat.st_size
        with pytest.raises(ConfigurationError, match="subject subject-a.vtk: .*duplicate"):
            report.collect_preflight(config, cache_project=project)
    elif changed == "version":
        monkeypatch.setattr("diffeoforge.mesh_quality.QUALITY_DEFINITIONS_VERSION", "next")
        events = []
        report.collect_preflight(config, cache_project=project, progress_callback=events.append)
        assert [e.state for e in events].count("checking") == len(paths)
    else:
        from diffeoforge.mesh_quality import MeshQualitySettings

        monkeypatch.setattr(
            report, "ATLAS_INPUT_MESH_QUALITY_SETTINGS",
            MeshQualitySettings(minimum_triangle_angle_degrees=60),
        )
        with pytest.raises(ConfigurationError, match="minimum triangle angle"):
            report.collect_preflight(config, cache_project=project)


@pytest.mark.parametrize("shared", [False, True])
def test_surface_cache_requires_matching_vtk_point_header(inspected, tmp_path, shared):
    config, paths, original = inspected
    project = tmp_path / "project"
    inspect_mesh_input_cohort(paths, cache_project=project)
    path = paths[1]
    digest = mesh.sha256_file(path)
    meta, quality, scale = mesh_inspection_cache.read(path, digest, (project,))
    # Even internally consistent counts must match the source header.
    changed = meta.points + 1
    save_checkpoint(project, mesh_inspection_cache.key(path, digest), (
        replace(meta, points=changed), replace(quality, points=changed), scale,
    ))
    events = []
    actual = report.collect_preflight(
        config, cache_project=project, progress_callback=events.append,
        shared_cache=tmp_path / "shared" if shared else None,
    )
    assert actual == original
    assert [event.path for event in events if event.state == "checking"] == [str(path)]
