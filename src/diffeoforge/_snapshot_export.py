"""Reconstruct one verified joint state through the native deterministic atlas writer."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import numpy as np

from diffeoforge.backends.deformetrica_reference import (
    _dataset_xml,
    _model_xml,
    _optimization_xml,
    build_command,
)
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import read_vtk_polydata, sha256_file
from diffeoforge.reference_calibration_metrics import _safe_staged_input_path
from diffeoforge.reference_fixed_shooting import _host_working_directory
from diffeoforge.reference_pca import (
    read_deformetrica_control_points,
    read_deformetrica_momenta,
)
from diffeoforge.reference_production import shooting_source
from diffeoforge.runs import _checked_launch_environment
from diffeoforge.strict_json import load_strict_json_object
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

# Load only verified numeric arrays. No native pickle, resume, pilot or estimator
# adapter is staged. The native writer performs shooting and residual evaluation.
WRITER = r"""
try:
    import hashlib, json, os, sys, threading, traceback
    from importlib.metadata import version
    from pathlib import Path
    import numpy as np
    from deformetrica.core.estimators.gradient_ascent import GradientAscent
    from deformetrica.core.models.deterministic_atlas import DeterministicAtlas

    if version("deformetrica") != "4.3.0":
        raise RuntimeError("Unexpected Deformetrica version for snapshot export")
    directory = Path(__file__).resolve().parent
    request = json.loads((directory / "request.json").read_text(encoding="utf-8"))
    if request["watch_parent"]:
        def watch_parent():
            try:
                os.read(0, 1)
            finally:
                os._exit(130)
        threading.Thread(target=watch_parent, daemon=True).start()

    def verify(model):
        blocks = dict(model.get_template_data(), control_points=model.get_control_points(),
                      momenta=model.get_momenta())
        digests = {name: hashlib.sha256(value.tobytes(order="C")).hexdigest()
                   for name, value in blocks.items()}
        if (digests != request["arrays"]
                or any(x.dtype != np.float64 or not np.isfinite(x).all()
                       for x in blocks.values())):
            raise RuntimeError("Native snapshot differs from the verified parameter blocks")

    def restore(self):
        model = self.statistical_model
        if (not isinstance(model, DeterministicAtlas) or hasattr(self, "_df_restored")
                or list(self.dataset.subject_ids) != request["subjects"]):
            raise RuntimeError("Unexpected model, export count or subject order")
        with np.load(str(directory / "arrays.npz"), allow_pickle=False) as arrays:
            model.set_template_data({"landmark_points": arrays["landmark_points"]})
            model.set_control_points(arrays["control_points"])
            model.set_momenta(arrays["momenta"])
        verify(model)
        self._df_restored = True

    def write(self):
        if not getattr(self, "_df_restored", False):
            raise RuntimeError("No verified state for export")
        self._df_restored = False
        model = self.statistical_model
        verify(model)
        model.write(self.dataset, self.population_RER, self.individual_RER, self.output_dir)
        verify(model)
        with (directory / "receipt.json").open("x", encoding="utf-8") as stream:
            json.dump(dict(request, optimization_executed=False, deformetrica="4.3.0"),
                      stream, allow_nan=False)

    def forbidden(*args, **kwargs):
        raise RuntimeError("Optimization forbidden in saved atlas analysis")

    GradientAscent.update = restore
    GradientAscent.write = write
    GradientAscent._load_state_file = forbidden
    GradientAscent._evaluate_model_fit = forbidden
    DeterministicAtlas.compute_log_likelihood = forbidden
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
"""


def _launch(root, config, cancelled):
    from diffeoforge.desktop.windows_job import WindowsKillOnCloseJob

    command = build_command(config, root)
    environment = _checked_launch_environment(config, command)
    job = WindowsKillOnCloseJob() if os.name == "nt" else None
    process = None
    try:
        log = root / "export.log"
        with log.open("xb") as stream:
            process = subprocess.Popen(
                command.argv,
                cwd=_host_working_directory(command),
                env=environment,
                stdin=subprocess.PIPE,
                stdout=stream,
                stderr=subprocess.STDOUT,
                **hidden_windows_process_kwargs(),
            )
            if job:
                job.assign(process)
            while process.poll() is None:
                if cancelled():
                    raise InterruptedError("Snapshot export cancelled")
                try:
                    process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
        if process.returncode:
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 2048))
                tail = stream.read().decode("utf-8", errors="replace")
            raise ConfigurationError(
                f"Native snapshot export failed ({process.returncode}): {tail}"
            )
    finally:
        if process and process.stdin:
            process.stdin.close()
        if process and process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if job:
            job.close()


def _stage_surfaces(root, run, manifest):
    sources = []
    for record in manifest["inputs"]:
        path = _safe_staged_input_path(run, record)
        if record["role"] not in ("template", "subject"):
            raise ConfigurationError("Ambiguous atlas input")
        target = root / record["role"] / path.name
        if target.exists():
            raise ConfigurationError("Duplicate atlas input")
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(path, target)
        if sha256_file(target) != record["geometry"]["sha256"]:
            raise ConfigurationError("Staged snapshot input changed during copying")
        sources.append(target)
    templates = [p for p in sources if p.parent.name == "template"]
    subjects = [p for p in sources if p.parent.name == "subject"]
    if len(templates) != 1 or len(subjects) != manifest["input_count"]["subjects"]:
        raise ConfigurationError("Incomplete atlas inputs")
    return templates[0], subjects


def _check_outputs(output, template, labels, config, parameters):
    prefix = "DeterministicAtlas__"
    estimated = prefix + "EstimatedParameters__"
    object_id = config["model"]["object_id"]
    suffix = template.suffix
    steps = config["model"]["deformation"]["timepoints"]
    original = read_vtk_polydata(template)
    atlas = output / (estimated + "Template_" + object_id + suffix)
    mesh = read_vtk_polydata(atlas)
    controls = read_deformetrica_control_points(
        output / (estimated + "ControlPoints.txt"),
        expected_count=len(parameters["control_points"]),
    )
    momenta = read_deformetrica_momenta(output / (estimated + "Momenta.txt"))
    if (mesh.triangles != original.triangles
            or not np.array_equal(mesh.vertices, parameters["landmark_points"])
            or not np.array_equal(controls, parameters["control_points"])
            or not np.array_equal(momenta, parameters["momenta"])):
        raise ConfigurationError("Exported geometry or fields differ from the snapshot")
    residuals = np.loadtxt(output / (estimated + "Residuals.txt"), dtype=np.float64)
    if residuals.shape != (len(labels),) or not np.isfinite(residuals).all():
        raise ConfigurationError("Missing or invalid native residuals")
    reconstructions = []
    for label in labels:
        name = f"{object_id}__subject_{label}"
        endpoint = output / (prefix + "Reconstruction__" + name + suffix)
        for k in range(steps):
            flow = output / (prefix + f"flow__{name}__tp_{k}" + suffix)
            if not flow.is_file() or flow.stat().st_size == 0:
                raise ConfigurationError("Missing native atlas flow mesh")
            expected = atlas if k == 0 else endpoint
            if k in (0, steps - 1) and sha256_file(flow) != sha256_file(expected):
                raise ConfigurationError("Native flow endpoints differ from exported meshes")
        reconstructions.append(endpoint)
    return atlas, reconstructions, residuals


def export_state(work: Path, run: Path, snapshot: dict, cancelled):
    manifest = snapshot["manifest"]
    config = deepcopy(manifest["effective_config"])
    config["output"].pop("process_control", None)
    config["optimization"]["max_iterations"] = 0
    template, subjects = _stage_surfaces(work, run, manifest)
    labels = [p.name for p in subjects]
    if labels != list(snapshot["state"]["subject_labels"]):
        raise ConfigurationError("Snapshot and staged specimen order differ")
    engine = work / "engine"
    engine.mkdir()
    output = work / "output"
    output.mkdir()
    arrays = snapshot["parameters"]
    if (set(arrays) != {"landmark_points", "control_points", "momenta"}
            or any(a.dtype != np.float64 or not np.isfinite(a).all() for a in arrays.values())
            or arrays["control_points"].shape != (len(arrays["control_points"]), 3)
            or arrays["momenta"].shape != (len(labels), len(arrays["control_points"]), 3)
            or arrays["landmark_points"].shape != (len(read_vtk_polydata(template).vertices), 3)):
        raise ConfigurationError("Invalid snapshot model parameters")
    request = {
        "subjects": labels,
        "watch_parent": config["runtime"]["launcher"]["type"] != "container",
        "state_sha256": snapshot["state"]["sha256"],
        "arrays": {key: hashlib.sha256(value.tobytes()).hexdigest()
                   for key, value in arrays.items()},
    }
    (engine / "request.json").write_text(json.dumps(request), encoding="utf-8")
    np.savez(engine / "arrays.npz", **arrays)
    # Initialize directly on the saved basis, including a non-default learned grid.
    np.savetxt(engine / "controls.txt", arrays["control_points"], fmt="%.17g")
    model = _model_xml(config, Path("..") / template.relative_to(work), Path("controls.txt"))
    dataset = _dataset_xml(config, [Path("..") / p.relative_to(work) for p in subjects])
    (engine / "model.xml").write_bytes(model)
    (engine / "data_set.xml").write_bytes(dataset)
    (engine / "optimization_parameters.xml").write_bytes(_optimization_xml(config))
    adapter = shooting_source(config) + WRITER
    (engine / "sitecustomize.py").write_text(adapter, encoding="utf-8", newline="\n")
    protected = {p: sha256_file(p) for p in [template, *subjects, *engine.iterdir()]}
    _launch(work, config, cancelled)
    if any(sha256_file(p) != digest for p, digest in protected.items()):
        raise ConfigurationError("Saved-state export inputs were modified")
    receipt = engine / "receipt.json"
    observed = load_strict_json_object(receipt.read_bytes(), receipt, label="Export receipt")
    if observed != dict(request, optimization_executed=False, deformetrica="4.3.0"):
        raise ConfigurationError("Missing unchanged-state confirmation")
    for path in output.glob("*_info.log"):
        path.unlink()
    atlas, reconstructions, residuals = _check_outputs(output, template, labels, config, arrays)
    return template, subjects, atlas, reconstructions, residuals, observed
