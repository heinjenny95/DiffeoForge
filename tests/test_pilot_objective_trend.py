"""The Stage 4 hint uses the chosen fit's log, including before any continuation."""

import json
from types import SimpleNamespace

import pytest

from diffeoforge.desktop.pilot_view_preparation import _objective_trends
from diffeoforge.desktop.reference_calibration_presentation import ObjectiveTrend
from diffeoforge.runs import _convergence_hashes, parse_convergence


def _fit(run, values):
    logs = run / "logs"
    logs.mkdir(parents=True)
    (run / "manifest.json").write_text("{}")
    log = logs / "deformetrica.log"
    log.write_text("".join(
        f"------------------------------------- Iteration: {i} -----------------------\n"
        f">> Log-likelihood = {value:.3E} [ attachment = -4.000E+00 ; regularity = -3.000E+00 ]\n"
        for i, value in values
    ))
    count = parse_convergence(log, logs / "convergence.csv")
    assert count == len(values)
    result = dict(status="completed", run_id=run.name, result_version="0.2",
                  convergence_rows=count, convergence_sha256=_convergence_hashes(run))
    (run / "result.json").write_text(json.dumps(result))
    return SimpleNamespace(
        candidate_id=run.name, run_directory=run, status="completed",
        metrics=dict(final_iteration=values[-1][0], optimizer_stop_signal="maximum_iterations",
                     converged=False),
    )


def test_different_logs_for_first_limit_and_continuation(tmp_path):
    a = _fit(tmp_path / "original", [(0, -180), (100, -85), (119, -81.6), (120, -81.5)])
    b = _fit(tmp_path / "continued", [(120, -81.5), (400, -55), (420, -54.9)])
    b.metrics["pilot_continuation"] = {"initial_iteration": 120}
    trends = _objective_trends(SimpleNamespace(candidates=[a, b]))
    assert trends["original"] == ObjectiveTrend(100, 120, -85, -81.5)
    assert trends["original"].emphasize_continuation
    assert trends["continued"] == ObjectiveTrend(400, 420, -55, -54.9)
    assert not trends["continued"].emphasize_continuation


@pytest.mark.parametrize("reason", [
    "short", "missing endpoint", "new grid", "wrong result", "changed CSV", "changed log",
    "converged", "old segment", "legacy", "sparse", "different stop",
])
def test_unusable_log_cannot_trigger_advice(tmp_path, reason):
    run = tmp_path / "saved"
    rows = [(0, -20.0), (40, -15.0), (60, -12.0)]
    if reason == "sparse":
        rows.pop(1)
    if reason == "short":
        rows = [(0, -20.0), (10, -15.0)]
    fit = _fit(run, rows)
    if reason == "missing endpoint":
        fit.metrics["final_iteration"] += 1
    elif reason == "new grid":
        fit.metrics["metric_version"] = "fixed-state-resolution-adoption-v1"
    elif reason == "converged":
        fit.metrics["converged"] = True
    elif reason == "different stop":
        fit.metrics["optimizer_stop_signal"] = "unknown"
    elif reason == "old segment":
        fit.metrics["pilot_continuation"] = {"initial_iteration": 50}
    elif reason in ("wrong result", "legacy"):
        path = run / "result.json"
        data = json.loads(path.read_text())
        if reason == "legacy":
            data.pop("convergence_sha256")
            data["result_version"] = "0.1"
        else:
            data["run_id"] = "different"
        path.write_text(json.dumps(data))
    elif reason in ("changed CSV", "changed log"):
        path = run / "logs" / ("convergence.csv" if reason == "changed CSV" else "deformetrica.log")
        path.write_text(path.read_text() + "\n")
    assert _objective_trends(SimpleNamespace(candidates=[fit])) == {}


@pytest.mark.parametrize(("before", "after", "text", "emphasis"), [
    (-10, -10, "unchanged at log precision", False),
    (-10, -11, "10.00% decline", False),
    (-10, -9.98, "0.20% improvement", False),
    (-100, -99.001, "<1.00% improvement", False),
    (-100, -99, "1.00% improvement", True),
    (0, 1, "relative change unavailable", False),
    (10, 11, "10.00% improvement", True),
])
def test_signed_gain_and_display_rounding(before, after, text, emphasis):
    trend = ObjectiveTrend(10, 30, before, after)
    assert text in trend.summary()
    assert trend.emphasize_continuation is emphasis
    assert ("still improving" in trend.guidance()) is emphasis
