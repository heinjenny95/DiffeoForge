"""Verify physical red weights and pinned material on new adaptive search arms."""

import copy
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from test_adaptive_residual_basis import parent as parent
from test_pilot_probe_frame import _arm
from test_pilot_probe_frame import comparison as comparison

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import pilot_probe_frame as frames
from diffeoforge import reference_calibration_study as study
from diffeoforge import regional_fit, regional_pilot
from diffeoforge.mesh import sha256_file


def _record(weight, purpose="weight_probe"):
    mark = dict(contract=dict(probe_profile=policy.SEARCH_PROBES),
                plan=dict(purpose=purpose, red_weight=weight))
    strategy = dict(adaptive_fit=mark, regional_recipe=dict(focus_noise=0.1))
    return dict(guided=dict(strategy=strategy))


@pytest.mark.parametrize("weight", policy.SEARCH_WEIGHTS)
def test_red_multiplier_is_inverse_variance_and_copied_exactly_on_continuation(weight):
    record = _record(weight)
    original = dict(objects=[
        dict(id="focus", kind="SurfaceMesh", noise_std=0.1),
        dict(id="fixed", kind="Landmark", noise_std=1e-5),
        dict(id="protect", kind="Landmark", noise_std=0.03),
    ])
    before = copy.deepcopy(original)
    applied = frames.weighted_plan(record, original)
    assert before == original
    assert applied["objects"][1:] == before["objects"][1:]
    assert (0.1 / applied["objects"][0]["noise_std"]) ** 2 == pytest.approx(weight)
    assert frames.verified_weight(record, applied) == weight
    continued = _record(weight, "continue")
    assert frames.verified_weight(continued, applied) == weight
    adaptive.marker(continued)["plan"]["red_weight"] = 2 if weight != 2 else 1
    with pytest.raises(ValueError, match="declared red"):
        frames.verified_weight(continued, applied)


@pytest.mark.parametrize("weight", [None, 0, True, 1.5, float("nan"), 8])
def test_invalid_weight_is_not_a_default(weight):
    with pytest.raises(ValueError, match="weight"):
        frames.weighted_plan(_record(weight), {})


def test_only_weight_and_refinement_probes_can_change_red_noise():
    for purpose in ("warm", "baseline_probe", "cp_probe", "motion_probe", "radius_probe"):
        with pytest.raises(ValueError, match="cannot change"):
            frames.weighted_plan(_record(2, purpose), {})
    record = _record(2)
    adaptive.marker(record)["contract"]["probe_profile"] = policy.STABLE_PROBES
    with pytest.raises(ValueError, match="declared red"):
        frames.verified_weight(record, {"red_weight": 2})


def test_full_joint_search_preserves_shared_material_and_applies_weight_in_native_xml(comparison):
    case, first, reservation = comparison
    marker = adaptive.marker(first)
    marker["contract"]["probe_profile"] = policy.SEARCH_PROBES
    marker["plan"]["red_weight"] = 1.0
    binding = reservation["binding"]
    path = Path(binding["study_directory"]) / study.STUDY_MANIFEST
    path.write_text(json.dumps(dict(attachment_comparison=first)))
    binding["child_manifest_sha256"] = sha256_file(path)
    baseline = json.loads(Path(first["regional_objective"]["manifest"]).read_bytes())
    for purpose, width, weight in (("radius_probe", 0.75, 1.0),
                                   ("weight_probe", 0.75, 2.0),
                                   ("refine_probe", 0.50, 0.5)):
        root, manifest, record = _arm(case, purpose)
        mark = adaptive.marker(record)
        mark["contract"]["probe_profile"] = policy.SEARCH_PROBES
        mark["plan"].update(width_factor=width, basis_arm="baseline_probe", red_weight=weight)
        manifest["plan"]["baseline_effective_values"]["deformation_kernel_width"] *= width
        recipe = copy.deepcopy(record["guided"]["strategy"]["regional_recipe"])
        bound = regional_pilot.bind(root, manifest, record)
        regional_pilot.verify(root, manifest, bound)
        assert recipe == bound["guided"]["strategy"]["regional_recipe"]
        config = copy.deepcopy(case.config)
        config["project"]["parameter_provenance"]["regional_fit"] = bound["regional_objective"]
        plan = regional_fit.read_plan(config)
        assert frames.verified_weight(bound, plan) == weight
        model = ET.fromstring(
            '<model><template><object id="surface"><filename/><noise-std>0.42</noise-std>'
            '</object></template></model>'
        )
        dataset = ET.fromstring("<dataset><subject><visit/></subject></dataset>")
        regional_fit.apply_xml(config, model, dataset)
        actual = {obj.get("id"): float(obj.findtext("noise-std")) for obj in model.find("template")}
        assert actual["surface"] == 0.42
        assert {"focus", "focus2", "protect"} <= actual.keys()
        for obj in baseline["objects"]:
            scale = math.sqrt(weight) if obj["kind"] == "SurfaceMesh" else 1
            assert actual[obj["id"]] == obj["noise_std"] / scale
        altered = copy.deepcopy(plan)
        altered["objects"][-1]["noise_std"] *= 2
        with pytest.raises(ValueError, match="starting material"):
            frames.baseline(bound).verify(bound, altered)
        if weight != 1:
            plan["objects"][1]["noise_std"] *= 2
            with pytest.raises(ValueError, match="applied red"):
                frames.verified_weight(bound, plan)
