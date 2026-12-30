from __future__ import annotations

import json
import pickle
import shutil
from fnmatch import fnmatchcase
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_runs import abandon_prepared_run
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
from diffeoforge.runs import prepare_run, recover_run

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
    assert frozen["study_version"] == "0.2"
    assert frozen["metric_version"] == "0.3"
    assert frozen["surface_metric"]["specimen"]["version"] == "atlas-point-to-surface-v2"
    assert all(run.evidence.metric_version == "0.3" for run in completed.runs)
    report = json.loads(completed.report_json_path.read_bytes())
    assert report["metric_version"] == frozen["metric_version"]
    assert report["surface_metric"] == frozen["surface_metric"]
    html = completed.report_html_path.read_text(encoding="utf-8")
    assert "complete opposite surface" in html
    assert "Template P95 compares corresponding vertices" in html


def test_unmarked_template_study_resumes_with_original_metric_and_report(tmp_path, monkeypatch):
    root = tmp_path / "study"
    with monkeypatch.context() as legacy:
        legacy.setattr(robustness, "TEMPLATE_ROBUSTNESS_VERSION", "0.1")
        legacy.setattr(robustness, "metric_fields", lambda: {})
        create_reference_template_robustness_study(CONFIG, root, start_count=2)

    def forbid_current(*args, **kwargs):
        pytest.fail("A frozen legacy study cannot switch residual methods")

    monkeypatch.setattr(robustness, "collect_reference_validation_run_evidence", forbid_current)
    runner = ReferenceTemplateRobustnessRunner(root, controller_factory=_SyntheticController)

    def pause(event):
        if event["event"] == "run_completed":
            runner.request_cancel()

    assert runner.run_all(event_callback=pause).completed_run_count == 1
    completed = ReferenceTemplateRobustnessRunner(
        root, controller_factory=_SyntheticController,
    ).run_all()
    assert completed.status == "completed"
    assert all(run.evidence.metric_version == "0.2" for run in completed.runs)
    for event in robustness._load_events(root):
        if event["event"] == "run_completed":
            assert "metric_version" not in event["evidence"]
    paths = completed.report_json_path, completed.report_html_path
    before = [path.read_bytes() for path in paths]
    assert {"metric_version", "surface_metric"}.isdisjoint(json.loads(before[0]))
    assert b"complete opposite surface" not in before[1]
    assert load_reference_template_robustness_study(root) == completed
    assert [path.read_bytes() for path in paths] == before


def test_new_template_study_rejects_missing_metric(tmp_path, monkeypatch):
    monkeypatch.setattr(robustness, "metric_fields", lambda: {})
    with pytest.raises(ReferenceTemplateRobustnessError, match="metric"):
        create_reference_template_robustness_study(CONFIG, tmp_path / "study", start_count=2)


def test_template_study_rejects_legacy_measurements_before_publish_and_reload(
    tmp_path, monkeypatch,
):
    root = tmp_path / "study"
    create_reference_template_robustness_study(CONFIG, root, start_count=2)
    monkeypatch.setattr(
        robustness, "collect_reference_validation_run_evidence",
        robustness.collect_legacy_validation_run_evidence,
    )
    with pytest.raises(ReferenceTemplateRobustnessError, match="Residual metric"):
        ReferenceTemplateRobustnessRunner(root, controller_factory=_SyntheticController).run_all()
    events = robustness._load_events(root)
    assert all(event["event"] != "run_completed" for event in events)
    # Even a complete, correctly chained historical record cannot be mixed into this study.
    first = events[1]
    arm = first["arm_id"]
    evidence = robustness.collect_legacy_validation_run_evidence(
        root / first["run_directory"], run_id=arm, finalist_id=arm, cohort_id="full-cohort",
    )
    robustness._append_event(root, "run_completed", {
        "arm_id": arm, "attempt": 1, "run_directory": first["run_directory"],
        "evidence": evidence.as_manifest(),
    })
    with pytest.raises(ReferenceTemplateRobustnessError, match="Residual metric"):
        load_reference_template_robustness_study(root)
    assert not (root / robustness.TEMPLATE_ROBUSTNESS_REPORT_JSON).exists()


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


@pytest.mark.parametrize("change", ["extra", "removed", "renamed", "replaced"])
def test_template_study_requires_frozen_names_and_bytes_before_resume(tmp_path, change):
    root = tmp_path / "study"
    create_reference_template_robustness_study(CONFIG, root, start_count=2)
    runner = ReferenceTemplateRobustnessRunner(root, controller_factory=_SyntheticController)

    def pause(event):
        if event["event"] == "run_completed":
            runner.request_cancel()

    assert runner.run_all(event_callback=pause).completed_run_count == 1
    ledger = root / robustness.TEMPLATE_ROBUSTNESS_EVENTS
    before = ledger.read_bytes()
    subjects = root / "inputs" / "subjects"
    mesh = subjects / "subject-01.vtk"
    if change == "extra":
        shutil.copyfile(mesh, subjects / "extra.vtk")
    elif change == "renamed":
        mesh.rename(subjects / "renamed.vtk")
    else:
        # Never write through the hardlink to the original example.
        mesh.unlink()
        if change == "replaced":
            shutil.copyfile(subjects / "subject-02.vtk", mesh)
    with pytest.raises(ReferenceTemplateRobustnessError, match="cohort|changed or is absent"):
        ReferenceTemplateRobustnessRunner(root, controller_factory=_SyntheticController).run_all()
    assert ledger.read_bytes() == before
    assert not (root / robustness.TEMPLATE_ROBUSTNESS_REPORT_JSON).exists()


@pytest.mark.parametrize(
    "when,launches", [("dispatch", 0), ("backend", 1), ("between", 1), ("last", 2)]
)
def test_template_checks_cohort_at_dispatch_collection_and_report(tmp_path, when, launches):
    root = tmp_path / "study"
    create_reference_template_robustness_study(CONFIG, root, start_count=2)
    subjects = root / "inputs" / "subjects"
    extra = subjects / "added.vtk"
    started = []

    def add_mesh():
        shutil.copyfile(subjects / "subject-01.vtk", extra)

    class Controller(_SyntheticController):
        def run(self, **kwargs):
            started.append(self.request.destination)
            result = super().run(**kwargs)
            if when == "backend":
                add_mesh()
            return result

    def inject(event):
        if event["event"] == "run_started" and when == "dispatch":
            add_mesh()
        if event["event"] == "run_completed" and (
            (when == "between" and len(started) == 1) or (when == "last" and len(started) == 2)
        ):
            add_mesh()

    runner = ReferenceTemplateRobustnessRunner(root, controller_factory=Controller)
    with pytest.raises(ReferenceTemplateRobustnessError, match="cohort"):
        runner.run_all(event_callback=inject)
    assert len(started) == launches
    assert not (root / robustness.TEMPLATE_ROBUSTNESS_REPORT_JSON).exists()
    events = robustness._load_events(root)
    if when in {"dispatch", "backend"}:
        assert events[-1]["event"] == "run_failed"
        assert all(event["event"] != "run_completed" for event in events)
    if when == "last":
        extra.unlink()
        (subjects / "note.log").write_text("unrelated")
        completed = runner.run_all()
        assert completed.status == "completed"
        assert completed.assessment["subject_count"] == 5
        assert len(started) == launches


class _TransientInputController(_SyntheticController):
    """Run on a substituted subject but restore the source before collection."""

    def run(self, **kwargs):
        directory = self.request.config_path.parents[2] / "inputs" / "subjects"
        original = directory / "subject-01.vtk"
        backup = original.rename(directory / "saved")
        try:
            shutil.copyfile(directory / "subject-02.vtk", original)
            return super().run(**kwargs)
        finally:
            backup.replace(original)


def test_template_metrics_reject_staged_subject_swap_after_source_restored(tmp_path):
    root = tmp_path / "study"
    create_reference_template_robustness_study(CONFIG, root, start_count=2)
    runner = ReferenceTemplateRobustnessRunner(root, controller_factory=_TransientInputController)
    with pytest.raises(ReferenceTemplateRobustnessError, match="frozen cohort"):
        runner.run_all()
    rejected = load_reference_template_robustness_study(root)
    assert rejected.status == "ready_to_retry"
    assert rejected.completed_run_count == 0
    assert rejected.runs[1].attempts == 0
    assert "frozen cohort" in rejected.runs[0].error
    assert not (root / robustness.TEMPLATE_ROBUSTNESS_REPORT_JSON).exists()


@pytest.mark.parametrize("completed", [1, 2])
def test_legacy_template_arms_cannot_share_wrong_input_bytes(tmp_path, completed):
    root = tmp_path / "study"
    snapshot = create_reference_template_robustness_study(CONFIG, root, start_count=2)
    manifest = robustness._verify_manifest(root)
    # Emulate old runs measured without comparison to the declared SHA-256 values.
    for arm in snapshot.runs[:completed]:
        request = robustness._launch_request(root, manifest, arm)
        _TransientInputController(request).run()
        evidence = robustness.collect_reference_validation_run_evidence(
            request.destination, run_id=arm.arm_id, finalist_id=arm.arm_id, cohort_id="full-cohort",
        )
        robustness._append_event(root, "run_completed", {
            "arm_id": arm.arm_id,
            "run_directory": request.destination.relative_to(root).as_posix(),
            "evidence": evidence.as_manifest(),
        })
    before = robustness._load_events(root)
    with pytest.raises(ReferenceTemplateRobustnessError, match="cohort"):
        ReferenceTemplateRobustnessRunner(root, controller_factory=_SyntheticController).run_all()
    assert robustness._load_events(root) == before
    assert not (root / robustness.TEMPLATE_ROBUSTNESS_REPORT_JSON).exists()


def test_template_cannot_resume_checkpoint_with_extra_staged_subject(tmp_path):
    root = tmp_path / "study"
    create_reference_template_robustness_study(CONFIG, root, start_count=2, maximum_iterations=10)
    subjects = root / "inputs" / "subjects"

    class Interrupted(_SyntheticController):
        def run(self, **kwargs):
            extra = shutil.copyfile(subjects / "subject-01.vtk", subjects / "extra.vtk")
            run = prepare_run(self.request.config_path, run_id=self.request.run_id)
            extra.unlink()
            abandon_prepared_run(run, checkpoint=pickle.dumps({"current_iteration": 3}))
            recover_run(run, reason="synthetic interruption", confirm_process_stopped=True)
            return SimpleNamespace(completed=False, outcome="interrupted")

    runner = ReferenceTemplateRobustnessRunner(root, controller_factory=Interrupted)
    assert runner.run_all().status == "ready_to_retry"
    before = robustness._load_events(root)

    def forbidden(request):
        pytest.fail("A checkpoint with the wrong cohort must not dispatch")

    with pytest.raises(ReferenceTemplateRobustnessError, match="cohort"):
        ReferenceTemplateRobustnessRunner(root, controller_factory=forbidden).run_all()
    assert robustness._load_events(root) == before


def test_template_run_ledger_cannot_rebind_the_frozen_cohort(tmp_path):
    root = tmp_path / "study"
    create_reference_template_robustness_study(CONFIG, root, start_count=2)
    other = tmp_path / "other"
    create_reference_template_robustness_study(CONFIG, other, start_count=2)
    shutil.copyfile(
        other / robustness.TEMPLATE_ROBUSTNESS_EVENTS, root / robustness.TEMPLATE_ROBUSTNESS_EVENTS,
    )
    with pytest.raises(ReferenceTemplateRobustnessError, match="manifest"):
        load_reference_template_robustness_study(root)


def test_template_arms_keep_mixed_case_extension_on_case_sensitive_workers(tmp_path):
    source = tmp_path / "source"
    shutil.copytree(CONFIG.parent / "synthetic" / "meshes", source / "synthetic" / "meshes")
    mesh = source / "synthetic" / "meshes" / "subject-01.vtk"
    mesh.rename(mesh.with_name("another.VtK"))
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    config["input"]["subject_pattern"] = "*.[vV][tT][kK]"
    path = source / "atlas.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    root = tmp_path / "study"
    study = create_reference_template_robustness_study(path, root, start_count=2)
    for arm in study.runs:
        settings = yaml.safe_load(arm.config_path.read_text(encoding="utf-8"))
        assert fnmatchcase("another.VtK", settings["input"]["subject_pattern"])
    completed = ReferenceTemplateRobustnessRunner(
        root, controller_factory=_SyntheticController,
    ).run_all()
    assert completed.assessment["subject_count"] == 5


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
