"""Early workload checks never launch an optimizer or alter acceptance gates."""

from __future__ import annotations

import threading
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from diffeoforge.desktop.reference_production_readiness import (
    assess_reference_production_readiness,
    assess_reference_resume_production_readiness,
)
from diffeoforge.desktop.reference_runtime_estimate import (
    AtlasTimingCheck,
    cohort_workload,
    estimate_reference_runtime,
)
from diffeoforge.report import collect_preflight

ROOT = Path(__file__).parents[1]
DEMO = ROOT / "examples" / "minimal-atlas-container.yaml"


def pilot():
    pf = collect_preflight(DEMO)
    config = deepcopy(pf.config)
    calibration = config["project"].setdefault("parameter_provenance", {}).setdefault(
        "recommendation", {}
    )
    calibration["calibration_result"] = {
        "runtime_calibration": {
            "pilot_subject_count": 2,
            "observations": [
                {"runtime_seconds": 50 + i, "final_iteration": 40, "candidate_id": f"test-{i}"}
                for i in range(3)
            ],
        }
    }
    return replace(pf, config=config)


@pytest.mark.parametrize("dense", [False, True])
def test_heavy_or_uneven_targets_cannot_hide_behind_small_pilot(dense):
    pf = pilot()
    assert estimate_reference_runtime(pf).confidence == "pilot_calibrated"
    cells = [500_000] * 5 if dense else [21_000, 10_000, 7_000, 7_000, 7_000]
    geometries = tuple(
        replace(mesh, cells=n) for mesh, n in zip(pf.subjects, cells, strict=True)
    )
    mixed = replace(pf, subjects=geometries)
    estimate = estimate_reference_runtime(mixed)
    work = cohort_workload(mixed)
    assert work.fixed_pairs == sum(n**2 for n in cells)
    assert work.repeated_pairs == pf.template.cells * (sum(cells) + 5 * pf.template.cells)
    assert work.costly is dense and work.uneven is not dense
    assert estimate.confidence == "very_low" and estimate.pilot_observation_count == 0
    assert Path(geometries[0].path).name in work.warning
    assert Path(geometries[1].path).name in work.warning
    assert str(ROOT) not in work.warning
    gate = assess_reference_production_readiness(mixed, observed_free_bytes=10**12)
    assert gate.surface_workload == work and work.warning in gate.warnings
    assert gate.ready and not gate.production_scale
    # Recovery reuses immutable settings, even if a fresh review now warns.
    manifest = {
        "input_count": {"subjects": len(cells)},
        "effective_config": pf.config,
        "inputs": [
            {"role": "template" if i == 0 else "subject", "geometry": vars(m),
             "staged_path": m.path}
            for i, m in enumerate((pf.template, *mixed.subjects))
        ],
    }
    evidence = SimpleNamespace(
        manifest=manifest, source_run=ROOT / "hypothetical", morphospace_history=None,
        result={"outputs": {"total_bytes": 100}},
    )
    resume = assess_reference_resume_production_readiness(evidence, observed_free_bytes=10**12)
    assert resume.ready and work.warning in resume.warnings and resume.surface_workload == work


def test_cumulative_extension_indices_do_not_calibrate_per_step_duration():
    pf = pilot()
    rec = pf.config["project"]["parameter_provenance"]["recommendation"]
    samples = rec["calibration_result"]["runtime_calibration"]["observations"]
    start = estimate_reference_runtime(pf)
    samples.extend(
        {"candidate_id": f"continue-{i}", "runtime_seconds": 25, "final_iteration": i}
        for i in (300, 600, 900, 1200)
    )
    assert start == estimate_reference_runtime(pf)
    del samples[1:3]
    assert estimate_reference_runtime(pf).confidence == "very_low"


def test_slow_initial_line_search_warns_without_projecting_its_cost():
    watch = AtlasTimingCheck()
    assert not watch.observe(0, 110.0, None, None)
    warning = watch.observe(1, 360.0, 250.0, None)
    assert "250.0 s/step" in warning and "100 steps" not in warning
    assert "100 steps" not in watch.observe(5, 624.0, None, None)
    assert "100 steps take 1.8 h" in watch.observe(6, 690.0, 66.0, None)


def test_first_intervals_exclude_setup_and_support_sparse_resume_and_delays():
    watch = AtlasTimingCheck()
    assert not watch.waiting(299)
    assert "including setup" in watch.waiting(301)
    assert not watch.observe(800, 4000, None, None)
    assert not watch.waiting(4020)
    assert "last joint objective" in watch.waiting(4301)
    assert "75.0 s/step" in watch.observe(802, 4150, None, None)
    assert not watch.observe(802, 4500, None, None)
    assert not watch.observe(803, 4151, 0.9, 0.5)
    assert "Slower than" in watch.observe(804, 4171, 20., 4.)
    assert not watch.observe(805, 4171, None, 100.)


def test_validation_includes_costly_tail_even_after_fast_completed_run(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from diffeoforge.desktop import reference_validation_dialog as ui

    pf = collect_preflight(DEMO)
    first, tail = tmp_path / "first.yaml", tmp_path / "tail.yaml"
    runs = [
        SimpleNamespace(status="completed", evidence=SimpleNamespace(runtime_seconds=1)),
        SimpleNamespace(status="pending", config_path=first),
        SimpleNamespace(status="pending", config_path=tail),
    ]
    altered = tmp_path / "large.vtk"
    snapshot = SimpleNamespace(runs=runs, study_directory=tmp_path)
    patch = replace(pf.inputs, subjects=(altered, *pf.inputs.subjects[1:]))
    monkeypatch.setattr(ui, "collect_preflight", lambda path: pf)
    monkeypatch.setattr(ui, "load_config", lambda path: deepcopy(pf.config))
    monkeypatch.setattr(ui, "validate_input_paths", lambda config, path: patch)
    seen = []

    def inspect(path):
        seen.append(path)
        assert path == altered
        return replace(pf.subjects[0], path=str(path), cells=3_000_000)

    monkeypatch.setattr(ui, "inspect_vtk", inspect)
    dialog = ui.ReferenceValidationDialog
    text = dialog._preflight_text(
        dialog, snapshot, mode="training", cancelled=threading.Event(),
    )
    assert "large.vtk" in text and "9,000,000,409,600" in text
    assert "host RAM" in text
    assert "measured completed runs" not in text
    assert seen == [altered]


def test_smaller_uneven_resample_and_large_surface_exports_are_visible(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from diffeoforge.desktop import reference_validation_dialog as ui

    pf = collect_preflight(DEMO)
    first = replace(
        pf, template=replace(pf.template, points=10000, cells=20000),
        subjects=tuple(replace(s, cells=12000) for s in pf.subjects),
    )
    a, b = tmp_path / "uneven.vtk", tmp_path / "small.vtk"
    inputs = replace(pf.inputs, subjects=(a, b))
    runs = [SimpleNamespace(status="pending", config_path=tmp_path / f"{i}.yaml")
            for i in range(2)]
    snapshot = SimpleNamespace(study_directory=tmp_path, runs=runs)
    monkeypatch.setattr(ui, "collect_preflight", lambda path: first)
    monkeypatch.setattr(ui, "load_config", lambda path: deepcopy(pf.config))
    monkeypatch.setattr(ui, "validate_input_paths", lambda config, path: inputs)
    monkeypatch.setattr(ui, "inspect_vtk", lambda path: replace(
        pf.subjects[0], path=str(path), cells=9000 if path == a else 1000,
    ))
    # More than ten copies of each input fit, but the time series does not.
    free = first.total_input_bytes * 21
    monkeypatch.setattr(ui.shutil, "disk_usage", lambda path: SimpleNamespace(free=free))
    dialog = ui.ReferenceValidationDialog
    text = dialog._preflight_text(
        dialog, snapshot, mode="training", cancelled=threading.Event(),
    )
    assert "Uneven mesh sizes" in text and "uneven.vtk" in text
    assert "may exceed the free disk space" in text


def test_live_warning_on_unlimited_run_is_advisory_and_clears(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.reference_worker_protocol import DesktopReferenceWorkerEvent
    from diffeoforge.desktop.widgets import DiffeoForgeWindow

    app = QApplication.instance() or QApplication(["early-cost-check"])
    window = DiffeoForgeWindow()
    window._reference_cancel_pending = False
    try:
        for i, elapsed in enumerate((40, 130, 220)):
            window._reference_atlas_event(DesktopReferenceWorkerEvent(
                request_id="timing", sequence=i+1, kind="progress",
                payload={
                    "iteration": i, "maximum_iterations": None, "log_likelihood": -5.0+i,
                    "attachment": -4.+i, "regularity": -1., "elapsed_seconds": elapsed,
                    "seconds_per_iteration": None, "eta_to_iteration_cap_seconds": None,
                    "estimate_status": "no_iteration_limit",
                },
            ))
        assert "90.0 s/step" in window.run_cost_notice.text()
        assert "first 2 steps" in window.run_cost_notice.text()
        assert not window.run_cost_notice.isHidden()
        assert "no iteration limit" in window.run_optimizer_label.text()
        assert not window._reference_cancel_pending
        window._reset_stopping_progress()
        assert window.run_cost_notice.isHidden() and not window.run_cost_notice.text()
    finally:
        window.close()
        app.processEvents()
