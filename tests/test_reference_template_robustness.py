from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_scientific_provenance import _SyntheticController

from diffeoforge import reference_template_robustness as robustness
from diffeoforge.cli import main
from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata
from diffeoforge.reference_template_robustness import (
    ReferenceTemplateRobustnessError,
    ReferenceTemplateRobustnessRunner,
    create_reference_template_robustness_study,
    load_reference_template_robustness_study,
)

ROOT = Path(__file__).parents[1]
CONFIG = ROOT / "examples" / "minimal-atlas.yaml"


def _project_with_different_topology(tmp_path: Path, change: str) -> Path:
    config = shutil.copyfile(CONFIG, tmp_path / CONFIG.name)
    meshes = tmp_path / "synthetic" / "meshes"
    meshes.mkdir(parents=True)
    source = CONFIG.parent / "synthetic" / "meshes"
    for name in ("template.vtk", "subject-01.vtk", "subject-02.vtk"):
        shutil.copyfile(source / name, meshes / name)
    mesh = read_vtk_polydata(source / "subject-03.vtk")
    points, faces = mesh.vertices, mesh.triangles
    if change == "vertex count":
        points += ((0.0, 0.0, 0.0),)
    elif change == "triangle count":
        faces = faces[:-1]
    elif change == "connectivity":
        faces = ((1, *faces[0][1:]), *faces[1:])
    elif change == "winding":
        faces = (faces[0][::-1], *faces[1:])
    elif change == "order":
        faces = faces[::-1]
    else:
        raise AssertionError(change)
    write_vtk_polydata(meshes / "subject-03.vtk", points, faces)
    return config


@pytest.mark.parametrize(
    "change", ["vertex count", "triangle count", "connectivity", "winding", "order"]
)
def test_incompatible_selected_start_is_rejected_before_freezing(tmp_path, change):
    config = _project_with_different_topology(tmp_path, change)
    root = tmp_path / "study"
    with pytest.raises(ReferenceTemplateRobustnessError, match="ordered topology") as exc:
        create_reference_template_robustness_study(config, root, start_count=4)
    assert "subject-03.vtk" in str(exc.value)
    assert "template.vtk" in str(exc.value)
    assert not root.exists()


@pytest.mark.parametrize("resume", [False, True], ids=["unstarted", "partial"])
def test_legacy_incompatible_last_arm_blocks_dispatch_and_preserves_history(
    tmp_path, monkeypatch, resume,
):
    config = _project_with_different_topology(tmp_path, "order")
    root = tmp_path / "study"
    # Emulate the former freeze contract while retaining every real digest and ledger entry.
    with monkeypatch.context() as patch:
        patch.setattr(
            robustness, "_validate_starting_topologies",
            lambda paths: tuple(sha256_file(path) for path in paths), raising=False,
        )
        snapshot = create_reference_template_robustness_study(config, root, start_count=4)
        if resume:
            runner = ReferenceTemplateRobustnessRunner(
                root, controller_factory=_SyntheticController,
            )

            def stop_after_baseline(event):
                if event["event"] == "run_completed":
                    runner.request_cancel()

            snapshot = runner.run_all(event_callback=stop_after_baseline)
            assert snapshot.completed_run_count == 1
    ledger = root / robustness.TEMPLATE_ROBUSTNESS_EVENTS
    before = ledger.read_bytes()

    def forbidden(request):
        pytest.fail("No controller should be created for an incompatible study")

    with pytest.raises(ReferenceTemplateRobustnessError, match="ordered topology"):
        ReferenceTemplateRobustnessRunner(root, controller_factory=forbidden).run_all()
    assert ledger.read_bytes() == before
    assert load_reference_template_robustness_study(root) == snapshot


def test_matching_starts_with_different_coordinates_and_unrelated_mesh_reach_report(tmp_path):
    config = _project_with_different_topology(tmp_path, "order")
    root = tmp_path / "study"
    # The third subject remains a target but is outside the two maximin starts.
    create_reference_template_robustness_study(config, root, start_count=3)
    frozen = json.loads((root / robustness.TEMPLATE_ROBUSTNESS_MANIFEST).read_text("utf-8"))
    assert len(frozen["subjects"]) == 3
    assert all(arm["source_template_filename"] != "subject-03.vtk" for arm in frozen["arms"])
    starts = [read_vtk_polydata(root / arm["template_copy"]) for arm in frozen["arms"]]
    assert len({mesh.vertices for mesh in starts}) == 3
    completed = ReferenceTemplateRobustnessRunner(
        root, controller_factory=_SyntheticController,
    ).run_all()
    assert completed.status == "completed", [run.error for run in completed.runs]
    assert len(completed.assessment["pairwise_comparisons"]) == 3
    assert load_reference_template_robustness_study(root) == completed


def test_template_robustness_study_freezes_three_distinct_starts_without_running(
    tmp_path: Path,
) -> None:
    snapshot = create_reference_template_robustness_study(
        CONFIG,
        tmp_path / "template-robustness",
        start_count=3,
        maximum_iterations=25,
    )

    assert snapshot.status == "ready"
    assert snapshot.completed_run_count == 0
    assert len(snapshot.runs) == 3
    assert {run.status for run in snapshot.runs} == {"pending"}
    manifest = json.loads(
        (snapshot.study_directory / "template-robustness-study.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["design"]["only_intended_difference"] == (
        "initial template geometry"
    )
    assert len({arm["template_sha256"] for arm in manifest["arms"]}) == 3
    configs = [
        yaml.safe_load(run.config_path.read_text(encoding="utf-8"))
        for run in snapshot.runs
    ]
    assert {config["optimization"]["max_iterations"] for config in configs} == {25}
    assert len({config["input"]["template"] for config in configs}) == 3
    assert len({config["model"]["attachment"]["kernel_width"] for config in configs}) == 1
    assert len({config["model"]["deformation"]["kernel_width"] for config in configs}) == 1
    for config, run in zip(configs, snapshot.runs, strict=True):
        subjects = {
            path.name
            for path in (run.config_path.parent / config["input"]["directory"])
            .resolve()
            .glob("*.vtk")
        }
        assert subjects == {f"subject-{index:02d}.vtk" for index in range(1, 6)}


def test_template_robustness_study_rejects_changed_frozen_arm(tmp_path: Path) -> None:
    snapshot = create_reference_template_robustness_study(
        CONFIG,
        tmp_path / "template-robustness",
        start_count=2,
    )
    snapshot.runs[0].config_path.write_text(
        snapshot.runs[0].config_path.read_text(encoding="utf-8") + "\n# changed\n",
        encoding="utf-8",
    )

    with pytest.raises(ReferenceTemplateRobustnessError, match="changed"):
        load_reference_template_robustness_study(snapshot.study_directory)


class _InterruptedController:
    def __init__(self, request) -> None:
        self.request = request

    def request_cancel(self) -> bool:
        return True

    def run(self, *, event_callback=None):
        self.request.destination.mkdir(parents=True)
        return SimpleNamespace(completed=False)


def test_template_robustness_runner_records_safe_interruption_and_resume_state(
    tmp_path: Path,
) -> None:
    snapshot = create_reference_template_robustness_study(
        CONFIG,
        tmp_path / "template-robustness",
        start_count=2,
    )

    interrupted = ReferenceTemplateRobustnessRunner(
        snapshot.study_directory,
        controller_factory=_InterruptedController,
    ).run_all()

    assert interrupted.status == "ready_to_retry"
    assert interrupted.runs[0].status == "failed"
    assert "cancelled safely" in interrupted.runs[0].error
    assert interrupted.runs[0].attempts == 1
    assert interrupted.runs[1].status == "pending"


def test_template_robustness_cli_freezes_design_and_reports_status(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    destination = tmp_path / "cli-template-robustness"

    assert (
        main(
            [
                "reference-template-robustness-init",
                str(CONFIG),
                "--output",
                str(destination),
                "--starts",
                "2",
            ]
        )
        == 0
    )
    assert "No atlas process was started" in capsys.readouterr().out

    assert (
        main(
            [
                "reference-template-robustness-status",
                str(destination),
                "--json",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert '"status": "ready"' in output
    assert '"run_count": 2' in output
