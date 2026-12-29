import math

import pytest
from pilot_view_helpers import wait_pilot_view
from test_reference_integration_check import _fourth

from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_pilot_qualification as qualification
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_fixed_shooting import movement


def _evidence():
    zero = dict(rms=0.0, p95=0.0, maximum=0.0)
    optimizer = dict(
        template=zero, subjects={"a": zero, "b": zero}, velocity_relative={"a": 0.0, "b": 0.0}
    )
    return (
        optimizer,
        {"10->19": {"a": dict(zero), "b": dict(zero)}},
        {"a": dict(zero), "b": dict(zero)},
    )


@pytest.mark.parametrize(
    "gate", ["optimizer", "geometry", "velocity", "integration", "roundtrip", "invalid"]
)
def test_each_gate_blocks_independently_including_one_bad_specimen(gate):
    optimizer, integration, roundtrip = _evidence()
    if gate == "geometry":
        optimizer["subjects"]["b"] = dict(rms=0.006)
    if gate == "velocity":
        optimizer["velocity_relative"]["b"] = 0.011
    if gate == "integration":
        integration["10->19"]["b"]["maximum"] = 0.021
    if gate == "roundtrip":
        roundtrip["b"]["maximum"] = 0.001
    failures = qualification.failed_gates(
        optimizer,
        integration,
        roundtrip,
        converged=gate != "optimizer",
        objective_relative=0,
        valid_geometry=gate != "invalid",
    )
    assert failures


def test_converged_geometry_does_not_hide_objective_drift():
    a, b, c = _evidence()
    assert qualification.failed_gates(a, b, c, converged=True, objective_relative=0.011)
    assert not qualification.failed_gates(a, b, c, converged=True, objective_relative=0.001)


@pytest.mark.parametrize("signal", ["tolerance_threshold", "lbfgs_tolerance"])
def test_only_explicit_tolerance_can_confirm_new_checkpoint(signal):
    metrics = dict(converged=True, optimizer_stop_signal=signal)
    assert qualification._checkpoint_stop(metrics) == signal
    with pytest.raises(ValueError, match="convergence"):
        qualification._checkpoint_stop(dict(converged=False, optimizer_stop_signal=signal))
    with pytest.raises(ValueError, match="convergence"):
        qualification._checkpoint_stop(dict(converged=True))
    assert qualification._checkpoint_stop(dict(converged=False)) == "unknown"


@pytest.mark.parametrize("term", ["objective", "geometry", "velocity"])
@pytest.mark.parametrize("direction", [-1, 0, 1])
def test_optimizer_bounds_are_inclusive_without_rounding(term, direction):
    optimizer, integration, roundtrip = _evidence()
    limit = {"objective": 0.01, "geometry": 0.005, "velocity": 0.01}[term]
    value = math.nextafter(limit, direction) if direction else limit
    if term == "geometry":
        optimizer["subjects"]["b"] = dict(rms=value)
    if term == "velocity":
        optimizer["velocity_relative"]["b"] = value
    failures = qualification.failed_gates(
        optimizer, integration, roundtrip, converged=True,
        objective_relative=value if term == "objective" else 0.0,
    )
    assert len(failures) == int(direction > 0)


def _stub(monkeypatch):
    from test_reference_adaptive_calibration import seed_stub

    def bind(snapshot, identifier, destination):
        seed = seed_stub(snapshot, identifier, destination)
        c = next(c for c in snapshot.candidates if c.candidate_id == identifier)
        run = study.calibration_candidate_run_directory(c)
        seed.update(
            source_manifest_sha256=sha256_file(run / "manifest.json"), source_run_directory=str(run)
        )
        return seed

    monkeypatch.setattr(qualification, "bind_learned_seed", bind)


@pytest.mark.parametrize("extended", [False, True])
def test_legacy_declared_queue_accepts_bound_qualification_and_keeps_original_evidence(
    tmp_path, monkeypatch, extended
):
    from diffeoforge import reference_integration_check as integration

    runner, _ = _fourth(tmp_path, monkeypatch)
    legacy = runner.run_current_stage()
    if extended:
        integration.add_finer_resolution(legacy.study_directory)
        legacy = runner.run_current_stage()
    _stub(monkeypatch)
    old = {p: p.read_bytes() for p in legacy.study_directory.rglob("*") if p.is_file()}
    prepared, identifier = qualification.prepare(legacy)
    assert prepared.integration_tolerances == legacy.integration_tolerances
    assert prepared.candidates[:-1] == legacy.candidates
    # Reopening and review both use the full verifier, including old declarations.
    reopened = study.load_reference_calibration_study(prepared.study_directory)
    assert reopened == prepared
    assert study.assess_reference_calibration_snapshot(
        reopened, qualification_preview=True
    ).version == qualification.VERSION
    for path, data in old.items():
        assert path.read_bytes().startswith(data) if path.name == study.STUDY_EVENTS else (
            path.read_bytes() == data
        )
    done = runner.run_current_stage(candidate_ids={identifier})
    assert done.candidates[:-1] == legacy.candidates
    assert done.candidates[-1].status == "completed"
    assert identifier not in done.visual_reviews
    assert study.load_reference_calibration_study(done.study_directory) == done
    again, next_id = qualification.prepare(done, candidate_id=identifier)
    assert next_id != identifier
    assert again.candidates[:-1] == done.candidates
    # A valid declaration does not excuse an omitted, reordered or unknown row.
    events = study._load_events(again.study_directory)
    manifest = study._verify_manifest(again.study_directory)
    for rows in (
        again.candidates[:-1], again.candidates[::-1], (*again.candidates, legacy.candidates[0])
    ):
        with pytest.raises(ValueError, match="queue differs"):
            integration.verified_tolerances(manifest, again.current_stage, rows, events)


def test_prospective_checkpoint_preserves_source_and_does_not_run_old_grid(tmp_path, monkeypatch):
    runner, fourth = _fourth(tmp_path, monkeypatch)
    _stub(monkeypatch)
    prepared, identifier = qualification.prepare(fourth)
    assert prepared.current_stage.order == 4
    assert not prepared.integration_tolerances
    events = study._load_events(prepared.study_directory)
    assert qualification.declarations(events)[-1]["criteria"] == qualification.CRITERIA
    done = runner.run_current_stage(candidate_ids={identifier})
    new = next(c for c in done.candidates if c.candidate_id == identifier)
    assert new.status == "completed"
    assert new.candidate_id not in done.visual_reviews  # Previous anatomy approval never transfers.
    assert all(
        c.attempts == 0 for c in done.candidates if c.candidate_id.startswith("timepoints-0")
    )
    assert all(
        c.metrics == prepared.candidates[i].metrics for i, c in enumerate(done.candidates[:-1])
    )
    assert (
        study.load_reference_calibration_study(done.study_directory).candidates == done.candidates
    )
    with pytest.raises(ValueError):
        new.config_path.write_text(
            new.config_path.read_text().replace("convergence_tolerance:", "wrong_tolerance:")
        )
        study.load_reference_calibration_study(done.study_directory)


def test_fixed_vertex_comparison_rejects_changed_topology_and_measures_tail(tmp_path):
    from pathlib import Path

    source = Path(__file__).parents[1] / "examples/synthetic/meshes/template.vtk"
    assert movement(source, source, 1) == dict(rms=0, p95=0, maximum=0)
    changed = tmp_path / "changed.vtk"
    from diffeoforge.mesh import read_vtk_polydata, write_vtk_polydata

    mesh = read_vtk_polydata(source)
    triangles = list(mesh.triangles)
    a, b, c = triangles[0]
    triangles[0] = (a, c, b)
    write_vtk_polydata(changed, mesh.vertices, triangles)
    with pytest.raises(ValueError, match="topology"):
        movement(source, changed, 1)


def test_one_checkpoint_needs_human_review_and_cannot_select_legacy_refits(tmp_path, monkeypatch):
    runner, fourth = _fourth(tmp_path, monkeypatch)
    _stub(monkeypatch)
    prepared, identifier = qualification.prepare(fourth)
    done = runner.run_current_stage(candidate_ids={identifier})
    study._append_event(done.study_directory, "stage_awaiting_review", dict(stage_id="timepoints"))
    done = study.load_reference_calibration_study(done.study_directory)
    assessment = study.assess_reference_calibration_snapshot(done)
    assert assessment.version == qualification.VERSION
    assert assessment.balanced_candidate_id is None
    assert all(not c.eligible for c in assessment.candidates)
    assert (
        study.load_reference_calibration_study(done.study_directory).visual_reviews.get(identifier)
        is None
    )


def _complete_check(tmp_path, monkeypatch, *, legacy=False, stop=None, cancel_at=None):
    import shutil
    from dataclasses import replace

    from test_reference_calibration_study import _approve_for_test

    runner, fourth = _fourth(tmp_path, monkeypatch)
    if legacy:
        fourth = runner.run_current_stage()
    _stub(monkeypatch)
    template = next((fourth.study_directory / "inputs/template").glob("*.vtk"))
    names = [s.filename for s in fourth.plan.selected_pilot_subjects]
    row = dict(rms=0.0, p95=0.0, maximum=0.0)
    optimizer = dict(
        template=row, subjects={n: row for n in names}, velocity_relative={n: 0.0 for n in names}
    )
    monkeypatch.setattr(qualification, "optimizer_check", lambda *a: optimizer)
    monkeypatch.setattr(
        qualification, "_reconstructions", lambda r: (None, {n: template for n in names})
    )
    counts = []

    def shoot(config, seed_root, seed, destination, count, **kwargs):
        counts.append(count)
        destination.mkdir(parents=True)
        paths = {}
        for n in names:
            p = destination / n
            shutil.copyfile(template, p)
            paths[n] = p
        return paths, {}

    monkeypatch.setattr(qualification, "shoot", shoot)
    if stop is not None:
        collect = study.collect_reference_calibration_run_metrics

        def stopped(run):
            metrics = collect(run)
            return replace(
                metrics, converged=False, optimizer_stop_signal=stop,
                final_iteration=metrics.maximum_iterations if stop == "maximum_iterations" else 8,
            )

        monkeypatch.setattr(study, "collect_reference_calibration_run_metrics", stopped)
    if legacy:
        # Resume the declaration left behind by the old loader failure.
        pending, _ = qualification.prepare(fourth)
        declaration = qualification.declarations(study._load_events(pending.study_directory))[-1]
    def preview(*args):
        if cancel_at is not None and len(counts) == cancel_at:
            runner.request_cancel()

    done = qualification.run(runner, preview_callback=preview if cancel_at else None)
    if legacy:
        records = qualification.declarations(study._load_events(done.study_directory))
        assert records == (declaration,)
        assert done.candidates[:-1] == fourth.candidates
    return runner, done, counts, _approve_for_test


@pytest.mark.parametrize("stop,phrase", [
    ("maximum_iterations", "Iteration limit reached"),
    ("line_search_exhausted", "Line search exhausted"),
    ("numerical_stagnation", "Numerical stagnation"),
    ("unknown", "stop reason unknown"),
    ("pilot_review_request", "stopped for pilot review"),
])
def test_unconfirmed_checkpoint_binds_its_actual_stop(tmp_path, monkeypatch, stop, phrase):
    _, done, _, _ = _complete_check(tmp_path, monkeypatch, stop=stop)
    candidate = done.candidates[-1]
    receipt = qualification.verified_receipts(done)[candidate.candidate_id]
    assert receipt["version"] == qualification.RECEIPT_VERSION
    assert receipt["optimizer_stop_signal"] == stop
    assert not receipt["numerical_pass"]
    assert phrase in receipt["failed_gates"][0]
    assessed = study.assess_reference_calibration_snapshot(done)
    assert not assessed.candidates[-1].eligible
    assert phrase in assessed.candidates[-1].rejection_reasons[0]
    assert ("limit" in receipt["failed_gates"][0]) == (stop == "maximum_iterations")


def test_legacy_failed_receipt_reopens_without_rewriting_the_cap_message(tmp_path, monkeypatch):
    write = study._write_json
    original = (
        "Optimizer check reached its cap: continue the saved checkpoint. "
        "Its anatomy remains available for review"
    )

    def historical(path, data, **kwargs):
        if path.name.startswith("receipt-"):
            data = dict(data, version="independent-pilot-qualification-v1", failed_gates=[original])
            data.pop("optimizer_stop_signal")
        return write(path, data, **kwargs)

    monkeypatch.setattr(study, "_write_json", historical)
    _, done, _, _ = _complete_check(tmp_path, monkeypatch, stop="line_search_exhausted")
    candidate = done.candidates[-1]
    receipt = qualification.verified_receipts(done)[candidate.candidate_id]
    assert receipt["failed_gates"] == [original]
    path = next(candidate.config_path.parent.glob("receipt-*.json"))
    digest = sha256_file(path)
    reopened = study.load_reference_calibration_study(done.study_directory)
    check = study.assess_reference_calibration_snapshot(reopened).candidates[-1]
    assert not check.eligible
    assert "Line search exhausted" in check.rejection_reasons[0]
    assert original not in check.rejection_reasons
    assert sha256_file(path) == digest


@pytest.mark.parametrize("field,value", [
    ("optimizer_stop_signal", "maximum_iterations"), ("optimizer_stop_signal", None),
    ("converged", True),
])
def test_receipt_must_agree_with_bound_optimizer_evidence(tmp_path, monkeypatch, field, value):
    _, done, _, _ = _complete_check(tmp_path, monkeypatch, stop="line_search_exhausted")
    read = study._read_json

    def inconsistent(path, *args, **kwargs):
        data = read(path, *args, **kwargs)
        if path.name.startswith("receipt-"):
            data[field] = value
        return data

    monkeypatch.setattr(study, "_read_json", inconsistent)
    with pytest.raises(ValueError, match="checkpoint"):
        qualification.verified_receipts(done)


@pytest.mark.parametrize("when", [1, 3])
def test_cancel_after_grid_leaves_check_unfinished(tmp_path, monkeypatch, when):
    _, done, counts, _ = _complete_check(tmp_path, monkeypatch, cancel_at=when)
    assert len(counts) == when
    assert not qualification.verified_receipts(done)
    assert not list(done.candidates[-1].config_path.parent.glob("receipt-*.json"))


@pytest.mark.parametrize("legacy", [False, True])
def test_complete_check_requires_fresh_qc_and_exports_exact_receipt(tmp_path, monkeypatch, legacy):
    runner, done, counts, approve = _complete_check(tmp_path, monkeypatch, legacy=legacy)
    new = done.candidates[-1]
    n = int(done.current_stage.candidates[-1].values["timepoints"])
    assert counts == [n, 2 * n - 1, 4 * n - 3]
    assert not study.assess_reference_calibration_snapshot(done).balanced_candidate_id
    approve(done.study_directory, new.candidate_id)
    done = study.load_reference_calibration_study(done.study_directory)
    assessed = study.assess_reference_calibration_snapshot(done)
    assert assessed.balanced_candidate_id == new.candidate_id
    assert not assessed.automatic_selection_allowed
    audit = qualification.export_audit(done.study_directory, tmp_path / "audit.json")
    assert audit.is_file()
    result, assessment = study.record_reference_calibration_stage_review(
        done.study_directory, selected_candidate_id=new.candidate_id, visual_approvals={}
    )
    assert result.status == "completed"
    report = study.load_reference_calibration_report(result.study_directory)
    assert report["numerical_qualification"][0]["numerical_pass"]
    assert report["full_cohort_confirmation_required"]
    assert study.load_reference_calibration_study(result.study_directory).status == "completed"
    import json

    completed_audit = qualification.export_audit(
        result.study_directory, tmp_path / "completed-audit.json"
    )
    assert json.loads(completed_audit.read_text())["qualification"][new.candidate_id][
        "numerical_pass"
    ]
    assert "Independent numerical qualification" in result.report_html_path.read_text(
        encoding="utf-8"
    )
    receipt = qualification.verified_receipts(done)[new.candidate_id]
    path = done.study_directory / next(iter(receipt["artifacts"]))
    path.write_bytes(path.read_bytes() + b"\n ")
    with pytest.raises(ValueError, match="changed"):
        study.load_reference_calibration_study(result.study_directory)


def test_artifact_tampering_blocks_qualified_selection(tmp_path, monkeypatch):
    _, done, _, approve = _complete_check(tmp_path, monkeypatch)
    approve(done.study_directory, done.candidates[-1].candidate_id)
    done = study.load_reference_calibration_study(done.study_directory)
    receipt = qualification.verified_receipts(done)[done.candidates[-1].candidate_id]
    path = done.study_directory / next(iter(receipt["artifacts"]))
    path.write_bytes(path.read_bytes() + b"\n ")
    with pytest.raises(ValueError, match="changed"):
        study.assess_reference_calibration_snapshot(done)


def test_notification_deduplicates_without_forcing_focus_and_keeps_iteration(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    app = QApplication.instance() or QApplication([])
    runner, fourth = _fourth(tmp_path, monkeypatch)
    done = runner.run_current_stage()
    monkeypatch.setattr(
        study,
        "atlas_rms_distance",
        lambda *a: (_ for _ in ()).throw(
            AssertionError("UI must not refit-compare legacy atlases")
        ),
    )
    dialog = ReferenceCalibrationDialog(done.study_directory)
    wait_pilot_view(dialog)
    calls = []
    monkeypatch.setattr(QApplication, "alert", lambda *a: calls.append(a))
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", lambda: False)
    dialog.showMinimized()
    dialog._notify_review_ready()
    dialog._notify_review_ready()
    assert len(calls) == 1
    assert dialog.isMinimized()
    from dataclasses import replace

    dialog._snapshot = replace(
        done,
        status="ready",
        early_screening=dict(current_status="completed", complete=False, current_child="probe"),
    )
    dialog._notify_review_ready()
    dialog._notify_review_ready()
    assert len(calls) == 2
    identifier = done.candidates[0].candidate_id
    dialog._event(dict(event="candidate_started", candidate_id=identifier))
    dialog._event(
        dict(
            event="candidate_worker_event",
            candidate_id=identifier,
            worker_event=dict(kind="progress", payload=dict(iteration=12, maximum_iterations=300)),
        )
    )
    dialog._event(
        dict(
            event="candidate_worker_event",
            candidate_id=identifier,
            worker_event=dict(kind="activity", payload=dict(elapsed_seconds=120)),
        )
    )
    assert "12 / 300" in dialog.status.text() and "2.0 min" in dialog.status.text()
    dialog.close()
    app.processEvents()


def test_finer_refit_preserves_source_but_does_not_claim_qualification(tmp_path, monkeypatch):
    runner, fourth = _fourth(tmp_path, monkeypatch)
    _stub(monkeypatch)
    done = qualification.run(runner, finer_model=True)
    declarations = qualification.declarations(study._load_events(done.study_directory))
    assert len(declarations) == 1
    declaration = declarations[0]
    assert declaration["refinement_timepoints"] == (
        2 * declaration["continuation_seed"]["model"]["deformation"]["timepoints"] - 1
    )
    assert not qualification.verified_receipts(done)
    assert not study.assess_reference_calibration_snapshot(done).balanced_candidate_id
    assert done.candidates[-1].status == "completed"
    assert done.visual_reviews.get(done.candidates[-1].candidate_id) is None
    assert study.load_reference_calibration_study(done.study_directory).status == "awaiting_review"


def test_nonfinite_measurement_fails_closed():
    optimizer, integration, roundtrip = _evidence()
    integration["10->19"]["b"]["maximum"] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        qualification.failed_gates(
            optimizer, integration, roundtrip, converged=True, objective_relative=0
        )


def test_audit_contains_individual_trials_approval_and_plan_b(tmp_path, monkeypatch):
    import json

    from test_reference_calibration_study import _approve_for_test, _review_ready_stage
    from test_reference_sequential_fit import _measured

    from diffeoforge import reference_fit_search as search
    from diffeoforge import reference_sequential_fit as sequence

    runner, _ = _review_ready_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(search, "measure_original_fit", _measured)
    first = sequence.run_specimen_sequence(runner)
    cid = first.candidates[0].candidate_id
    _approve_for_test(first.study_directory, cid)
    second = sequence.run_specimen_sequence(runner, action=("advance", cid, 0))
    later = sequence.run_specimen_sequence(runner, action=("maybe", cid, 0))
    path = qualification.export_audit(later.study_directory, tmp_path / "sequence-audit.json")
    audit = json.loads(path.read_text(encoding="utf-8"))
    state = audit["specimen_sequence"]
    assert len(state["approved"]) == 1
    assert state["fallbacks"]["1"]["study"] == second.study_directory.name
    assert len(audit["individual_trials"]) == len(state["trials"]) >= 3
    assert audit["specimen_sequence_source"]["events"]
    assert any(
        e["event"] == "candidate_visual_review"
        for trial in audit["individual_trials"]
        for e in trial["events"] + trial["reviews"]
    )


def test_optimizer_compares_physical_fields_on_common_probes(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    import numpy as np

    template = Path(__file__).parents[1] / "examples/synthetic/meshes/template.vtk"
    names = ("a", "b")
    controls = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    momenta = np.array(
        [[[0.01, 0.02, 0.0], [0.03, 0.01, 0.0]], [[0.01, 0.0, 0.01], [0.0, 0.01, 0.02]]]
    )
    report = SimpleNamespace(
        manifest=dict(effective_config=dict(model=dict(deformation=dict(kernel_width=1.0))))
    )
    before = SimpleNamespace(
        subject_labels=names, control_points=controls, momenta=momenta, run_report=report
    )
    after = SimpleNamespace(
        subject_labels=names,
        control_points=controls[::-1],
        momenta=momenta[:, ::-1],
        run_report=report,
    )
    monkeypatch.setattr(
        qualification,
        "_reconstructions",
        lambda r: (before if r == "before" else after, {n: template for n in names}),
    )
    monkeypatch.setattr(
        "diffeoforge.reference_holdout_study._trained_model_artifacts", lambda r: (template,)
    )
    result = qualification.optimizer_check("before", "after", dict(a=1.0, b=1.0), 1.0)
    assert max(result["velocity_relative"].values()) < 1e-12
    after.momenta = after.momenta * 2
    changed = qualification.optimizer_check("before", "after", dict(a=1.0, b=1.0), 1.0)
    assert all(abs(v - 1.0) < 1e-12 for v in changed["velocity_relative"].values())
