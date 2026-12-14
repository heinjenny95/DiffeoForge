"""Prepare real regional manifests on a synthetic saved field, without a solver."""

import shutil
from types import SimpleNamespace

import numpy as np
import pytest
from test_pilot_adaptive_native import contract_for, declare
from test_regional_continuation import case as _case

from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import regional_evaluation, regional_joint_surface, regional_pilot, result_report
from diffeoforge.mesh import sha256_file
from diffeoforge.pilot_adaptive_fit import WIDE_PROBES
from diffeoforge.regional_fit import read_plan


@pytest.fixture
def parent(tmp_path, monkeypatch, request):
    case = _case.__wrapped__(tmp_path, monkeypatch, request)
    source = tmp_path / "source.vtk"
    saved = case.run / "output/Fixture__Reconstruction__surface__subject_target.vtk.vtk"
    shutil.copyfile(source, saved)
    report = SimpleNamespace(
        manifest=dict(effective_config=case.config),
        inventory=[dict(path=saved.name, sha256=sha256_file(saved))],
    )
    monkeypatch.setattr(result_report, "collect_run_report", lambda *_: report)
    monkeypatch.setattr(regional_evaluation, "endpoint", lambda *_: None)
    field = case.inputs
    receipt = dict(
        source_run=str(case.run),
        source_manifest_sha256=sha256_file(case.run / "manifest.json"),
        endpoint=dict(path=str(source), sha256=sha256_file(source)),
        reference_source=dict(path=str(source), sha256=sha256_file(source)),
        field_paths=dict(
            control_points=str(field.control_points_path), momenta=str(field.momenta_path)
        ),
        controls_sha256=sha256_file(field.control_points_path),
        momenta_sha256=sha256_file(field.momenta_path),
        integrator="rk2",
        precision="float64",
        timepoints=73,
        starting_frame_qualification=dict(temporal_stable=True),
    )
    subject = case.candidate.metrics["attachment_comparison"]["subjects"]["target.vtk"]
    subject["regional_quality"]["evaluation"] = receipt
    case.info["feedback"]["target"] = "target.vtk"
    case.info["strategy"]["anchor"] = case.ref
    case.recipe.update(symptom="unsure", guide_noise=None)
    case.marks[:] = [
        dict(center=[x, 0, 0], radius=0.95, symptom="unsure", purpose="problem")
        for x in (-1.6, 1.6)
    ]
    return case


def prepare(case, purpose, basis=None, *, wide=False):
    root = case.tmp / purpose
    root.mkdir()
    for name in ("source.vtk", "target.vtk"):
        shutil.copyfile(case.tmp / name, root / name)
    record = dict(refinement=dict(reference=case.ref), guided=case.info)
    width = 0.4
    if purpose != "unbounded":
        field = dict(
            field_sha256="a" * 64,
            reference=case.ref,
            control_points_path=str(case.inputs.control_points_path),
            control_count=len(case.cp),
            basis_sha256=native.basis_sha256(case.cp),
            movement_width=width,
            red_errors={"R0": 0.2, "R1": 0.2},
        )
        contract = contract_for(field, case.marks)
        if wide:
            contract["probe_profile"] = WIDE_PROBES
        if purpose == "warm":
            contract["residual_start"] = True
        marker = declare(case, contract, field, purpose)
        marker["plan"]["initialization"] = "zero_residual"
        if basis:
            marker.update(basis_source=basis, parent_basis_sha256=basis["sha256"])
            width *= 0.5 if wide else 0.7
    manifest = dict(
        inputs=dict(
            template=dict(copy="source.vtk", sha256=sha256_file(root / "source.vtk")),
            subjects=[
                dict(
                    filename="target.vtk",
                    copy="target.vtk",
                    sha256=sha256_file(root / "target.vtk"),
                )
            ],
        ),
        plan=dict(baseline_effective_values=dict(deformation_kernel_width=width)),
    )
    prepared = regional_pilot.bind(root, manifest, record)
    regional_pilot.verify(root, manifest, prepared)
    declaration = prepared["regional_objective"]
    plan = read_plan(dict(project=dict(parameter_provenance=dict(regional_fit=declaration))))
    row = prepared["controls"]
    actual = adaptive._basis(root / row["copy"], row["spacing"])
    assert actual["sha256"] == row["sha256"] and actual["count"] == row["count"]
    return actual, plan["residual"]["control_coverage"]


@pytest.mark.parametrize("joint", [False, True])
@pytest.mark.parametrize("wide", [False, True])
def test_controlled_comparison_keeps_the_declared_basis_across_preparation(parent, joint, wide):
    if joint:
        parent.recipe["joint_surface"] = regional_joint_surface.VERSION
    previous = adaptive._basis(parent.inputs.control_points_path, 0.4)
    baseline, coverage = prepare(parent, "baseline_probe", wide=wide)
    assert baseline["basis_sha256"] == previous["basis_sha256"]
    assert coverage is None
    expanded, added = prepare(parent, "cp_probe", wide=wide)
    assert expanded["count"] > previous["count"]
    assert expanded["basis_sha256"] == added["basis_sha256"]
    points = np.loadtxt(expanded["path"])
    assert np.array_equal(points[: len(parent.cp)].view(np.uint64), parent.cp.view(np.uint64))
    narrower, reused = prepare(parent, "motion_probe", expanded, wide=wide)
    assert narrower["basis_sha256"] == expanded["basis_sha256"] == reused["basis_sha256"]
    assert narrower["spacing"] == expanded["spacing"]
    assert adaptive._basis(parent.inputs.control_points_path, 0.4) == previous


def test_zero_residual_warm_step_keeps_the_exact_incoming_controls(parent, monkeypatch):
    from diffeoforge import regional_search

    parent.recipe.update(
        control_support="source-target-coverage-v1", joint_surface=regional_joint_surface.VERSION
    )
    monkeypatch.setattr(regional_search, "controls", lambda *a, **k: pytest.fail("rebuilt basis"))
    basis, coverage = prepare(parent, "warm")
    assert basis["basis_sha256"] == native.basis_sha256(parent.cp)
    assert coverage is None


def test_non_adaptive_residual_still_covers_actual_material(parent):
    basis, coverage = prepare(parent, "unbounded")
    assert coverage["actual_material"]["controls_after"] == basis["count"]
    assert coverage["actual_material"]["material_vertices"] > 0


def test_adaptive_learned_field_forbids_silent_residual_replacement(tmp_path):
    from diffeoforge import regional_residual

    marker = dict(plan=dict(initialization="learned"))
    record = dict(guided=dict(strategy=dict(adaptive_fit=marker)))
    with pytest.raises(ValueError, match="cannot switch"):
        regional_residual.bind(tmp_path, {}, record, {})
    assert not list(tmp_path.iterdir())
