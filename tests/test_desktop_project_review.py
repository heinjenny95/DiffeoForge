from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from diffeoforge.analysis.landmarks import LANDMARK_COLUMNS
from diffeoforge.desktop.project_review import review_project
from diffeoforge.desktop.project_setup import (
    DesktopEngine,
    ProjectSetupRequest,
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
    assert values["Coordinate unit"] == "millimeter"
    assert values["Attachment"].startswith("current · width ")
    assert "line search 10" in values["Optimizer safeguards"]
    assert "Sobolev yes" in values["Regularization and updates"]
    assert values["Output cadence"].startswith("save every 5")
    assert evidence["Attachment / template scale"] == "10.000%"
    assert evidence["Deformation / template scale"] == "15.000%"
    assert evidence["Compute cost"].startswith("roughly ")
    assert "broad range" in evidence["Compute cost"]
    assert review.runtime_estimate is not None
    assert (
        review.runtime_estimate.lower_seconds
        <= review.runtime_estimate.typical_seconds
        <= review.runtime_estimate.upper_seconds
    )
    assert any("exploratory" in warning for warning in review.warnings)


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
    import yaml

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


def test_reference_grid_count_is_labelled_estimate_and_refreshes_with_spacing(tmp_path: Path):
    import yaml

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


def test_reference_review_verifies_and_exposes_procrustes_evidence(tmp_path: Path) -> None:
    setup = create_project(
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

    review = review_project(setup.config_path, setup.engine)

    values = {item.label: item.value for item in review.parameters}
    assert values["Landmark alignment"] == (
        "generalized Procrustes · 3 landmarks · 6 meshes"
    )
    assert "legacy size-preserving landmark GPA" in values["Procrustes settings"]
    assert "reflections yes" in values["Procrustes settings"]
    assert "max. 250 iterations" in values["Procrustes settings"]

    evidence_path = setup.preprocessing_report_path
    assert evidence_path is not None
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence["meshes"][0]["aligned_sha256"] = "0" * 64
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    with pytest.raises(RuntimeError, match="aligned mesh no longer matches"):
        review_project(setup.config_path, setup.engine)
