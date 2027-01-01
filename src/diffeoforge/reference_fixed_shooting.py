"""Endpoint-only reference Shooting of one immutable, ordered learned model.

The run-local adapter changes output scheduling and the explicit temporal grid,
never the installed runtime, learned fields or integration equations.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path, PureWindowsPath

import numpy as np

from diffeoforge.backends.deformetrica_reference import build_shooting_command
from diffeoforge.mesh import read_vtk_points, read_vtk_polydata, sha256_file
from diffeoforge.reference_numerical_profile import reject_experimental_shooting
from diffeoforge.reference_pca_deformations import _render_shooting_model
from diffeoforge.runs import _checked_launch_environment
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

# Deformetrica 4.3's Shooting accepts number_of_time_points but constructs a
# Geodesic using concentration_of_time_points instead. Verify the effective grid.
ADAPTER = """import importlib, json, os, threading
def watch_parent():
    try:
        os.read(0, 1)
    finally:
        os._exit(130)
threading.Thread(target=watch_parent, daemon=True).start()
"""
_GEODESIC = """try:
    module = importlib.import_module("deformetrica.launch.compute_shooting")
    Base = module.Geodesic
    count = int(os.environ["DF_PILOT_TIMEPOINTS"])
    ordered_grid = False
    class EndpointGeodesic(Base):
        def __init__(self, *args, **kwargs):
            kwargs["concentration_of_time_points"] = count - 1
            super().__init__(*args, **kwargs)
        def write(self, root_name, objects_name, objects_extension, template,
                  template_data, output_dir, write_adjoint_parameters=False):
            times = self.get_times()
            if len(times) != count or times[0] != 0 or times[-1] != 1:
                raise RuntimeError("Fixed-model Shooting grid differs from declaration")
            if len(objects_name) != 1:
                raise RuntimeError("Pilot qualification requires one surface")
            final = self.get_template_points(1)
            data = template.get_deformed_data(final, template_data)
            grid = dict(root=root_name, timepoints=len(times), tmin=times[0], tmax=times[-1])
            if ordered_grid:
                import hashlib, numpy as np
                def digest(points):
                    array = points["landmark_points"].detach().cpu().numpy()
                    if array.dtype != np.float64 or array.ndim != 2 or array.shape[1] != 3:
                        raise RuntimeError("Fixed material flow must use Float64 xyz rows")
                    return hashlib.sha256(array.astype("<f8", copy=False).tobytes()).hexdigest()
                grid["initial_xyz"] = digest(self.get_template_points_t0())
                grid["final_xyz"] = digest(final)
            names = [root_name + "__endpoint" + objects_extension[0]]
            template.write(output_dir, names,
                {key: value.detach().cpu().numpy() for key, value in data.items()})
            with open(os.path.join(output_dir, root_name + "__grid.json"), "w") as out:
                json.dump(grid, out)
    module.Geodesic = EndpointGeodesic
except BaseException:
    import traceback
    traceback.print_exc()
    os._exit(1)
"""
ADAPTER += _GEODESIC


def _material_geometry(mesh, *, cancelled):
    """Distinguish a real collapse from Float32-only normal loss, in bounded batches."""
    points = np.asarray(mesh.vertices, dtype="<f8")
    faces = np.asarray(mesh.triangles, dtype="<i8")
    collapsed = 0
    for start in range(0, len(faces), 65536):
        if cancelled():
            raise InterruptedError("Fixed material grid check cancelled")
        triangles = points[faces[start:start + 65536]]
        for dtype in (np.float64, np.float32):
            with np.errstate(over="ignore", invalid="ignore", under="ignore"):
                a, b, c = triangles.astype(dtype, copy=False).transpose(1, 0, 2)
                normals = np.cross(b - a, c - a) * 0.5
                lengths = np.linalg.norm(normals, axis=1)
            invalid = np.count_nonzero(~np.isfinite(lengths) | (lengths == 0))
            if dtype is np.float64 and invalid:
                raise ValueError("Invalid or zero-area Float64 triangle in fixed material grid")
            collapsed += int(invalid)
    return dict(vertices=len(points), triangles=len(faces),
                faces_sha256=hashlib.sha256(faces).hexdigest(),
                xyz_sha256=hashlib.sha256(points).hexdigest(),
                float32_invalid_normals=collapsed)


def _verify_material_endpoint(original, endpoint, proof):
    if any(original[k] != endpoint[k] for k in ("vertices", "triangles", "faces_sha256")):
        raise ValueError("Fixed material endpoint topology/order changed")
    if proof is not None and proof != (original["xyz_sha256"], endpoint["xyz_sha256"]):
        raise ValueError("Fixed material coordinates differ from the ordered Float64 flow")


def movement(left: Path, right: Path, scale: float) -> dict[str, float]:
    """Corresponding-vertex movement; reject changed topology/order, not NN fit."""
    a, b = read_vtk_polydata(left), read_vtk_polydata(right)
    if a.triangles != b.triangles or len(a.vertices) != len(b.vertices):
        raise ValueError("Qualification endpoint topology/order changed")
    distances = np.linalg.norm(np.asarray(a.vertices) - np.asarray(b.vertices), axis=1)
    if not np.isfinite(distances).all() or not np.isfinite(scale) or scale <= 0:
        raise ValueError("Invalid qualification geometry or scale")
    return dict(
        rms=float(np.sqrt(np.mean(distances**2))) / scale,
        p95=float(np.quantile(distances, 0.95)) / scale,
        maximum=float(distances.max()) / scale,
    )


def _host_working_directory(command):
    """WSL owns the numerical cwd; its Windows launcher needs only a short cwd."""
    if os.name != 'nt' or not command.argv[0].lower().endswith('wsl.exe'):
        return command.working_directory
    from diffeoforge.backends.deformetrica_reference import _windows_to_wsl

    expected = _windows_to_wsl(Path(command.working_directory))
    arguments = list(command.argv)
    if arguments.count('--cd') != 1:
        raise ValueError('Fixed-field WSL command must declare its exact numerical directory')
    index = arguments.index('--cd')
    if index + 1 >= len(arguments) or arguments[index + 1] != expected:
        raise ValueError('Fixed-field WSL numerical directory differs from its declaration')
    # CreateProcess rejects deeply nested current-directory strings even when
    # Python file I/O and WSL --cd accept them. All native relative paths remain
    # bound to the unchanged --cd directory, not this Windows launcher root.
    anchor = PureWindowsPath(command.working_directory).anchor
    if not anchor or not Path(anchor).is_dir():
        raise ValueError('Fixed-field Windows launcher has no available drive root')
    return anchor


def _shooting_xml(run):
    """Keep the original XML bytes for both verification and replay."""
    from diffeoforge.config import ConfigurationError

    xml = {}
    for name in ("engine/model.xml", "engine/optimization_parameters.xml"):
        path = run / name
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            raise ConfigurationError(f"Fixed Shooting input missing or linked: {name}")
        xml[name] = path.read_bytes()
    return xml


def _verified_shooting_config(config, run, seed, *, xml=None):
    """Reconcile the candidate YAML with profiles bound at preparation."""
    from diffeoforge.config import ConfigurationError
    from diffeoforge.reference_production import active, verify_source
    from diffeoforge.strict_json import load_strict_json_object

    # A candidate is written before preparation binds its surface reduction
    # and joint search. Replay only the values sealed by its learned seed. A new
    # default must never be inferred for an existing field.
    if "source_manifest_sha256" in seed:
        path = run / "manifest.json"
        if path.is_symlink() or not path.is_file():
            raise ConfigurationError("Fixed Shooting source manifest missing or linked")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != seed["source_manifest_sha256"]:
            raise ConfigurationError("Fixed Shooting source manifest changed")
        manifest = load_strict_json_object(raw, path, label="Fixed Shooting source manifest")
        effective = manifest["effective_config"]
        protected = manifest["protected_artifacts"]
        inputs = dict(_shooting_xml(run) if xml is None else xml)
        name = "engine/sitecustomize.py"
        adapter = run / name
        # A historical run can omit the adapter only if it never declared one.
        if active(effective) or adapter.exists() or adapter.is_symlink() or any(
            row["path"] == name for row in protected
        ):
            if adapter.is_symlink() or not adapter.is_file():
                raise ConfigurationError(f"Fixed Shooting input missing or linked: {name}")
            inputs[name] = adapter.read_bytes()
        for name, payload in inputs.items():
            rows = [r for r in protected if r["path"] == name]
            if (len(rows) != 1 or rows[0].get("bytes") != len(payload)
                    or rows[0].get("sha256") != hashlib.sha256(payload).hexdigest()):
                raise ConfigurationError(f"Fixed Shooting incompatible protected input: {name}")
        verify_source(run, effective, exact=True)
        for section, key in (
            ("runtime", "surface_reduction"), ("optimization", "line_search_profile"),
        ):
            profile = effective[section].get(key)
            settings = config.get(section, {})
            if profile is not None and key not in settings:
                config = {**config, section: {**settings, key: profile}}
    verify_source(run, config)
    return config


def shoot(
    config,
    seed_root: Path,
    seed,
    destination: Path,
    count: int,
    *,
    cancelled=lambda: False,
    event_callback=None,
    surface_only=None,
    precision=None,
    point_cloud=False,
    material_grid=False,
    use_rk2=None,
):
    if type(count) is not int or count < 2:
        raise ValueError("Shooting needs at least two timepoints")
    run = Path(seed["source_run_directory"])
    reject_experimental_shooting(config, run)
    from diffeoforge.reference_production import active, shooting_source

    xml = _shooting_xml(run)
    config = _verified_shooting_config(config, run, seed, xml=xml)
    if "python_child_isolation" in config.get("project", {}).get("parameter_provenance", {}):
        from copy import deepcopy

        from diffeoforge.reference_finite_accepted_guard import clear_runtime_markers

        config = deepcopy(config)
        clear_runtime_markers(config)
    destination.mkdir(parents=True, exist_ok=False)
    source = destination / "source"
    engine = destination / "engine"
    source.mkdir()
    engine.mkdir()
    (destination / "output").mkdir()
    names = {
        "template": "estimated-template.vtk",
        "control_points": "control-points.txt",
        "momenta": "endpoint-momenta.txt",
    }
    for role, name in names.items():
        bound = seed["files"][role]
        path = seed_root / bound["copy"]
        if sha256_file(path) != bound["sha256"]:
            raise ValueError("Fixed Shooting source changed")
        shutil.copyfile(path, source / name)
    model_bytes = xml["engine/model.xml"]
    transport = None
    ordered = False
    if material_grid:
        if precision != "float64" or surface_only is None or point_cloud:
            raise ValueError("Fixed material transport requires one Float64 surface")
        original = read_vtk_polydata(source / names["template"])
        transport = _material_geometry(original, cancelled=cancelled)
        ordered = not active(config) and bool(transport["float32_invalid_normals"])
        if ordered:
            # Deformetrica 4.3 SurfaceMesh discards faces using Float32 normals
            # even for a Double flow. Landmark transports the same ordered xyz
            # with their original POLYGONS intact, without computing normals.
            from diffeoforge.regional_fit import _save

            _save(source / "ordered-grid.vtk", original.vertices, original.triangles)
        del original
    if surface_only is not None or precision is not None:
        import xml.etree.ElementTree as ET

        model = ET.fromstring(model_bytes)
        if surface_only is not None:
            template = model.find("template")
            matches = [obj for obj in template if obj.attrib.get("id") == surface_only]
            if len(matches) != 1:
                raise ValueError("Fixed regional evaluation needs one declared global surface")
            for obj in list(template):
                if obj not in matches:
                    template.remove(obj)
            if point_cloud or ordered:
                matches[0].find("deformable-object-type").text = "Landmark"
                matches[0].find("attachment-type").text = "landmark"
        if precision is not None:
            if precision not in {"float32", "float64"}:
                raise ValueError("Unknown fixed-field evaluation precision")
            model.find("dtype").text = precision
        model_bytes = ET.tostring(model, encoding="utf-8")
    shooting = _render_shooting_model(model_bytes)
    if ordered:
        model = ET.fromstring(shooting)
        model.find("./template/object/filename").text = "../source/ordered-grid.vtk"
        shooting = ET.tostring(model, encoding="utf-8", xml_declaration=True)
    (engine / "model.xml").write_bytes(shooting)
    (engine / "optimization_parameters.xml").write_bytes(xml["engine/optimization_parameters.xml"])
    if use_rk2 is not None:
        import xml.etree.ElementTree as ET

        if type(use_rk2) is not bool:
            raise ValueError("Fixed-field RK2 selection must be explicit")
        parameters = ET.parse(engine / "optimization_parameters.xml")
        for name in ("use-rk2", "use-rk2-for-shoot", "use-rk2-for-flow"):
            for old in parameters.getroot().findall(name):
                parameters.getroot().remove(old)
        ET.SubElement(parameters.getroot(), "use-rk2").text = "on" if use_rk2 else "off"
        parameters.write(engine / "optimization_parameters.xml", encoding="utf-8")
    from diffeoforge._fixed_replay import active_session, session_adapter

    session = active_session(config, seed, destination, precision, use_rk2)
    if session is None:
        adapter = ADAPTER + ("\nordered_grid = True\n" if ordered else "")
    else:
        adapter = session_adapter(_GEODESIC)
    (engine / "sitecustomize.py").write_text(shooting_source(config) + adapter, encoding="utf-8")
    artifacts = {
        str(p.relative_to(destination)): sha256_file(p)
        for p in destination.rglob("*")
        if p.is_file()
    }
    command = build_shooting_command(config, destination)
    started = time.monotonic()
    next_progress = started

    def progress():
        nonlocal next_progress
        if event_callback and time.monotonic() >= next_progress:
            next_progress = time.monotonic() + 1
            event_callback(dict(
                event="qualification_progress", phase="fixed_shooting", timepoints=count,
                completed_subjects=len(list((destination / "output").glob("*__grid.json"))),
                total_subjects=len(seed["subject_labels"]),
                elapsed_seconds=time.monotonic() - started,
            ))

    if session is not None:
        session.compute(command, _host_working_directory(command), destination, count, ordered,
                        cancelled, progress)
    else:
        _single_process(command, config, destination, count, cancelled, progress)
    for path, digest in artifacts.items():
        if sha256_file(destination / path) != digest:
            raise ValueError("Fixed Shooting input changed during computation")
    return _endpoints(destination, seed, count, ordered, point_cloud, transport,
                      cancelled, artifacts)


def _single_process(command, config, destination, count, cancelled, progress):
    from diffeoforge.desktop.windows_job import WindowsKillOnCloseJob

    engine = destination / "engine"
    argv = list(command.argv)
    env = _checked_launch_environment(config, command)
    if argv[0].lower().endswith("wsl.exe"):
        from diffeoforge.backends.deformetrica_reference import _windows_to_wsl

        # env options (including GPU-related -u) must precede assignments.
        pos = argv.index(config["runtime"]["launcher"]["executable"])
        argv[pos:pos] = ["PYTHONPATH=" + _windows_to_wsl(engine), f"DF_PILOT_TIMEPOINTS={count}"]
    elif config["runtime"]["launcher"]["type"] == "native":
        env.update(PYTHONPATH=str(engine), DF_PILOT_TIMEPOINTS=str(count))
    else:
        raise ValueError("Fixed-model qualification currently supports native and WSL launchers")
    job = WindowsKillOnCloseJob() if os.name == "nt" else None
    process = None
    try:
        with (
            (destination / "stdout.log").open("wb") as out,
            (destination / "stderr.log").open("wb") as err,
        ):
            process = subprocess.Popen(
                argv,
                cwd=_host_working_directory(command),
                env=env,
                stdin=subprocess.PIPE,
                stdout=out,
                stderr=err,
                **hidden_windows_process_kwargs(),
            )
            if job:
                job.assign(process)
            while process.poll() is None:
                if cancelled():
                    process.stdin.close()  # Runtime watcher ends even a Linux process behind WSL.
                    process.wait(timeout=30)
                    raise InterruptedError(
                        "Fixed-model qualification cancelled; saved fits retained"
                    )
                progress()
                try:
                    process.wait(timeout=.1)
                except subprocess.TimeoutExpired:
                    pass
            if process.returncode:
                raise ValueError(
                    f"Fixed-model Shooting failed ({process.returncode}); "
                    f"see {destination / 'stderr.log'}"
                )
    finally:
        if process and process.stdin and not process.stdin.closed:
            process.stdin.close()
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=30)
        if job:
            job.close()


def _endpoints(destination, seed, count, ordered, point_cloud, transport, cancelled, artifacts):
    labels = seed["subject_labels"]
    result = {}
    precise = destination / "endpoints"
    precise.mkdir()
    from diffeoforge.regional_fit import _save

    for index, label in enumerate(labels):
        prefix = "Shooting" if len(labels) == 1 else f"Shooting_{index}"
        grid_file = destination / "output" / (prefix + "__grid.json")
        try:
            grid = json.loads(grid_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError(f"Cannot read runtime grid receipt for {prefix}") from error
        # JSON true/false compare equal to 1/0 in Python. Require the native
        # integer count and numeric interval before comparing the actual grid.
        if (
            not isinstance(grid, dict)
            or type(grid.get("timepoints")) is not int
            or any(type(grid.get(key)) not in (int, float) for key in ("tmin", "tmax"))
        ):
            raise ValueError("Runtime grid receipt differs from declaration")
        proof = (grid.pop("initial_xyz", None), grid.pop("final_xyz", None)) if ordered else None
        if grid != dict(root=prefix, timepoints=count, tmin=0, tmax=1):
            raise ValueError("Runtime grid receipt differs from declaration")
        endpoint = destination / "output" / (prefix + "__endpoint.vtk")
        if point_cloud:
            vertices, faces = read_vtk_points(endpoint), None
        else:
            mesh = read_vtk_polydata(endpoint)
            vertices, faces = mesh.vertices, mesh.triangles
            if transport:
                final = _material_geometry(mesh, cancelled=cancelled)
                _verify_material_endpoint(transport, final, proof)
                if ordered:
                    artifacts[str(grid_file.relative_to(destination))] = sha256_file(grid_file)
        # Stock Landmark.write labels even Float64 text as VTK "float". Reuse
        # exact text values with a Double declaration before another field reads
        # them; otherwise VTK silently rounds the next field's input to Float32.
        typed = precise / endpoint.name
        _save(typed, vertices, faces)
        result[label] = typed
    expected = {p.name for p in result.values()}
    if {p.name for p in (destination / "output").glob("*.vtk")} != expected:
        raise ValueError("Unexpected or missing fixed-model endpoints")
    return result, artifacts
