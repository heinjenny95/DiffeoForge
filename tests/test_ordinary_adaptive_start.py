"""Early guided corrections must keep material identity and fallback limits."""
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_regional_fit import proposal_data

from diffeoforge import pilot_adaptive_native as native
from diffeoforge import reference_guided_pilot as guided
from diffeoforge import regional_material_frame, regional_pilot


@pytest.mark.parametrize("mixed", [False, True])
@pytest.mark.parametrize("failure", [
    None, "no_reverse", "refined", "unverified", "missing", "early", "line_search", "other_seed",
])
def test_first_ordinary_correction_checks_all_red_marks_before_skipping_single_trial(
    tmp_path, monkeypatch, mixed, failure,
):
    from diffeoforge import config

    data = proposal_data()
    ref = data["anchor"]
    parent = data["references"][ref["directory"]]
    parent.plan.baseline_parameter_ratios = {}
    parent.attachment_comparison = {}
    (tmp_path / "manifest.json").write_text("{}")
    (tmp_path / "output-inventory.json").write_text("{}")
    (tmp_path / "logs").mkdir()
    log = "Iteration: 119" if failure == "early" else "Iteration: 120"
    if failure == "line_search":
        log += "\nLine search loops exceeded"
    (tmp_path / "logs/deformetrica.log").write_text(log)
    if failure != "missing":
        (tmp_path / "result.json").write_text(json.dumps(dict(status="completed", return_code=0)))
    parent.candidates = [SimpleNamespace(
        candidate_id=ref["candidate_id"], status="completed", config_path="ordinary",
        run_directory=tmp_path,
        metrics=dict(runtime_seconds=540., final_iteration=120),
    )]
    data["current_reference"] = ref
    if failure == "other_seed":
        data["retention_context"] = dict(available=True, automatic_start_allowed=True,
                                         reference=dict(ref, candidate_id="other"))
        monkeypatch.setattr("diffeoforge.retained_mark_source.current_is_bound", lambda _: False)
    red = dict(purpose="problem", symptom="unsure", radius=.2, center=[0., 0., 0.],
               source_sha256="a"*64)
    marks = [red]
    if mixed:
        marks.extend(dict(red, center=[i, 0., 0.], reconstruction=dict(material_index=i))
                     for i in (1, 2))
    rows = []
    for i, area in enumerate(marks):
        missing = failure == "no_reverse" and i == len(marks) - 1
        repeats = [dict(original_to_fit_p95=.2, fit_to_original_p95=None if missing else .1,
                        reverse_count=0 if missing else 200) for _ in range(2)]
        rows.append(dict(region=deepcopy(area), reverse_selected_faces=0 if missing else 10,
                         repeats=repeats))
    marks.append(dict(red, center=[4., 0., 0.], purpose="fixed"))
    data.update(regions=marks, regional_capture=dict(original_to_fit_p95=.2,
                regions=deepcopy(marks)), response_baseline=dict(baseline=rows))
    monkeypatch.setattr(guided, "record", lambda _: dict(goal="regional", pilot_order=[1],
                        strategy=dict(correction_policy=guided.ATLAS_FIRST)))
    monkeypatch.setattr(native, "eligible_seed", lambda *_: False)
    monkeypatch.setattr(config, "load_config", lambda _: dict(project={},
        optimization=dict(method="gradient_ascent", freeze_template=True, max_iterations=120,
                          freeze_control_points=failure != "unverified")))
    monkeypatch.setattr(regional_material_frame, "warm_start_requires_residual",
                        lambda *_: failure == "refined")
    original = deepcopy(marks)
    result = regional_pilot.proposal(parent, ref["candidate_id"], data, symptom="unsure")
    recipe = result["regional_recipe"]
    assert result["available"] and result["bounded_fit_available"] is (failure is None)
    assert result["regions"] == marks == original
    assert not recipe.get("joint_surface")
    assert result["initialization_reference"] == recipe["protection_reference"] == ref
    if failure:
        assert recipe["review_checkpoint"]["first_iterations"] == 120
    else:
        assert native.ordinary_warm_recipe(recipe) and "review_checkpoint" not in recipe
        assert "40 iterations" in result["reason"]
        assert "40 iterations" in result["bounded_fit_note"]


@pytest.mark.parametrize("change", [
    {"phase": "coarse_method_check"}, {"residual": True}, {"symptom": "position"},
    {"symptom": "gap"}, {"guide_noise": .1}, {"previous_focus_regions": [{}]},
    {"protection_tolerance": 0.}, {"protection_tolerance": float("nan")},
    {"protected_capture": True}, {"review_checkpoint": {"first_iterations": 120}},
])
def test_specialized_or_already_checkpointed_recipes_do_not_switch_to_ordinary(change):
    recipe = dict(version="protected-local-v7", phase="initial_warm", residual=False,
                  protection_tolerance=.01)
    assert not native.ordinary_warm_recipe(dict(recipe, **change))


def test_ordinary_seed_must_match_the_protected_field(monkeypatch):
    from diffeoforge import guided_feedback

    recipe = dict(version="protected-local-v7", phase="initial_warm", residual=False,
                  protection_tolerance=.01, protection_reference={"binding": "old"})
    monkeypatch.setattr(native, "ordinary_start", lambda *_: True)
    monkeypatch.setattr(guided_feedback, "reference", lambda *_: {"binding": "new"})
    with pytest.raises(ValueError, match="marked starting fit"):
        native.inspect_start(None, "candidate", recipe)
