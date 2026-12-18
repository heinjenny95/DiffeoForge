"""Independent reconstruction terms preserve brush identities and existing QC."""

import copy
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from test_adaptive_residual_basis import parent as parent
from test_iterative_native import _trial, _xml
from test_reconstruction_feedback import bridge
from test_reconstruction_refined_quality import refined_bridge

from diffeoforge import pilot_adaptive_run, pilot_probe_frame, regional_fit, regional_pilot
from diffeoforge.reconstruction_feedback import bind
from diffeoforge.surface_io import load_surface_mesh


def _prepare(path, source, target, marks, **options):
    decl = regional_fit.prepare(path, source, target, marks, focus_width=.2, focus_noise=.1,
                                protection_noise=.01, retained_path=source, automatic_path=source,
                                **options)
    return regional_fit.read_plan(dict(project=dict(parameter_provenance=dict(regional_fit=decl))))


@pytest.mark.parametrize("mixed", [False, True])
def test_material_keeps_each_original_pair_and_union_including_inferred_target(tmp_path, mixed):
    target, source, _, fit, left = bridge(tmp_path)
    right = dict(center=[.74, .1, 0], radius=.13, purpose="problem", symptom="distortion")
    if not mixed:
        right["reconstruction"] = bind(right, fit)
    marks = [left, right]
    original = copy.deepcopy(marks)
    fixed = [dict(center=[-.73, -.1, 0], radius=.12, purpose="fixed")]
    combined = _prepare(tmp_path / "combined", source, target, marks, fixed_regions=fixed)
    separate = _prepare(tmp_path / "split", source, target, marks, fixed_regions=fixed,
                        material_terms=True)
    assert marks == original
    assert "material_terms" not in combined
    assert "joint_surface" not in separate
    assert separate["material_terms"] == dict(version=regional_fit.MATERIAL_TERMS,
                                              nominal_noise=.1, nominal_width=.2)
    assert separate["reconstruction_target_support"][0]["region"] == 0
    # Outside and fixed constraints, sampled material, target union and evidence are unchanged.
    assert {k: v for k, v in separate.items() if k not in ("material_terms", "objects")} == {
        k: v for k, v in combined.items() if k != "objects"}
    assert separate["objects"][2:] == combined["objects"][1:]
    terms = separate["objects"][:2]
    assert [t["id"] for t in terms] == ["focus", "focus2"]
    assert terms[0]["target_area"] != terms[1]["target_area"]
    scale = sum(t["target_area"] for t in terms) / math.sqrt(2)
    for i, term in enumerate(terms):
        assert term["noise_std"] == .1 * term["target_area"] / scale
        assert term["kernel_width"] == .2 and term["region_index"] == i
        one = _prepare(tmp_path / str(i), source, target, [marks[i]], fixed_regions=fixed)
        for role in ("source", "target"):
            assert term[role]["sha256"] == one["objects"][0][role]["sha256"]


def test_refined_material_uses_exact_descendants_in_both_source_patches(tmp_path):
    _, fit, _, first, receipt, parents = refined_bridge(tmp_path)
    grid = Path(receipt["reference_source"]["path"])
    second = dict(center=[-.68, -.1, 0], radius=.13, purpose="problem", symptom="distortion")
    second["reconstruction"] = bind(second, fit)
    root = tmp_path / "split"
    plan = _prepare(root, grid, tmp_path / "original.vtk", [first, second],
                    material_terms=True, material_evaluation=receipt)
    for i, mark in enumerate((first, second)):
        expected = np.flatnonzero(np.isin(parents, mark["reconstruction"]["face_ids"])).tolist()
        proposal = plan["material_selection"]["inferred_patches"][i]
        assert proposal["region"] == i and proposal["source_faces"] == expected
        path = root / plan["objects"][i]["source"]["copy"]
        assert len(load_surface_mesh(path).geometry.triangles) == len(expected)
    with pytest.raises(ValueError, match="connectivity changed"):
        _prepare(tmp_path / "no-lineage", grid, tmp_path / "original.vtk", [first, second],
                 material_terms=True)


def test_iterative_recipe_weights_only_the_second_material_object(parent):
    surface = load_surface_mesh(parent.tmp / "source.vtk")
    model = SimpleNamespace(vertices=surface.geometry.vertices,
                            triangles=surface.geometry.triangles,
                            sha256=surface.metadata.sha256)
    for red in parent.marks:
        red["reconstruction"] = bind(red, model)
    parent.marks.insert(0, dict(center=[0, 0, 5.3], radius=.17, symptom="unsure", purpose="fixed"))
    weights = {"R1": 1., "R2": 4.}
    root, manifest, record = _trial(parent, "baseline_probe", weights, joint=False)
    pilot_adaptive_run.marker(record)["contract"]["separate_weights"] = True
    bound = regional_pilot.bind(root, manifest, record)
    regional_pilot.verify(root, manifest, bound)
    plan = json.loads(Path(bound["regional_objective"]["manifest"]).read_bytes())
    assert plan["red_weights"] == weights and "joint_surface" not in plan
    actual = _xml(parent, bound)
    assert actual["focus"] == pytest.approx(actual["focus2"] * 2)
    assert actual["fixed"] == plan["fixed_protection"]["noise_std"]
    plan["objects"][1]["noise_std"] *= 2
    with pytest.raises(ValueError, match="applied red"):
        pilot_probe_frame.verified_weight(bound, plan)


@pytest.mark.parametrize("options", [dict(guide_noise=.1), dict(joint_surface=True), {}])
def test_material_terms_never_fall_back_to_an_incompatible_recipe(tmp_path, options):
    target, source, _, _, mark = bridge(tmp_path)
    marks = [mark, mark] if options else [mark]
    with pytest.raises(ValueError, match="Independent material terms"):
        _prepare(tmp_path / "invalid", source, target, marks, material_terms=True, **options)
