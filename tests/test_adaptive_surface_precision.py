"""Synthetic adaptive native-runtime assets, precision boundaries and continuation."""

import ast
import copy
import hashlib
import json
import math
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from test_reference_finite_accepted_guard import config_fixture, render
from test_regional_continuation import case, prepared  # noqa: F401

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import reference_surface_gather as surface
from diffeoforge.config import ConfigurationError, load_config, validate_schema
from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata
from diffeoforge.reference_finite_accepted_guard import clear_runtime_markers


def action(profile=policy.STABLE_PROBES):
    marker = dict(version=policy.VERSION, contract=dict(probe_profile=profile))
    return dict(guided=dict(strategy=dict(adaptive_fit=marker)))


def seal_runtime(run):
    """Create the synthetic worker binding used by the field/continuation fixtures."""
    from diffeoforge import reference_varifold as fused

    module = run / "engine/fused_varifold.py"
    module.write_bytes(fused.SOURCE)
    policy = dict(profile=fused.PROFILE, sha256=sha256_file(module))
    (run / "engine/guard-policy.json").write_text(json.dumps(dict(fused_varifold=policy)))
    receipt = run / "output" / fused.RECEIPT
    receipt.write_text(json.dumps(dict(policy, attachment_sha256=fused.ATTACHMENT,
                                       kernel_sha256=fused.KERNEL, genred_sha256=fused.REDUCTION)))
    return receipt


def test_guarded_double_precision_survives_real_preparation(tmp_path, monkeypatch):
    from diffeoforge import reference_fixed_shooting as shooting
    from diffeoforge.runs import prepare_run, verify_prepared_run

    config = config_fixture(tmp_path)
    surface.prepare_candidate(config, action())
    path = tmp_path / "stable.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    surface.validate_candidate(load_config(path), action())
    run = prepare_run(path, run_id="stable")
    manifest = verify_prepared_run(run)
    assert manifest["effective_config"]["runtime"]["precision"] == "float64"
    runtime = run / "engine"
    assert "<dtype>float64</dtype>" in (runtime / "model.xml").read_text()
    assert (runtime / "cpu_surface_gather.py").read_bytes() == surface.DOUBLE_SOURCE
    compiled = ast.parse(surface.DOUBLE_SOURCE, feature_version=(3, 8))
    assert compiled.body
    assert json.loads((runtime / "guard-policy.json").read_bytes())["surface_gather"] == {
        "declaration": surface.DOUBLE_GATHER,
        "sha256": hashlib.sha256(surface.DOUBLE_SOURCE).hexdigest(),
    }
    # Fixed evaluation derives a separate command without optimizer hooks.
    # Its XML must still request the saved model's precision.
    seed = dict(source_run_directory=str(run), files={})
    for role, name in (("template", "source.vtk"), ("control_points", "controls.txt"),
                       ("momenta", "momenta.txt")):
        seed["files"][role] = dict(copy=name, sha256=sha256_file(tmp_path / name))

    class Prepared(Exception):
        pass

    def check_derived(derived, destination):
        validate_schema(derived)
        assert not surface.double_surface(derived)
        assert "<dtype>float64</dtype>" in (destination / "engine/model.xml").read_text()
        raise Prepared

    monkeypatch.setattr(shooting, "build_shooting_command", check_derived)
    original = copy.deepcopy(config)
    with pytest.raises(Prepared):
        shooting.shoot(config, tmp_path, seed, tmp_path / "fixed", 37, precision="float64",
                       surface_only=config["model"]["object_id"], material_grid=True)
    assert config == original


def test_fixed_check_publishes_only_a_complete_uninterrupted_cohort(tmp_path, monkeypatch):
    from test_reference_integration_check import _fourth

    from diffeoforge import reference_calibration_study as study
    from diffeoforge import reference_pilot_completion as completion

    runner, _ = _fourth(tmp_path, monkeypatch)
    done = runner.run_current_stage()
    root = done.study_directory
    candidate = done.candidates[0]
    identifier = candidate.candidate_id
    n = load_config(candidate.config_path)["model"]["deformation"]["timepoints"]
    counts = [n, 2 * n - 1, 4 * n - 3]
    labels = sorted(s.filename for s in done.plan.selected_pilot_subjects)
    template = next((root / "inputs/template").glob("*.vtk"))
    mesh = read_vtk_polydata(template)
    recons = dict.fromkeys(labels, template)
    calls = []

    def translate(config, folder, seed, destination, count, **kwargs):
        calls.append(count)
        assert seed["subject_labels"] == labels
        assert config["model"]["deformation"]["timepoints"] == n
        for bound in seed["files"].values():
            assert sha256_file(folder / bound["copy"]) == bound["sha256"]
        # Distinct known displacements for reconstruction -> n, n -> 2n-1,
        # and 2n-1 -> 4n-3 expose skipped or swapped comparisons.
        delta = (1e-6, .003001, .004001)[counts.index(count)]
        endpoints = {}
        for factor, name in enumerate(labels, start=1):
            xyz = [(x, y, z + factor * delta) for x, y, z in mesh.vertices]
            endpoints[name] = write_vtk_polydata(destination / name, xyz, mesh.triangles)
        return endpoints, {}

    monkeypatch.setattr(completion, "shoot", translate)
    monkeypatch.setattr(completion.legacy, "_reconstructions", lambda _: (None, recons))
    for stop in (0, 1, 3):
        runner = study.ReferenceCalibrationStudyRunner(root)

        def cancel(sample, stop=stop, runner=runner):
            if len(sample.endpoints) == stop:
                runner.request_cancel()

        calls.clear()
        completion.run(runner, candidate_id=identifier, preview_callback=cancel)
        assert calls == counts[:stop]
        reopened = study.load_reference_calibration_study(root)
        assert identifier not in completion.evidence(reopened)
        with pytest.raises(ValueError, match="integration evidence"):
            completion.decision(reopened, identifier)

    runner = study.ReferenceCalibrationStudyRunner(root)
    with monkeypatch.context() as patch:
        def partial_grid(*args, **kwargs):
            endpoints, artifacts = translate(*args, **kwargs)
            endpoints.pop(labels[-1])
            return endpoints, artifacts

        patch.setattr(completion, "shoot", partial_grid)
        with pytest.raises(ValueError, match="complete cohort"):
            completion.run(runner, candidate_id=identifier)
    missing = recons.pop(labels[-1])
    with pytest.raises(ValueError, match="complete cohort"):
        completion.run(runner, candidate_id=identifier)
    assert not list((root / "integration-checks").glob("*/receipt.json"))
    recons[labels[-1]] = missing
    calls.clear()
    checked = completion.run(runner, candidate_id=identifier)
    assert calls == counts
    receipt = completion.evidence(checked)[identifier]["receipt"]
    assert receipt["integration_pass"] is True
    comparisons = (
        (receipt["roundtrip"], 1e-6),
        (receipt["integration"][f"{counts[0]}->{counts[1]}"], .003),
        (receipt["integration"][f"{counts[1]}->{counts[2]}"], .001),
    )
    for factor, name in enumerate(labels, start=1):
        target = read_vtk_polydata(root / "inputs/subjects" / name)
        scale = math.hypot(*(max(axis) - min(axis) for axis in zip(*target.vertices, strict=True)))
        for rows, delta in comparisons:
            expected = dict.fromkeys(("rms", "p95", "maximum"), factor * delta / scale)
            assert rows[name] == pytest.approx(expected, abs=1e-15)
    assert not checked.visual_reviews
    for reviews in ({}, {identifier: False}):
        with pytest.raises(ValueError, match="Review"):
            completion.decision(replace(checked, visual_reviews=reviews), identifier)


def test_old_profile_does_not_change_precision_or_render_new_adapter(tmp_path):
    config = config_fixture(tmp_path)
    surface.prepare_candidate(config, action(policy.WIDE_PROBES))
    validate_schema(config)
    assert config["runtime"]["precision"] == "float32"
    assert render(config)["cpu_surface_gather.py"] == surface.SOURCE
    with pytest.raises(ConfigurationError, match="Float64"):
        surface.validate_candidate(config, action())
    config["runtime"]["precision"] = "float64"
    with pytest.raises(ConfigurationError):
        validate_schema(config)


@pytest.mark.parametrize("change", ["isolation", "precision"])
def test_half_applied_profile_is_invalid_at_load_launch_and_render(tmp_path, change):
    config = config_fixture(tmp_path)
    surface.prepare_candidate(config, action())
    if change == "isolation":
        config["project"]["parameter_provenance"].pop("python_child_isolation")
    else:
        config["runtime"]["precision"] = "float32"
    with pytest.raises(ConfigurationError):
        validate_schema(config)
    with pytest.raises(ConfigurationError, match="Float64"):
        surface.validate_candidate(config, action())
    with pytest.raises(ConfigurationError, match="Float64"):
        render(config)


def _gather():
    """Run the exact generated functions under local Torch, without a worker."""
    torch = pytest.importorskip("torch")
    install = next(node for node in ast.parse(surface.DOUBLE_SOURCE).body
                   if isinstance(node, ast.FunctionDef) and node.name == "install")
    functions = [node for node in install.body if isinstance(node, ast.FunctionDef)]
    namespace = dict(
        torch=torch,
        default=SimpleNamespace(tensor_integer_type=torch.LongTensor),
        utilities=SimpleNamespace(move_data=lambda x, dtype, device: x.type(dtype).to(device)),
        original_get=lambda cached, points, scalar, integer, device: cached.type(scalar),
    )
    module = ast.Module(body=functions, type_ignores=[])
    exec(compile(module, "cpu_surface_gather.py", "exec"), namespace)
    return torch, namespace["selected"], namespace["get"]


def test_static_and_moving_normals_retain_thin_faces_and_derivatives():
    torch, gather, cached = _gather()
    # This first edge disappears at Float32. Keep all faces, including their order.
    points = torch.tensor([[1., 1., 1.], [1. + 1e-9, 1., 1.], [1., 2., 1.],
                           [0., 0., 0.], [0., 2., 2.]], dtype=torch.float64, requires_grad=True)
    faces = torch.tensor([[0, 1, 2], [0, 2, 3], [0, 2, 4], [2, 3, 4]])
    assert torch.equal(points[0].float(), points[1].float())
    a, b, c = [points[index] for index in faces.T]
    expected = torch.cross(b - a, c - a, dim=1) / 2
    centers, normals = gather(points, faces)
    assert torch.equal(normals, expected)
    assert torch.equal(cached(normals), expected)
    assert torch.equal(centers, (a + b + c) / 3)
    old = None
    for _ in range(3):
        centers, normals = gather(points, faces, tensor_scalar_type=torch.DoubleTensor)
        areas = torch.norm(normals, 2, 1)
        unit = normals / areas[:, None]
        objective = (unit[:, 2].square() * areas).sum() + centers.square().sum()
        gradient, = torch.autograd.grad(objective, points)
        assert torch.isfinite(gradient).all()
        if old is not None:
            assert torch.equal(gradient, old)
        old = gradient
    with pytest.raises(RuntimeError, match="Float64"):
        gather(points.float(), faces)
    with pytest.raises(RuntimeError, match="Float64"):
        cached(normals, tensor_scalar_type=torch.FloatTensor)
    bad = points.detach().clone()
    bad[1] = bad[0]
    with pytest.raises(RuntimeError, match="zero-area"):
        gather(bad, faces)


@pytest.mark.parametrize("extension", [True, False])
@pytest.mark.parametrize("fused", [False, True])
def test_same_objective_copies_verified_precision_and_matrix(case, extension, fused):  # noqa: F811
    from diffeoforge import regional_continuation as continuation
    from diffeoforge import regional_coordinates as coordinates
    from diffeoforge import regional_pilot
    from diffeoforge.reference_varifold import PROFILE

    source = case.config
    cp = case.inputs.control_points_path
    source["model"]["deformation"]["initial_control_points"] = str(cp)
    record = action(policy.ITERATIVE_PROBES if fused else policy.STABLE_PROBES)
    if fused:
        source["runtime"].update(device="cuda", kernel_backend="keops",
                                 launcher=dict(type="wsl", distribution="Ubuntu",
                                               executable="/bin/deformetrica"))
        record["guided"]["strategy"]["adaptive_fit"]["contract"]["execution_profile"] = PROFILE
    surface.prepare_candidate(source, record)
    matrix = case.run / "engine/conditioning.npy"
    np.save(matrix, np.eye(2) * 0.002)
    source["project"]["parameter_provenance"]["regional_conditioning"] = dict(
        matrix=str(matrix), version=coordinates.VERSION, sha256=sha256_file(matrix),
        control_points_sha256=sha256_file(cp), controls=2,
    )
    if fused:
        with pytest.raises(ValueError, match="execution evidence"):
            continuation.bundle(case.run)
        receipt = seal_runtime(case.run)
    root, _, record, seals = prepared(
        case, iterations=300 if extension else 8, additional_allowance=extension,
    )
    if fused:
        assert seals[str(receipt)] == sha256_file(receipt)
    if fused and extension:
        contract = record["guided"]["strategy"]["adaptive_fit"]["contract"]
        contract.update(probe_profile=policy.ITERATIVE_PROBES, separate_weights=False,
                        execution_profile=PROFILE)
        policy._contract(contract)
    new = copy.deepcopy(source)
    clear_runtime_markers(new)
    assert "execution_profile" not in new["project"]["parameter_provenance"]
    new["model"]["deformation"].update(
        initial_control_points=str(root / record["controls"]["copy"]),
        initial_momenta=str(root / record["refinement"]["momenta"]["copy"]),
        initial_momenta_subjects=["target.vtk"],
    )
    regional_pilot.configure(new, record)
    surface.prepare_candidate(new, record)
    coordinates.prepare_new(new, root, same_objective=True)
    assert continuation.physics(new) == continuation.physics(source)
    assert surface.double_surface(new)
    assert surface.validate_execution_profile(new) == (PROFILE if fused else None)
    assert render(new)["conditioning.npy"] == matrix.read_bytes()
    (root / "continuation-conditioning.npy").write_bytes(b"changed")
    with pytest.raises(ConfigurationError, match="identity changed"):
        coordinates.validate(new)


def test_adaptive_field_requires_separate_cohort_check(tmp_path, monkeypatch):
    from diffeoforge import pilot_common_basis, pilot_common_projection

    config = config_fixture(tmp_path)
    surface.prepare_candidate(config, action())
    monkeypatch.setattr(pilot_common_projection, "load_config", lambda _: config)
    assert pilot_common_projection._has_composed_endpoint(SimpleNamespace(config_path=None))
    assert not pilot_common_basis.transferable_direct_field(config)
    cohort = copy.deepcopy(config)
    clear_runtime_markers(cohort)
    assert cohort["runtime"]["precision"] == "float32"
    assert not surface.double_surface(cohort)
    assert surface.double_surface(config) and config["runtime"]["precision"] == "float64"
