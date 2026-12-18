"""Synthetic search geometry, measured qualification, and precision boundaries."""

import numpy as np
import pytest
from test_pilot_adaptive_native import case, contract_for, declare, finite  # noqa: F401

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_probe_frame, regional_continuation
from diffeoforge import reference_surface_gather as surface
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file


def _arm(tmp_path, purpose="weight_probe", arm="cp_probe", factor=0.5):
    seed = np.array([[0.1, -0.0, 0.3], [0.2, 0.4, 0.5]])
    field = dict(field_sha256=policy.digest("seed"), movement_width=0.37,
                 basis_sha256=native.basis_sha256(seed), control_count=len(seed))
    contract = dict(contract_for(field, [{}]), probe_profile=policy.SEARCH_PROBES)
    points = seed if arm == "baseline_probe" else np.vstack((seed, [[0.4, 0.2, 0.1]]))
    path = tmp_path / "source-grid.txt"
    np.savetxt(path, points, fmt="%.17g")
    basis = dict(path=str(path), sha256=sha256_file(path), count=len(points), spacing=0.125,
                 basis_sha256=native.basis_sha256(points))
    weights = dict(radius_probe=1.0, weight_probe=2.0, refine_probe=4.0)
    decision = dict(purpose=purpose, basis_arm=arm, width_factor=factor,
                    red_weight=weights[purpose],
                    anatomical_approval=False, optimizer_history="new", seed=field)
    marker = dict(version=policy.VERSION, contract=contract, plan=decision, basis_source=basis,
                  basis_relation="unchanged", parent_basis_sha256=basis["sha256"])
    manifest = dict(plan=dict(baseline_effective_values=dict(
        deformation_kernel_width=field["movement_width"] * factor)))
    return points, manifest, marker


def _prepare(root, manifest, marker):
    record = dict(guided=dict(strategy=dict(adaptive_fit=marker)))
    return native.residual_basis(root, manifest, record, [], [])


@pytest.mark.parametrize("arm", ["baseline_probe", "cp_probe"])
@pytest.mark.parametrize("purpose,factor", [
    ("radius_probe", 0.25), ("weight_probe", 0.5), ("refine_probe", 0.75),
    ("weight_probe", 1.0), ("radius_probe", 1.25),
])
def test_search_reuses_ordered_grid_without_adding_controls(tmp_path, purpose, arm, factor):
    original, manifest, marker = _arm(tmp_path, purpose, arm, factor)
    assert native.zero_residual(marker)
    points, spacing, coverage = _prepare(tmp_path, manifest, marker)
    assert np.array_equal(points.view(np.uint64), original.view(np.uint64))
    assert spacing == 0.125 and coverage["unchanged_basis"]
    assert coverage["scope"] == f"declared_{arm}_basis"
    assert coverage["basis_sha256"] == coverage["parent_basis_sha256"]


@pytest.mark.parametrize("change", [
    "legacy", "unknown", "wrong_arm", "width", "factor", "weight", "nested", "prefix",
])
def test_invalid_or_mismatched_comparison_rejected(tmp_path, change):
    points, manifest, marker = _arm(tmp_path)
    if change == "legacy":
        marker["contract"]["probe_profile"] = policy.STABLE_PROBES
    elif change == "unknown":
        marker["plan"]["basis_arm"] = "motion_probe"
    elif change == "wrong_arm":
        marker["plan"]["basis_arm"] = "baseline_probe"
    elif change == "width":
        manifest["plan"]["baseline_effective_values"]["deformation_kernel_width"] += 1e-10
    elif change == "factor":
        marker["plan"]["width_factor"] = True
    elif change == "weight":
        marker["plan"]["red_weight"] = 2.01
    elif change == "nested":
        marker["basis_relation"] = "nested"
    else:
        # A self-consistent file with even one signed bit lost in the parent
        # rows is not the selected nested grid.
        points[0, 1] = 0.0
        path = tmp_path / "source-grid.txt"
        np.savetxt(path, points, fmt="%.17g")
        marker["basis_source"].update(
            sha256=sha256_file(path), basis_sha256=native.basis_sha256(points))
        marker["parent_basis_sha256"] = sha256_file(path)
    with pytest.raises(ValueError):
        _prepare(tmp_path, manifest, marker)


def test_weighted_continuation_receipt_tracks_actual_noise_and_qc(finite, monkeypatch):  # noqa: F811
    seed = native.inspect_field(finite.snapshot, finite.identifier)
    contract = dict(contract_for(seed, finite.marks), probe_profile=policy.SEARCH_PROBES)
    marker = declare(finite, contract, seed, "continue")
    marker["plan"]["red_weight"] = 4.0
    record = finite.snapshot.attachment_comparison
    record["guided"] = finite.info
    # Supply a synthetic result at the native bundle boundary. Use the same
    # objective construction and inspection used for a weighted successor.
    frozen = seed["bundle"]
    surface.prepare_candidate(frozen["config"], record)
    frozen["plan"] = pilot_probe_frame.weighted_plan(record, frozen["plan"])
    monkeypatch.setattr(regional_continuation, "bundle", lambda *_a, **_kw: frozen)
    subject = finite.candidate.metrics["attachment_comparison"]["subjects"]["target.vtk"]
    quality = subject["regional_quality"]
    quality.update({key: True for key in native.HARD_QUALITY_FLAGS})
    quality.update(unmarked_preservation_basis="material_positions",
                   outside_displacement_p95=0.001, temporal_grid_stable=False)
    subject["marked_regions"] = dict(measurements=[
        dict(region=finite.marks[0], repeats=[
            dict(original_to_fit_p95=0.2, fit_to_original_p95=0.4),
            dict(original_to_fit_p95=0.5, fit_to_original_p95=0.1),
        ]),
    ])
    receipt = native.stage_receipt(finite.snapshot, finite.identifier, contract)
    assert receipt["red_weight"] == 4.0
    assert receipt["objective_sha256"] == contract["objective_sha256"]
    assert receipt["red_errors"] == {"R0": 0.5}
    assert not receipt["accepted"] and receipt["quality_warnings"] == ["temporal_grid_stable"]
    frozen["config"]["runtime"]["precision"] = "float32"
    with pytest.raises(ConfigurationError, match="Float64"):
        native.stage_receipt(finite.snapshot, finite.identifier, contract)
    frozen["config"]["runtime"]["precision"] = "float64"
    focus = next(obj for obj in frozen["plan"]["objects"] if obj["id"] == "focus")
    focus["noise_std"] *= 2
    with pytest.raises(ValueError, match="noise"):
        native.stage_receipt(finite.snapshot, finite.identifier, contract)
