"""Verify successive adaptive objectives on synthetic meshes, without running a solver."""

import copy
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_adaptive_residual_basis import parent as parent
from test_pilot_adaptive_native import case, contract_for, declare, finite  # noqa: F401
from test_pilot_probe_frame import _arm
from test_search_native_basis import _arm as grid
from test_search_native_basis import _prepare

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as runner
from diffeoforge import pilot_probe_frame as frames
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_surface_gather as surface
from diffeoforge import regional_continuation, regional_fit, regional_joint_surface, regional_pilot
from diffeoforge.mesh import sha256_file
from diffeoforge.regional_evaluation import MAX_FIELD_CHAIN


def _trial(data, purpose, weights, *, index=2, joint=True):
    if joint:
        data.recipe["joint_surface"] = regional_joint_surface.VERSION
    root, manifest, record = _arm(data, purpose)
    mark = runner.marker(record)
    mark["contract"].update(probe_profile=policy.ITERATIVE_PROBES, separate_weights=joint)
    plan = mark["plan"]
    plan.update(red_weight=1.0, red_weights=weights, round_index=index)
    plan["seed"].update(red_errors=dict.fromkeys(weights, 0.2),
                        red_weights={"R0": 2.0, "R2": 1.0} if joint else weights)
    if purpose in policy.EXTRA_PROBES:
        plan.update(basis_arm="baseline_probe", width_factor=0.875)
        manifest["plan"]["baseline_effective_values"]["deformation_kernel_width"] *= 0.875
    return root, manifest, record


def _xml(data, record):
    config = copy.deepcopy(data.config)
    config["project"]["parameter_provenance"]["regional_fit"] = record["regional_objective"]
    model = ET.fromstring(
        '<model><template><object id="surface"><filename/><noise-std>0.42</noise-std>'
        '</object></template></model>'
    )
    dataset = ET.fromstring("<dataset><subject><visit/></subject></dataset>")
    regional_fit.apply_xml(config, model, dataset)
    return {o.get("id"): float(o.findtext("noise-std")) for o in model.find("template")}


def test_second_round_reuses_its_weighted_baseline_and_only_targets_the_stalled_mark(
        parent, monkeypatch):
    parent.marks.insert(1, dict(center=[0, 0, 5.3], radius=0.17, symptom="unsure", purpose="fixed"))
    root, manifest, record = _trial(parent, "baseline_probe", {"R0": 2., "R2": 1.})
    first = regional_pilot.bind(root, manifest, record)
    regional_pilot.verify(root, manifest, first)
    before = _xml(parent, first)
    assert {"surface", "focus", "focus2", "protect", "fixed"} == set(before)
    original = json.loads(Path(first["regional_objective"]["manifest"]).read_bytes())
    assert original["red_weights"] == {"R0": 2., "R2": 1.}
    path = root / study.STUDY_MANIFEST
    path.write_text(json.dumps(dict(attachment_comparison=first)))
    binding = dict(study_directory=str(root), child_manifest_sha256=sha256_file(path))
    arm = dict(status="completed", plan=runner.marker(first)["plan"], binding=binding)
    unrelated = dict(status="completed", plan=dict(purpose="baseline_probe", round_index=1))
    state = SimpleNamespace(stages=[unrelated, arm])
    monkeypatch.setattr(runner, "_context", lambda _: (parent.tmp / "ledger", state, {}))
    monkeypatch.setattr(study, "_verify_manifest", lambda p: json.loads(
        (p / study.STUDY_MANIFEST).read_bytes()))
    for purpose, value in (("weight_probe", 4.), ("refine_probe", .5)):
        weights = {"R2": value, "R0": 2.}
        root, manifest, record = _trial(parent, purpose, weights)
        bound = regional_pilot.bind(root, manifest, record)
        regional_pilot.verify(root, manifest, bound)
        actual = _xml(parent, bound)
        assert actual == dict(before, focus2=before["focus2"] / math.sqrt(value))
        plan = json.loads(Path(bound["regional_objective"]["manifest"]).read_bytes())
        assert plan["red_weights"] == weights
        assert (plan["residual"]["original_source_grid"]
                == original["residual"]["original_source_grid"])
        assert plan["objects"][2:] == original["objects"][2:]
        # A regular same-objective continuation can copy this exact plan.
        copied = copy.deepcopy(bound)
        strategy = copied["guided"]["strategy"]
        strategy.pop("adaptive_fit")
        strategy["regional_continuation"] = {"marks": parent.marks}
        assert frames.verified_weight(copied, plan) == 1
        for key in ("region_index", "noise_std"):
            altered = copy.deepcopy(plan)
            altered["objects"][1][key] *= 2
            with pytest.raises(ValueError):
                frames.verified_weight(bound, altered)
        runner.marker(bound)["plan"]["round_index"] = 3
        with pytest.raises(ValueError, match="baseline"):
            frames.baseline(bound)


def test_combined_surface_weight_and_identity_are_checked(parent):
    root, manifest, record = _trial(parent, "baseline_probe", {"R0": 4., "R1": 4.}, joint=False)
    bound = regional_pilot.bind(root, manifest, record)
    regional_pilot.verify(root, manifest, bound)
    assert _xml(parent, bound)["focus"] == parent.recipe["focus_noise"] / 2
    plan = json.loads(Path(bound["regional_objective"]["manifest"]).read_bytes())
    mark = runner.marker(bound)
    for weights in ({"R0": 1., "R1": 4.}, {"R0": 4., "R1": True}, {"R0": 4.},
                    {"R0": 4., "R2": 4.}, {"R0": 1., "R1": 1.}):
        mark["plan"]["red_weights"] = weights
        with pytest.raises(ValueError):
            frames.verified_weight(bound, plan)


@pytest.mark.parametrize("factor", [0.375, 0.625, 0.875, 1.125])
def test_intermediate_widths_use_exact_ordered_controls_and_require_v4(tmp_path, factor):
    _, manifest, mark = grid(tmp_path, factor=factor)
    mark["plan"].update(red_weight=1., red_weights={"R0": 2.}, round_index=1)
    with pytest.raises(ValueError, match="width factor"):
        _prepare(tmp_path, manifest, mark)
    mark["contract"].update(probe_profile=policy.ITERATIVE_PROBES, separate_weights=False)
    points, _, binding = _prepare(tmp_path, manifest, mark)
    assert native.basis_sha256(points) == binding["basis_sha256"]
    mark["plan"]["red_weight"] = 2.
    with pytest.raises(ValueError, match="absolute per-mark weights"):
        _prepare(tmp_path, manifest, mark)


@pytest.mark.parametrize("profile", policy.ITERATIVE_PROFILES)
def test_native_continuation_rechecks_weights(finite, monkeypatch, profile):  # noqa: F811
    seed = native.inspect_field(finite.snapshot, finite.identifier)
    contract = dict(contract_for(seed, finite.marks), probe_profile=profile,
                    separate_weights=False)
    marker = declare(finite, contract, seed, "continue")
    marker["plan"].update(red_weight=1., red_weights={"R0": 4.}, round_index=2)
    record = finite.snapshot.attachment_comparison
    record["guided"] = finite.info
    frozen = seed["bundle"]
    surface.prepare_candidate(frozen["config"], record)
    frozen["plan"]["instruction_regions"] = finite.marks
    frozen["plan"] = frames.weighted_plan(record, frozen["plan"])
    monkeypatch.setattr(regional_continuation, "bundle", lambda *_a, **_kw: frozen)
    field = native.inspect_start(finite.snapshot, finite.identifier, finite.recipe)
    assert field["red_weight"] == 1 and field["red_weights"] == {"R0": 4.}
    subject = finite.candidate.metrics["attachment_comparison"]["subjects"]["target.vtk"]
    quality = subject["regional_quality"]
    quality.update({k: True for k in native.HARD_QUALITY_FLAGS})
    quality.update(unmarked_preservation_basis="material_positions",
                   outside_displacement_p95=0.001)
    repeat = dict(original_to_fit_p95=0.02, fit_to_original_p95=0.06)
    subject["marked_regions"] = dict(measurements=[
        dict(region=finite.marks[0], repeats=[repeat])])
    receipt = native.stage_receipt(finite.snapshot, finite.identifier, contract)
    assert receipt["red_weights"] == {"R0": 4.}
    assert receipt["red_errors"] == {"R0": 0.06}
    if profile in policy.RESPONSE_PROFILES:
        assert receipt["red_directions"] == {"R0": repeat}
    else:
        assert "red_directions" not in receipt
    frozen["plan"]["objects"][0]["noise_std"] *= 2
    with pytest.raises(ValueError, match="applied red"):
        native.inspect_field(finite.snapshot, finite.identifier)


def test_excessive_chain_detected_before_preparing_residual(parent):
    root, manifest, record = _trial(parent, "baseline_probe", {"R0": 1., "R1": 1.}, joint=False)
    subject = parent.candidate.metrics["attachment_comparison"]["subjects"]["target.vtk"]
    field = subject["regional_quality"]["evaluation"]
    for _ in range(MAX_FIELD_CHAIN - 1):
        field["prefix"] = {}
        field = field["prefix"]
    with pytest.raises(ValueError, match="choose an earlier fit"):
        regional_pilot.bind(root, manifest, record)
    assert not (root / "regional-objective").exists()
