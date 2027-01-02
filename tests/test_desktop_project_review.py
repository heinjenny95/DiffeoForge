from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
import yaml

from diffeoforge.analysis.landmarks import LANDMARK_COLUMNS
from diffeoforge.desktop.project_review import _template_grid_size, review_project
from diffeoforge.desktop.project_setup import (
    DesktopEngine,
    ProjectSetupRequest,
    ProjectSetupResult,
    create_project,
)
from diffeoforge.desktop.worker_protocol import sha256_file
from diffeoforge.mesh import read_vtk_polydata
from diffeoforge.reference_recommendation import recommend_reference_parameters

ROOT = Path(__file__).parents[1]
MESH_DIRECTORY = ROOT / "examples" / "synthetic" / "meshes"


def _write_landmarks(path: Path) -> Path:
    meshes = [MESH_DIRECTORY / "template.vtk", *sorted(MESH_DIRECTORY.glob("subject-*.vtk"))]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(LANDMARK_COLUMNS)
        for mesh in meshes:
            points = read_vtk_polydata(mesh).vertices
            for label, index in zip(("a", "b", "c"), (0, 40, 80), strict=True):
                writer.writerow((mesh.name, label, *points[index]))
    return path


def test_reference_review_uses_effective_preflight_parameters(tmp_path: Path) -> None:
    from diffeoforge.reference_atlas_stop import MORPHOSPACE_STABILITY, choose_atlas_stop

    setup = create_project(
        ProjectSetupRequest(
            mesh_directory=MESH_DIRECTORY,
            project_directory=tmp_path / "reference review",
            units="millimeter",
            engine=DesktopEngine.DEFORMETRICA_REFERENCE,
        )
    )

    review = review_project(setup.config_path, setup.engine)

    values = {item.label: item.value for item in review.parameters}
    evidence = {item.label: item.value for item in review.workload}
    assert review.engine is DesktopEngine.DEFORMETRICA_REFERENCE
    assert review.config_sha256 == sha256_file(setup.config_path)
    assert review.subject_count == 5
    assert review.report_path == setup.report_path
    assert review.report_path.is_file()
    assert review.atlas_independent and not review.atlas_rebind
    assert review.atlas_stop_mode == "morphospace_stability_unlimited"
    assert values["Atlas stopping rule"] == "Morphospace stability · no iteration limit"
    assert review.atlas_joint_tolerance is None
    assert values["Coordinate unit"] == "millimeter"
    assert values["Attachment"].startswith("current · width ")
    assert "line search 10" in values["Optimizer safeguards"]
    assert "Sobolev yes" in values["Regularization and updates"]
    assert values["Output cadence"].startswith("save every 5")
    assert evidence["Attachment / template scale"] == "10.000%"
    assert evidence["Deformation / template scale"] == "15.000%"
    assert evidence["Compute cost"] == "Open-ended joint optimization"
    assert "triangle pairs at setup" in evidence["Direct surface comparisons"]
    assert "per full surface evaluation" in evidence["Direct surface comparisons"]
    assert review.runtime_estimate is None
    capped = choose_atlas_stop(setup.config_path, MORPHOSPACE_STABILITY, unlimited_iterations=False)
    capped_review = review_project(capped, setup.engine)
    assert capped_review.atlas_stop_mode == MORPHOSPACE_STABILITY
    cost = next(item.value for item in capped_review.workload if item.label == "Compute cost")
    assert cost.startswith("roughly ") and "broad range" in cost
    assert capped_review.runtime_estimate is not None
    assert review.atlas_limit == capped_review.runtime_estimate.maximum_iterations
    assert (
        capped_review.runtime_estimate.lower_seconds
        <= capped_review.runtime_estimate.typical_seconds
        <= capped_review.runtime_estimate.upper_seconds
    )
    assert any("exploratory" in warning for warning in review.warnings)


def test_joint_review_keeps_base_and_primary_tolerances_separate(tmp_path: Path):
    from diffeoforge.reference_atlas_stop import (
        DEFORMETRICA_CONVERGENCE,
        GRADIENT_CONVERGENCE,
        OPTIMIZER_CONVERGENCE,
        choose_atlas_stop,
        stop_policy,
    )

    setup = create_project(ProjectSetupRequest(
        mesh_directory=MESH_DIRECTORY, project_directory=tmp_path / "synthetic",
        units="millimeter", engine=DesktopEngine.DEFORMETRICA_REFERENCE,
    ))
    config = yaml.safe_load(setup.config_path.read_text(encoding="utf-8"))
    del config["project"]["atlas_stop"]
    setup.config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    digest = sha256_file(setup.config_path)
    implicit = review_project(setup.config_path, setup.engine)
    assert implicit.atlas_stop_mode == "morphospace_stability_unlimited"
    assert implicit.runtime_estimate is None and implicit.atlas_rebind
    assert sha256_file(setup.config_path) == digest
    config["project"]["atlas_stop"] = stop_policy(OPTIMIZER_CONVERGENCE)
    config["optimization"]["convergence_tolerance"] = 1e-4
    setup.config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    previous = review_project(setup.config_path, setup.engine)
    assert previous.atlas_independent and previous.atlas_rebind
    assert previous.atlas_stop_mode == GRADIENT_CONVERGENCE
    assert previous.atlas_joint_tolerance == 1e-4
    for mode in (DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE):
        chosen = choose_atlas_stop(setup.config_path, mode, tolerance=1e-6)
        review = review_project(chosen, setup.engine)
        assert review.atlas_independent and not review.atlas_rebind
        assert review.atlas_stop_mode == mode and review.atlas_joint_tolerance == 1e-6
        assert review.atlas_project_tolerance == 1e-4
        values = {item.label: item.value for item in review.parameters}
        assert "tolerance" not in values["Optimizer safeguards"]
        assert mode.split("_")[0].capitalize() in values["Atlas stopping rule"]
        assert "1e-06" in values["Atlas stopping rule"]
        open_path = choose_atlas_stop(
            chosen, mode, tolerance=1e-6, unlimited_iterations=True,
        )
        open_review = review_project(open_path, setup.engine)
        assert open_review.atlas_stop_mode == f"{mode}_unlimited"
        assert open_review.atlas_joint_tolerance == 1e-6
        assert open_review.atlas_limit == review.atlas_limit
        assert open_review.runtime_estimate is None
        open_values = {item.label: item.value for item in open_review.parameters}
        assert open_values["Atlas stopping rule"] == (
            values["Atlas stopping rule"] + " · no iteration limit"
        )
        assert open_values["Optimization"].startswith("No joint iteration limit")
        assert open_review.atlas_project_tolerance == review.atlas_project_tolerance


def test_reference_review_exposes_data_assisted_evidence(tmp_path: Path) -> None:
    cohort = (
        MESH_DIRECTORY / "template.vtk",
        *sorted(MESH_DIRECTORY.glob("subject-*.vtk")),
    )
    recommendation = recommend_reference_parameters(
        cohort,
        alignment_basis="declared_gpa",
        surface_detail_intent="fine",
        deformation_scale_intent="local",
    )
    setup = create_project(
        ProjectSetupRequest(
            mesh_directory=MESH_DIRECTORY,
            project_directory=tmp_path / "data-assisted review",
            units="unitless",
            engine=DesktopEngine.DEFORMETRICA_REFERENCE,
            reference_parameter_profile="data_assisted",
            reference_parameter_ratios=recommendation.parameter_ratios,
            reference_parameter_recommendation=recommendation.provenance,
            reference_max_iterations=recommendation.max_iterations,
            reference_initial_step_size=recommendation.initial_step_size,
            reference_convergence_tolerance=recommendation.convergence_tolerance,
        )
    )

    review = review_project(setup.config_path, setup.engine)

    values = {item.label: item.value for item in review.parameters}
    html = review.report_path.read_text(encoding="utf-8")
    assert values["Parameter source"] == "data assisted"
    assert "researcher-declared external GPA" in values["Recommendation evidence"]
    assert recommendation.fingerprint[:12] in values["Recommendation evidence"]
    assert values["Researcher decisions"] == (
        "fine surface detail · local deformation reach · "
        "moderate expected difference amplitude"
    )
    assert values["Pilot calibration"] == "required"
    assert "Parameter provenance" in html
    assert recommendation.fingerprint in html
    assert "Inferred automatically" in html
    assert "Chosen by researcher" in html
    assert "Requires pilot validation" in html
    assert any("cannot be inferred" in warning for warning in review.warnings)


def test_reference_review_shows_verified_seed_count_before_execution(tmp_path: Path) -> None:
    setup = create_project(ProjectSetupRequest(
        mesh_directory=MESH_DIRECTORY, project_directory=tmp_path / "count",
        units="millimeter", engine=DesktopEngine.DEFORMETRICA_REFERENCE,
    ))
    points = setup.config_path.parent / "seed-controls.txt"
    points.write_text("0 0 0\n\n1 0 0\n0 1 0\n", encoding="utf-8")
    config = yaml.safe_load(setup.config_path.read_text(encoding="utf-8"))
    config["model"]["deformation"]["initial_control_points"] = points.name
    setup.config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    before = points.read_bytes()
    review = review_project(setup.config_path, setup.engine)
    rows = {r.label: r.value for r in review.parameters}
    assert rows["Control-point count"] == "3 supplied points (verified)"
    assert points.read_bytes() == before
    assert not list(setup.config_path.parent.glob("runs/*"))


@pytest.mark.parametrize(("spacing", "expected"), [(0.573, 72), (0.382, 160)])
def test_native_centred_grid_over_nonintegral_template_extents(spacing, expected):
    bounds = (-1.27, 1.77, -0.91, 0.91, -0.71, 0.70)
    assert _template_grid_size(bounds, spacing) == expected


def test_native_grid_includes_exact_endpoints_and_flat_axes():
    assert _template_grid_size((-1, 1, 0, 0, 0, 1), 0.5) == 5 * 1 * 3
    assert _template_grid_size((-1, 1, 0, 0, 0, 1), 1e-320) is None


def test_reference_grid_count_is_labelled_estimate_and_refreshes_with_spacing(tmp_path: Path):
    setup = create_project(ProjectSetupRequest(
        mesh_directory=MESH_DIRECTORY, project_directory=tmp_path / "estimate",
        units="millimeter", engine=DesktopEngine.DEFORMETRICA_REFERENCE,
    ))
    first = review_project(setup.config_path, setup.engine)
    row = next(r for r in first.parameters if r.label == "Control-point count")
    assert "grid estimate" in row.value
    config = yaml.safe_load(setup.config_path.read_text(encoding="utf-8"))
    config["model"]["deformation"]["initial_control_point_spacing"] *= 2
    setup.config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    second = review_project(setup.config_path, setup.engine)
    updated = next(r for r in second.parameters if r.label == row.label)
    def count(r):
        return int(r.value.split()[1].replace(",", ""))
    assert count(updated) < count(row)
    assert first.config_sha256 != second.config_sha256


def _create_aligned_project(tmp_path: Path, monkeypatch) -> ProjectSetupResult:
    monkeypatch.setattr(
        "diffeoforge.desktop.project_setup.select_preferred_reference_launcher",
        lambda: {"type": "native", "executable": "deformetrica"},
    )
    return create_project(
        ProjectSetupRequest(
            mesh_directory=MESH_DIRECTORY,
            project_directory=tmp_path / "aligned reference review",
            units="unitless",
            engine=DesktopEngine.DEFORMETRICA_REFERENCE,
            landmarks_file=_write_landmarks(tmp_path / "landmarks.csv"),
            procrustes_scale_to_unit_centroid_size=False,
            procrustes_allow_reflection=True,
            procrustes_tolerance=1e-8,
            procrustes_max_iterations=250,
        )
    )


@pytest.fixture
def aligned_project(tmp_path: Path, monkeypatch) -> ProjectSetupResult:
    return _create_aligned_project(tmp_path, monkeypatch)


def test_legacy_reflections_require_regeneration_only_if_applied(tmp_path, monkeypatch):
    with monkeypatch.context() as legacy:
        legacy.setattr("diffeoforge.preprocessing.REFLECTION_WINDING", None)
        setup = _create_aligned_project(tmp_path, legacy)
    path = setup.preprocessing_report_path
    config = yaml.safe_load(setup.config_path.read_text(encoding="utf-8"))
    evidence = json.loads(path.read_bytes())
    evidence.pop("reflection_winding", None)
    for record in evidence["meshes"]:
        record["transform"]["rotation"] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]

    def review():
        path.write_text(json.dumps(evidence), encoding="utf-8")
        config["preprocessing"]["procrustes"]["evidence_sha256"] = sha256_file(path)
        setup.config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
        return review_project(setup.config_path, setup.engine)

    assert review().subject_count == 5
    evidence["meshes"][0]["transform"]["rotation"][0][0] = -1
    with pytest.raises(RuntimeError, match="recreate the reflected alignment"):
        review()


def test_reference_review_verifies_and_exposes_procrustes_evidence(aligned_project) -> None:
    setup = aligned_project
    review = review_project(setup.config_path, setup.engine)
    values = {item.label: item.value for item in review.parameters}
    assert values["Landmark alignment"] == (
        "generalized Procrustes · 3 landmarks · 6 meshes"
    )
    assert "legacy size-preserving landmark GPA" in values["Procrustes settings"]
    assert "reflections yes" in values["Procrustes settings"]
    assert "max. 250 iterations" in values["Procrustes settings"]


@pytest.mark.parametrize(("change", "message"), [
    ("removed", "missing"),
    ("path", "evidence path"),
    ("checksum", "checksum"),
    ("fingerprint", "fingerprint"),
    ("settings", "allow_reflection"),
    ("malformed", "cannot be verified"),
    ("nonconverged", "converged"),
    ("mesh", "aligned mesh no longer matches"),
    ("cohort", "different mesh cohort"),
    ("metadata", "fingerprint"),
])
def test_review_rejects_unbound_gpa_evidence(aligned_project, change, message) -> None:
    setup = aligned_project
    config = yaml.safe_load(setup.config_path.read_text(encoding="utf-8"))
    declaration = config["preprocessing"]["procrustes"]
    evidence_path = setup.preprocessing_report_path
    assert evidence_path is not None
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    if change == "removed":
        evidence_path.unlink()
    elif change == "path":
        declaration["evidence_file"] = "wrong-location/procrustes.json"
    elif change == "checksum":
        evidence_path.write_bytes(evidence_path.read_bytes() + b"\n")
    elif change == "fingerprint":
        # Preserve the directory prefix so a prefix-only comparison cannot catch this.
        original = declaration["fingerprint"]
        declaration["fingerprint"] = original[:-1] + ("1" if original[-1] == "0" else "0")
    elif change == "settings":
        declaration["allow_reflection"] = False
    else:
        if change == "mesh":
            evidence["meshes"][0]["aligned_sha256"] = "0" * 64
        elif change == "nonconverged":
            evidence["converged"] = False
        elif change == "cohort":
            evidence["meshes"].pop()
        elif change == "metadata":
            evidence["landmark_labels"][0] = "changed"
        evidence_path.write_text(
            "{" if change == "malformed" else json.dumps(evidence), encoding="utf-8"
        )
        # Exercise inner consistency checks even when the file checksum is up to date.
        declaration["evidence_sha256"] = sha256_file(evidence_path)
    setup.config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    before = setup.report_path.read_bytes()
    with pytest.raises(RuntimeError, match=message):
        review_project(setup.config_path, setup.engine)
    assert setup.report_path.read_bytes() == before


def test_selected_atlas_keeps_gpa_paths_relative_to_original_project(aligned_project) -> None:
    setup = aligned_project
    config = yaml.safe_load(setup.config_path.read_text(encoding="utf-8"))
    config["input"].update(
        directory=str(setup.template_path.parent), template=str(setup.template_path)
    )
    selected = setup.config_path.parent / "study" / "selected" / "atlas-calibrated.yaml"
    selected.parent.mkdir(parents=True)
    selected.write_text(yaml.safe_dump(config), encoding="utf-8")
    review = review_project(selected, setup.engine)
    assert any(item.label == "Landmark alignment" for item in review.parameters)
    setup.preprocessing_report_path.unlink()
    with pytest.raises(RuntimeError, match="missing"):
        review_project(selected, setup.engine)
