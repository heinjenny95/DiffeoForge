"""Verify prepared surface reductions against a frozen shared-model pilot."""

import json
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from test_production_surface_profile import fresh

from diffeoforge import guided_refinement, reference_calibration_metrics
from diffeoforge import pilot_cohort_probe as probe
from diffeoforge import pilot_common_projection as projection
from diffeoforge import reference_production as production
from diffeoforge import reference_surface_blocks as blocks
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file


@pytest.fixture(params=["projection", "original", "probe", "seed"])
def shared_field(request, tmp_path, monkeypatch):
    """Use a real adapter in the native run directory, separate from the study."""
    stage = "original" if request.param == "probe" else request.param
    budget = probe.BUDGET if request.param == "probe" else projection.BUDGET
    _, frozen = fresh(tmp_path)
    frozen["optimization"].update(
        freeze_template=True, freeze_control_points=True, max_iterations=budget
    )
    effective = deepcopy(frozen)
    effective["runtime"]["surface_reduction"] = blocks.PROFILE
    root = tmp_path / "study"
    root.mkdir()
    run = tmp_path / "native" / stage
    (run / "engine").mkdir(parents=True)
    (run / "output").mkdir()
    grid = np.array([[1., 2., 3.]])
    controls = root / "controls.txt"
    np.savetxt(controls, grid)
    momenta = run / "output/momenta.txt"
    np.savetxt(momenta, grid)
    target = "specimen"
    output = run / "output/Atlas__Reconstruction__surface__subject_specimen.vtk"
    output.write_bytes((tmp_path / "meshes/subject-a.vtk").read_bytes())
    subject = "approved" if stage == "projection" else "original"
    manifest = dict(effective_config=effective, inputs=[
        dict(role="template", geometry=dict(sha256="template")),
        dict(role="subject", geometry=dict(sha256=subject)),
    ])
    report = SimpleNamespace(
        manifest=manifest, max_iterations=budget,
        inventory=[dict(path=output.name, sha256=sha256_file(output))],
    )
    field = SimpleNamespace(
        run_report=report, subject_labels=(target,), control_points=grid,
        momenta=grid[None], momenta_path=momenta,
    )
    monkeypatch.setattr(guided_refinement, "load_field", lambda path: {run: field}[path])
    monkeypatch.setattr(
        reference_calibration_metrics, "_collect_reference_calibration_metrics_from_report",
        lambda _: SimpleNamespace(invalid_face_count=0),
    )
    ref = dict(target=target, candidate_id="direct")
    candidate = SimpleNamespace(candidate_id=ref["candidate_id"])
    parent = SimpleNamespace(candidates=[candidate], attachment_comparison={})
    monkeypatch.setattr(projection, "_eligible_basis", lambda *_: True)
    monkeypatch.setattr(probe, "verify_reference", lambda _: parent)
    monkeypatch.setattr(probe.study, "calibration_candidate_run_directory", lambda _: run)
    monkeypatch.setattr(probe, "controls_for", lambda *_: dict(sha256=sha256_file(controls)))

    def check(adapter=None):
        source = production.adapter_source(effective if adapter is None else adapter)
        (run / "engine/sitecustomize.py").write_text(source, encoding="utf-8")
        (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        config_path = root / "projection.yaml"
        config_path.write_text(yaml.safe_dump(frozen), encoding="utf-8")
        assets = dict(template=(None, "template"), original=(None, "original"),
                      controls=(controls, sha256_file(controls)))
        if stage == "seed":
            assert probe._momenta(ref, ref, frozen, assets) == (momenta, sha256_file(momenta))
        else:
            data = dict(
                choice=dict(target=target, approved_reference=ref, basis_reference=ref),
                assets=dict(template=dict(sha256="template"), approved=dict(sha256="approved"),
                            original=dict(sha256="original"),
                            controls=dict(copy=controls.name, sha256=sha256_file(controls))),
            )
            result = projection._evidence(root, run, stage, data, budget=budget)
            assert result["sha256"] == sha256_file(output)
        assert yaml.safe_load(config_path.read_text(encoding="utf-8")) == frozen

    return frozen, effective, check


@pytest.mark.parametrize("profile", blocks.PROFILES)
def test_implicit_reduction_uses_the_verified_run_without_changing_the_plan(shared_field, profile):
    frozen, effective, check = shared_field
    effective["runtime"]["surface_reduction"] = profile
    check()
    assert "surface_reduction" not in frozen["runtime"]


def test_implicit_reduction_requires_the_exact_adapter_settings(shared_field):
    _, effective, check = shared_field
    other = deepcopy(effective)
    other["optimization"]["initial_step_size"] *= 2
    with pytest.raises(ConfigurationError, match="incompatible production"):
        check(adapter=other)


@pytest.mark.parametrize("change", ["explicit", "model", "optimizer", "runtime"])
def test_verified_reduction_never_hides_conflicting_settings(shared_field, change):
    frozen, effective, check = shared_field
    if change == "explicit":
        frozen["runtime"]["surface_reduction"] = blocks.PREVIOUS
    elif change == "model":
        effective["model"]["deformation"]["kernel_width"] *= 2
    elif change == "optimizer":
        effective["optimization"]["convergence_tolerance"] *= 2
    else:
        effective["runtime"]["threads"] += 1
    with pytest.raises(ValueError, match="changed the common model|changed grid, specimen"):
        check()
