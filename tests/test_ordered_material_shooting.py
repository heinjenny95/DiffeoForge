"""Exercise the actual fixed Shooting adapter and host with a synthetic flow."""

import builtins
import io
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from diffeoforge import reference_fixed_shooting as shooting
from diffeoforge import regional_evaluation, regional_fit
from diffeoforge.config import ConfigurationError
from diffeoforge.desktop import windows_job
from diffeoforge.mesh import read_vtk_polydata, sha256_file
from diffeoforge.regional_fit import _save


@pytest.fixture
def flow(tmp_path, monkeypatch):
    source = tmp_path / "source.vtk"
    points = np.array([[1., 0, 0], [1 + 1e-10, 0, 0], [0, 1, 0], [0, 0, 1]])
    faces = np.array([[0, 1, 2], [0, 2, 3]])
    _save(source, points, faces)
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "model.xml").write_text(
        "<model><model-type>DeterministicAtlas</model-type><dtype>float32</dtype>"
        '<template><object id="mesh"><deformable-object-type>SurfaceMesh</deformable-object-type>'
        "<attachment-type>varifold</attachment-type><filename>mesh.vtk</filename>"
        "</object></template></model>")
    (engine / "optimization_parameters.xml").write_text("<optimization-parameters/>")
    for role in ("control_points", "momenta"):
        (tmp_path / role).write_text(role)
    config = dict(runtime=dict(device="cpu", launcher=dict(type="native")))
    state = SimpleNamespace(change=None, modes=[], source=source, points=points, faces=faces)

    def run(name, template=source, count=37):
        inputs = dict(template=template, control_points=tmp_path / "control_points",
                      momenta=tmp_path / "momenta")
        files = {role: dict(copy=str(path), sha256=sha256_file(path))
                 for role, path in inputs.items()}
        seed = dict(source_run_directory=str(tmp_path), files=files, subject_labels=["subject"])
        paths, protected = shooting.shoot(
            config, template.parent, seed, tmp_path / name, count, surface_only="mesh",
            precision="float64", material_grid=True, use_rk2=True)
        return paths["subject"], protected

    state.run = run
    monkeypatch.setattr(shooting, "build_shooting_command", lambda cfg, path: SimpleNamespace(
        argv=["synthetic"], working_directory=path, environment={}))
    monkeypatch.setattr(windows_job, "WindowsKillOnCloseJob", lambda: SimpleNamespace(
        assign=lambda _: None, close=lambda: None))

    def launch(argv, *, cwd, env, **kwargs):
        model = ET.parse(cwd / "engine/model.xml")
        obj = model.find("./template/object")
        state.modes.append(obj.findtext("deformable-object-type"))
        assert model.findtext("dtype") == "float64"
        mesh = read_vtk_polydata(cwd / "engine" / obj.findtext("filename"))
        rows = np.asarray(mesh.vertices)
        polygons = np.asarray(mesh.triangles)
        if state.change == "input":
            rows = rows[::-1]

        class Tensor:
            def __init__(self, value):
                self.value = value

            def detach(self):
                return self

            def cpu(self):
                return self

            def numpy(self):
                return self.value

        class Flow:
            def __init__(self, **options):
                self.intervals = options["concentration_of_time_points"]

            def get_times(self):
                return np.linspace(0, 1, self.intervals + 1).tolist()

            def get_template_points_t0(self):
                return dict(landmark_points=Tensor(rows))

            def get_template_points(self, time):
                return dict(landmark_points=Tensor(rows + [0, 0, time * 0.125]))

        class Template:
            def get_deformed_data(self, final, _data):
                return final

            def write(self, folder, names, data):
                xyz = data["landmark_points"]
                if state.change == "output":
                    xyz = xyz[::-1]
                if state.change == "collapsed":
                    xyz[1] = xyz[0]
                _save(Path(folder) / names[0], xyz,
                      polygons[::-1] if state.change == "faces" else polygons)

        module = SimpleNamespace(Geodesic=Flow)
        overrides = {
            "importlib": SimpleNamespace(import_module=lambda _: module),
            "os": SimpleNamespace(environ=env, path=os.path),
            "threading": SimpleNamespace(Thread=lambda **_: SimpleNamespace(start=lambda: None)),
        }

        def fake_import(name, *args, **kwargs):
            return overrides.get(name) or builtins.__import__(name, *args, **kwargs)

        scope = dict(__builtins__=dict(vars(builtins), __import__=fake_import))
        exec((cwd / "engine/sitecustomize.py").read_text(), scope)
        module.Geodesic().write("Shooting", ["mesh"], [".vtk"], Template(), {}, cwd / "output")
        return SimpleNamespace(stdin=io.BytesIO(), poll=lambda: 0, returncode=0)

    monkeypatch.setattr(shooting.subprocess, "Popen", launch)
    return state


def test_fixed_cpu_shooting_stops_before_launch_with_mkl_debug_override(flow, monkeypatch):
    monkeypatch.setenv("MKL_DEBUG_CPU_TYPE", "5")
    with pytest.raises(ConfigurationError, match="MKL_DEBUG_CPU_TYPE"):
        flow.run("blocked")
    assert not flow.modes


def test_collapsed_only_in_single_precision_preserves_order_through_two_grids(flow, tmp_path):
    original = sha256_file(flow.source)
    path, protected = flow.run("coarse")
    fine, _ = flow.run("fine", count=73)
    assert shooting.movement(path, fine, 1.)["maximum"] == 0
    assert flow.modes == ["Landmark", "Landmark"]
    mesh = read_vtk_polydata(path)
    assert np.array_equal(mesh.vertices, flow.points + [0, 0, .125])
    assert np.array_equal(mesh.triangles, flow.faces)
    assert sha256_file(flow.source) == original
    for name, digest in protected.items():
        assert sha256_file(tmp_path / "coarse" / name) == digest
    proof = json.loads((tmp_path / "coarse/output/Shooting__grid.json").read_text())
    assert proof["initial_xyz"] != proof["final_xyz"]


@pytest.mark.parametrize("change", ["input", "output", "faces", "collapsed"])
def test_native_material_correspondence_is_mandatory(flow, change):
    flow.change = change
    with pytest.raises(ValueError, match="ordered Float64|topology/order|zero-area"):
        flow.run("changed")


def test_exactly_zero_source_rejected_and_normal_grid_uses_existing_method(flow):
    flow.points[1] = flow.points[0]
    _save(flow.source, flow.points, flow.faces)
    with pytest.raises(ValueError, match="zero-area"):
        flow.run("invalid")
    flow.points[1, 0] += 1
    _save(flow.source, flow.points, flow.faces)
    flow.run("ordinary")
    assert flow.modes == ["SurfaceMesh"]


def test_ordered_transport_covers_prefix_and_cached_residual(flow, tmp_path, monkeypatch):
    child = tmp_path / "residual"
    (child / "engine").mkdir(parents=True)
    for path in (tmp_path / "engine").iterdir():
        (child / "engine" / path.name).write_bytes(path.read_bytes())
    for run in (tmp_path, child):
        for name in ("manifest.json", "result.json", "output-inventory.json"):
            (run / name).write_text("{}")

    def field_inputs(run, _cache):
        config = dict(model=dict(object_id="mesh"), optimization=dict(freeze_template=True),
                      runtime=dict(device="cpu", launcher=dict(type="native")),
                      residual=run == child)
        manifest = dict(effective_config=config,
                        inputs=[dict(role="template", staged_path=str(flow.source))])
        return SimpleNamespace(
            run_report=SimpleNamespace(manifest=manifest), subject_labels=["subject"],
            control_points_path=tmp_path / "control_points", momenta_path=tmp_path / "momenta",
            source_hashes={})

    plan = dict(residual=dict(parent_run=str(tmp_path),
                              parent_manifest_sha256=sha256_file(tmp_path / "manifest.json")))
    monkeypatch.setattr(regional_evaluation, "field_inputs", field_inputs)
    monkeypatch.setattr(regional_fit, "read_plan", lambda c: plan if c["residual"] else {})
    cache = {}
    first = regional_evaluation.evaluate(child, tmp_path / "first", _cache=cache)
    second = regional_evaluation.evaluate(child, tmp_path / "second", _cache=cache)
    assert flow.modes == ["Landmark", "Landmark"]
    assert second["native_endpoint_reuse"] and second["prefix"]["native_endpoint_reuse"]
    assert second["reference_source"] == second["prefix"]["reference_source"]
    assert second["source_template_sha256"] == second["prefix"]["endpoint"]["sha256"]
    assert second["endpoint"]["sha256"] == first["endpoint"]["sha256"]
    mesh = read_vtk_polydata(second["endpoint"]["path"])
    assert np.array_equal(mesh.vertices, flow.points + [0, 0, .25])
    assert np.array_equal(mesh.triangles, flow.faces)
