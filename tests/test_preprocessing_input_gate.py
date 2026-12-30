"""Verify managed input inventories before accepting any new preparation."""

from __future__ import annotations

import shutil

import pytest
from test_surface_io import _transformed, _write_ply

from diffeoforge.config import ConfigurationError
from diffeoforge.desktop.project_setup import (
    ProjectSetupRequest,
    create_project,
    load_existing_reference_project,
)
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.report import collect_preflight
from diffeoforge.runs import prepare_run, prepare_run_against_plan, verify_prepared_run


@pytest.mark.parametrize("gpa", [False, True])
@pytest.mark.parametrize("mutation", ["missing", "modified", "receipt"])
def test_managed_inputs_bound_across_reopen_plan_and_preparation(
    tmp_path, monkeypatch, gpa, mutation,
):
    monkeypatch.setattr(
        "diffeoforge.desktop.project_setup.select_preferred_reference_launcher",
        lambda: {"type": "native", "executable": "deformetrica"},
    )
    meshes = tmp_path / "Mäuse [1]"
    meshes.mkdir()
    rows = ["mesh_file,landmark,x,y,z"]
    for i, name in enumerate(("template", "Schädel", "頭", "fossa & α")):
        vertices = _transformed(scale=1 + i * 0.125)
        path = _write_ply(meshes / f"{name}.ply", vertices)
        for j, (x, y, z) in enumerate(vertices):
            rows.append(f"{path.name},p{j},{x},{y},{z}")
    landmarks = tmp_path / "landmarks.csv"
    landmarks.write_text("\n".join(rows) + "\n", encoding="utf-8")
    setup = create_project(ProjectSetupRequest(
        mesh_directory=meshes, template=meshes / "template.ply",
        project_directory=tmp_path / "project", project_name="cohort",
        units="unitless", subject_pattern="*.ply", use_existing_alignment=not gpa,
        landmarks_file=landmarks if gpa else None,
    ))
    # The complete project remains independently usable at a different location.
    moved = tmp_path / "Umzug 🦕"
    shutil.copytree(setup.config_path.parent, moved)
    config = moved / setup.config_path.name
    reopened = load_existing_reference_project(config)
    preflight = collect_preflight(config, cache_project=moved)
    original = prepare_run(config, run_id="before", preflight=preflight)
    plan = plan_reference_preparation(config, run_id="next")
    subject = preflight.inputs.subjects[0]
    target = reopened.preprocessing_report_path if mutation == "receipt" else subject
    assert target is not None and target.is_relative_to(moved)
    saved = target.read_bytes()
    if mutation == "missing":
        target.rename(tmp_path / "missing.vtk")
    else:
        # A harmless extra newline is structurally valid but the hash changed.
        target.write_bytes(saved + b"\n")
    with pytest.raises(ConfigurationError):
        load_existing_reference_project(config)
    with pytest.raises(ConfigurationError):
        collect_preflight(config, cache_project=moved)
    with pytest.raises(ConfigurationError):
        plan_reference_preparation(config, run_id="unverified")
    with pytest.raises(ConfigurationError):
        prepare_run(config, run_id="unverified")
    with pytest.raises(ConfigurationError):
        prepare_run(config, run_id="unverified", preflight=preflight)
    with pytest.raises(ConfigurationError):
        prepare_run_against_plan(config, plan)
    assert not (original.parent / "unverified").exists()
    assert not (original.parent / "next").exists()
    verify_prepared_run(original)
    target.write_bytes(saved)
    verify_prepared_run(prepare_run_against_plan(config, plan))
