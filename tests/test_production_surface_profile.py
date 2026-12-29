"""Fresh, historical, successor and downstream surface numerical contracts."""

import ast
import os
import subprocess
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from test_runs import write_run_config

from diffeoforge import reference_production as prod
from diffeoforge.config import ConfigurationError, load_config, validate_schema
from diffeoforge.initialization import initialize_project
from diffeoforge.reference_finite_accepted_guard import clear_runtime_markers
from diffeoforge.reference_optimizer_state import optimizer_model_signature
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.reference_scipy_compat import estimator_adapter_source
from diffeoforge.reference_surface_gather import DOUBLE_GATHER
from diffeoforge.runs import prepare_run, verify_prepared_run
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs


def fresh(tmp_path):
    path = write_run_config(tmp_path)
    config = load_config(path)
    config["runtime"].update(production_profile=prod.PROFILE, precision="float64")
    return path, config


def test_new_project_default_and_historical_compatibility(tmp_path):
    config_path = tmp_path / "atlas.yaml"
    initialize_project(Path(__file__).parents[1] / "examples/synthetic/meshes",
                       units="millimeter", config_path=config_path)
    config = load_config(config_path)
    assert prod.active(config) and config["runtime"]["precision"] == "float64"
    historical = load_config(write_run_config(tmp_path))
    assert not prod.active(historical) and not prod.adapter_source(historical)
    assert not prod.shooting_source(historical)
    assert historical["runtime"]["precision"] == "float32"
    with pytest.raises(ValueError, match="different numerical"):
        prod.check_transfer(config, historical["runtime"])


@pytest.mark.parametrize("change", [
    {"production_profile": "unknown"}, {"precision": "float32"},
    {"numerical_profile": {"version": "current-cpu-f64-v1", "initial_log_likelihood": -1.}},
])
def test_mixed_precision_or_experiment_rejected(tmp_path, change):
    _, config = fresh(tmp_path)
    config["runtime"].update(change)
    with pytest.raises(ConfigurationError):
        validate_schema(config)
    with pytest.raises(ConfigurationError):
        prod.validate(config)


def test_guarded_lbfgs_uses_production_and_preserves_scipy_alias_order(tmp_path):
    from test_reference_finite_accepted_guard import render
    from test_reference_ordinary_guard import ordinary

    from diffeoforge.reference_ordinary_guard import mark, runtime_source

    config = ordinary(tmp_path)
    config["runtime"].update(production_profile=prod.PROFILE, precision="float64")
    mark(config)
    rendered = render(config)
    body = rendered["sitecustomize.py"].decode()
    ast.parse(body, feature_version=(3, 8))
    assert body.index("minimize = _df_message_compat") < body.index(prod.PROFILE)
    assert repr(prod.native_source(config)) in body
    assert rendered["ordinary_guard_runtime.py"] == runtime_source(config)
    assert runtime_source(config) != runtime_source()


def test_profile_is_in_effective_plan_and_replay_uses_identical_arithmetic(tmp_path):
    path, config = fresh(tmp_path)
    config["model"]["deformation"]["initial_control_points"] = "controls.txt"
    (tmp_path / "controls.txt").write_text("0.0678778881234567 0.1 0.9\n0.7 0.8 0.1\n")
    path.write_text(yaml.safe_dump(config))
    plan = plan_reference_preparation(path, run_id="planned")
    run = prepare_run(path, run_id="planned")
    manifest = verify_prepared_run(run)
    effective = manifest["effective_config"]
    body = (run / "engine/sitecustomize.py").read_text()
    ast.parse(body, feature_version=(3, 8))
    assert repr(prod.native_source(effective)) in prod.shooting_source(effective)
    assert repr(prod.native_source(effective)) in body
    assert prod.fingerprint(effective) in body
    assert "_df_sg_install" in body
    row = next(r for r in manifest["protected_artifacts"] if r["path"] == "engine/sitecustomize.py")
    assert row["sha256"] in str(plan)
    labels = ("subject-a.vtk", "subject-b.vtk")
    assert optimizer_model_signature(effective, labels) in body
    changed = deepcopy(effective)
    changed["model"]["deformation"]["use_rk2"] = True
    with pytest.raises(ConfigurationError):
        prod.verify_source(run, changed, exact=True)
    del changed["runtime"]["production_profile"]
    with pytest.raises(ConfigurationError, match="historical"):
        prod.verify_source(run, changed)
    (run / "engine/sitecustomize.py").write_text("pass\n")
    with pytest.raises(ConfigurationError):
        prod.verify_source(run, effective)


def test_same_grid_requires_exact_frozen_controls_only_for_production(tmp_path):
    _, config = fresh(tmp_path)
    field = SimpleNamespace(control_points=np.array([[.1, .2, .3]]),
                            run_report=SimpleNamespace(manifest={"effective_config": config}))
    expected = field.control_points.copy()
    assert prod.matching_controls(field, expected)
    expected[0, 0] += 1.e-12
    assert not prod.matching_controls(field, expected)
    del config["runtime"]["production_profile"]
    assert prod.matching_controls(field, expected)


def test_regional_handoff_retains_binary64_and_profile(tmp_path):
    _, config = fresh(tmp_path)
    config["project"]["parameter_provenance"] = {"surface_gather": DOUBLE_GATHER}
    clear_runtime_markers(config)
    assert config["runtime"]["precision"] == "float64" and prod.active(config)
    assert "surface_gather" not in config["project"]["parameter_provenance"]
    assert prod.PROFILE in estimator_adapter_source(config, labels=("a", "b"))


def test_missing_joint_gradient_state_cannot_be_silently_reinitialized(tmp_path):
    import pickle

    from test_runs import abandon_prepared_run

    from diffeoforge.runs import prepare_resume_run, recover_run

    path, config = fresh(tmp_path)
    path.write_text(yaml.safe_dump(config))
    run = prepare_run(path, run_id="abrupt")
    abandon_prepared_run(run, checkpoint=pickle.dumps({"current_iteration": 1}))
    recover_run(run, reason="lost optimizer", confirm_process_stopped=True)
    with pytest.raises(ConfigurationError, match="gradient and step-size"):
        prepare_resume_run(run, run_id="must-fail")


NATIVE_CHECK = """
import numpy as np
from deformetrica.support.kernels import factory
mesh = Path('mesh.vtk')
mesh.write_text('# vtk DataFile Version 3.0\\nshape\\nASCII\\nDATASET POLYDATA\\n'
    'POINTS 4 float\\n0.12345678901234567 0 0\\n1 0 0\\n0 1 0\\n0 0 1\\n'
    'POLYGONS 3 12\\n3 0 1 2\\n3 0 2 3\\n3 1 2 3\\n')
x, _, cells = Reader.read_file(str(mesh), 3, True)
assert x[0,0] == 0.12345678901234567
src, target = SurfaceMesh(x, cells), SurfaceMesh(x.copy(), cells.copy())
tri = x[cells]
expected = np.cross(tri[:,1] - tri[:,0], tri[:,2] - tri[:,0]) * .5
np.testing.assert_array_equal(src.normals.numpy(), expected)
target.norm = torch.tensor(9999.)
p = torch.from_numpy(x).requires_grad_(True)
for kind in ('current', 'varifold'):
    fn = getattr(MultiObjectAttachment, kind + '_distance')
    for width in (.37, .82):
        kernel = factory('torch', kernel_width=width)
        for transform in (0,1,2):
            if transform == 1:
                target.points[0,1] += .04
            elif transform == 2:
                target.connectivity[0] = [1,2,3]
            fresh_target = SurfaceMesh(target.points.copy(), target.connectivity.copy())
            value = fn(p, src, target, kernel)
            assert torch.equal(value, fn(p, src, fresh_target, kernel))
            cache = target._df_target
            assert torch.equal(value, fn(p, src, target, kernel)) and target._df_target is cache
            assert not cache[-1].requires_grad
            grad, = torch.autograd.grad(value, p)
            assert torch.isfinite(grad).all() and grad.dtype == torch.float64
# Analytic parallel faces. Duplicate the same triangle to cross a tile boundary.
# Each face has area 1/2. All pair kernels share the same vertical separation.
for count in (1, 257):
    triangle = np.array([[0.,0.,1.], [1.,0.,1.], [0.,1.,1.]])
    connectivity = np.tile([[0,1,2]], (count,1))
    obj = SurfaceMesh(triangle.copy(), connectivity)
    kernel = factory('torch', kernel_width=1.)
    for kind in ('current', 'varifold'):
        fn = getattr(MultiObjectAttachment, kind + '_distance')
        for dz in (0., 2.**-30):
            point = torch.tensor(triangle + [0.,0.,dz], requires_grad=True)
            value = fn(point, obj, obj, kernel)
            exact = -0.5 * count**2 * np.expm1(-dz**2)
            np.testing.assert_allclose(float(value), exact, atol=0., rtol=1.e-12)
            derivative, = torch.autograd.grad(value, point)
            np.testing.assert_allclose(float(derivative[:,2].sum()),
                                       count**2 * dz * np.exp(-dz**2), atol=1e-14, rtol=1e-10)
atlas.write_2D_array(x, '.', 'atlas__ControlPoints.txt')
np.testing.assert_array_equal(x, np.loadtxt('atlas__ControlPoints.txt'))
src.write('.', 'surface.vtk')
np.testing.assert_array_equal(x, Reader.read_file('surface.vtk', 3)[0])
try:
    fn(p.float(), src, target, kernel)
except ValueError:
    pass
else:
    raise AssertionError('single precision silently accepted')
"""


def test_native_decimal_roundtrip_and_cache_invalidation(tmp_path):
    python = os.getenv("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
    if not python:
        pytest.skip("Set DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON for the pinned reference")
    script = tmp_path / "production.py"
    script.write_text(prod.native_source({"runtime": {"production_profile": prod.PROFILE}})
                      + NATIVE_CHECK, encoding="utf-8")
    subprocess.run([python, "-B", str(script)], cwd=tmp_path, check=True, timeout=120,
                   **hidden_windows_process_kwargs())


@pytest.mark.parametrize("kind", ["current", "varifold"])
def test_adaptive_cuda_keeps_shared_dense_geometry_and_does_not_restore_sparse_path(
    tmp_path, kind
):
    from test_adaptive_surface_precision import action
    from test_reference_finite_accepted_guard import config_fixture, render

    from diffeoforge import pilot_adaptive_fit as policy
    from diffeoforge import reference_surface_gather as surface
    from diffeoforge import reference_varifold as fused

    config = config_fixture(tmp_path)
    config["runtime"].update(
        production_profile=prod.PROFILE, precision="float64", device="cuda",
        kernel_backend="keops", launcher=dict(type="wsl", distribution="Ubuntu",
                                             executable="/bin/deformetrica"),
    )
    config["model"]["attachment"]["type"] = kind
    record = action(policy.ITERATIVE_PROBES)
    contract = record["guided"]["strategy"]["adaptive_fit"]["contract"]
    profile = fused.CURRENT_PROFILE if kind == "current" else fused.PROFILE
    contract["execution_profile"] = profile
    surface.prepare_candidate(config, record)
    assets = render(config)
    source = prod.native_source(config)
    for text in (source, assets["cpu_surface_gather.py"], assets["fused_varifold.py"]):
        ast.parse(text, feature_version=(3, 8))
    assert "install_dense()" in source and "ranges=" not in source
    assert b"_df_original_faces" in assets["cpu_surface_gather.py"]
    assert b"_df_dense" in assets["fused_varifold.py"]
    assert b"target.norm" not in assets["fused_varifold.py"]
    assert assets["fused_varifold.py"] == fused.source_for(profile, config)
    assert b"install_local" in fused.source_for(fused.LOCAL_PROFILE, config)
    clear_runtime_markers(config)
    assert prod.native_source(config) == source
