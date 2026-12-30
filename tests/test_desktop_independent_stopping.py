"""English joint rules and measurements remain explicit across the desktop handoff."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QComboBox

from diffeoforge.desktop.atlas_continuation_dialog import AtlasContinuationDialog
from diffeoforge.desktop.atlas_review_controls import AtlasStopFields
from diffeoforge.desktop.atlas_stop_text import criteria_summary
from diffeoforge.desktop.reference_prelaunch import (
    DesktopReferenceLaunchRequest,
    DesktopReferencePrelaunchError,
)
from diffeoforge.desktop.reference_worker_protocol import (
    DesktopReferenceWorkerEvent,
    DesktopReferenceWorkerProtocolError,
)
from diffeoforge.reference_atlas_stop import (
    DEFORMETRICA_CONVERGENCE,
    GRADIENT_CONVERGENCE,
    INDEPENDENT_MODES,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    OPTIMIZER_CONVERGENCE,
    independent_policy,
    stop_policy,
)
from diffeoforge.reference_quality_continuation import QualityContinuation


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication(["independent-stopping"])


def test_joint_review_preserves_values_when_switching_rule_and_hides_irrelevant_fields(app):
    choice = QComboBox()
    fields = AtlasStopFields(choice)
    review = SimpleNamespace(
        atlas_independent=True, atlas_stop_mode=DEFORMETRICA_CONVERGENCE,
        atlas_joint_tolerance=1e-6,
    )
    fields.configure(review)
    fields.set_limit(3000)
    fields.sync()
    assert [fields.kind.itemText(i) for i in range(fields.kind.count())] == [
        "Deformetrica convergence", "Gradient convergence",
        "Morphospace stability (Recommended)", "Fixed iteration limit",
    ]
    assert choice.currentData() == DEFORMETRICA_CONVERGENCE
    assert fields.joint_tolerance() == 1e-6
    assert fields.tolerance.itemText(0) == "10⁻⁴ · Deformetrica 4.3 default"
    assert fields.tolerance.currentText() == "10⁻⁶ · Stricter tolerance"
    assert not fields.tolerance.isHidden() and fields.gradient.isHidden()
    fields.tolerance.setCurrentIndex(0)
    assert fields.joint_tolerance() == 1e-4
    fields.kind.setCurrentIndex(fields.kind.findData(GRADIENT_CONVERGENCE))
    assert fields.tolerance.isHidden() and not fields.gradient.isHidden()
    assert fields.joint_tolerance() == 1e-6
    for bad in ("", "nan", "-1", "inf", "0"):
        fields.gradient.setText(bad)
        assert not fields.valid()
    fields.gradient.setText("2.7e-12")
    assert fields.valid() and fields.joint_tolerance() == 2.7e-12
    fields.kind.setCurrentIndex(fields.kind.findData(MORPHOSPACE_STABILITY))
    assert all(not label.isHidden() for label in fields.quality_values)
    assert fields.tolerance.isHidden() and fields.gradient.isHidden()
    assert fields.unlimited.isChecked()
    assert fields.limit_value.isHidden() and choice.currentData().endswith("_unlimited")
    fields.kind.setCurrentIndex(fields.kind.findData(ITERATION_TARGET))
    assert all(label.isHidden() for label in fields.quality_values)
    assert not fields.limit_value.isHidden() and fields.limit_value.text() == "3,000"
    assert fields.unlimited.isHidden() and fields.joint_tolerance() is None
    fields.kind.setCurrentIndex(fields.kind.findData(GRADIENT_CONVERGENCE))
    assert fields.joint_tolerance() == 2.7e-12
    fields.kind.setCurrentIndex(fields.kind.findData(DEFORMETRICA_CONVERGENCE))
    assert fields.joint_tolerance() == 1e-4
    fields.kind.setCurrentIndex(fields.kind.findData(MORPHOSPACE_STABILITY))
    assert fields.unlimited.isChecked()
    fields.unlimited.setChecked(False)
    fields.kind.setCurrentIndex(fields.kind.findData(GRADIENT_CONVERGENCE))
    fields.kind.setCurrentIndex(fields.kind.findData(MORPHOSPACE_STABILITY))
    assert not fields.unlimited.isChecked()
    assert choice.currentData() == MORPHOSPACE_STABILITY
    assert not fields.limit_value.isHidden() and fields.limit_value.text() == "3,000"
    fields.close()


def test_exhausted_checkpoint_warns_that_repeating_the_search_may_fail(app):
    source = SimpleNamespace(
        checkpoint_iteration=1, source_reason="line_search_exhausted", source_tolerance=1e-4,
        source_mode=MORPHOSPACE_STABILITY, source_maximum_iterations=500,
    )
    dialog = AtlasContinuationDialog(
        source, source_policy=independent_policy(MORPHOSPACE_STABILITY),
    )
    warning = dialog.layout().itemAt(0).widget()
    assert warning.objectName() == "statusWarning"
    assert "morphospace stability unconfirmed" in warning.text()
    assert "repeat the failed search" in warning.text()
    assert "before v303, start a new atlas" in warning.text()
    dialog.close()


@pytest.mark.parametrize("old_mode", (*INDEPENDENT_MODES, OPTIMIZER_CONVERGENCE))
def test_continuation_binds_each_successor_rule_and_absolute_budget(app, old_mode):
    historical = old_mode == OPTIMIZER_CONVERGENCE
    policy = stop_policy(old_mode) if historical else independent_policy(
        old_mode, unlimited_iterations=False,
    )
    source = SimpleNamespace(
        checkpoint_iteration=1600, source_reason="iteration_limit", source_tolerance=1e-4,
        source_mode=old_mode, source_maximum_iterations=1600,
    )
    dialog = AtlasContinuationDialog(source, source_policy=policy)
    assert dialog.rule.currentData() == (GRADIENT_CONVERGENCE if historical else old_mode)
    if historical:
        assert dialog.options()["joint_policy"]["tolerance"] == 1e-4
        assert "unknown" in dialog.detail.text()
    else:
        assert dialog.options() == {"iteration_limit": 1900, "joint_policy": policy}
    dialog.limit.setText("1600")
    assert not dialog.review.isEnabled()
    dialog.limit.setText("2123")
    for mode in INDEPENDENT_MODES:
        dialog.rule.setCurrentIndex(dialog.rule.findData(mode))
        assert dialog.review.isEnabled()
        assert dialog.tolerance.isHidden() == (mode != GRADIENT_CONVERGENCE)
        assert dialog.deformetrica.isHidden() == (mode != DEFORMETRICA_CONVERGENCE)
        if mode == GRADIENT_CONVERGENCE:
            dialog.tolerance.setCurrentText("nan")
            assert not dialog.review.isEnabled()
            dialog.tolerance.setCurrentText("1e-6")
        if mode == DEFORMETRICA_CONVERGENCE:
            dialog.deformetrica.setCurrentIndex(1)
            assert "historical" in dialog.detail.text()
        if mode == MORPHOSPACE_STABILITY:
            assert dialog.unlimited.isChecked() == (old_mode != MORPHOSPACE_STABILITY)
            dialog.unlimited.setChecked(False)
        options = dialog.options()
        assert options["iteration_limit"] == 2123
        assert options["joint_policy"]["mode"] == mode
        if mode in (DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE):
            assert options["joint_policy"]["tolerance"] == 1e-6
        if mode == MORPHOSPACE_STABILITY:
            assert "unlimited_iterations" not in options["joint_policy"]
            dialog.unlimited.setChecked(True)
            assert dialog.options()["iteration_limit"] is None
            assert dialog.options()["joint_policy"]["unlimited_iterations"]
            assert dialog.limit.isHidden()
    dialog.close()


@pytest.mark.parametrize("policy", [
    independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=True),
    independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=False),
    independent_policy(GRADIENT_CONVERGENCE, tolerance=7.1e-9, monitor=False),
    independent_policy(DEFORMETRICA_CONVERGENCE, tolerance=1e-6),
])
def test_continuation_keeps_saved_settings_until_explicit_change(app, policy):
    maximum = None if policy.get("unlimited_iterations") else 3000
    source = SimpleNamespace(
        checkpoint_iteration=925, source_tolerance=1e-4, source_mode=policy["mode"],
        source_reason=("morphospace_stable" if policy["mode"] == MORPHOSPACE_STABILITY
                       else "native_tolerance"),
        source_maximum_iterations=maximum,
    )
    dialog = AtlasContinuationDialog(source, source_policy=policy)
    assert dialog.options() == {"iteration_limit": maximum, "joint_policy": policy}
    dialog.rule.setCurrentIndex(dialog.rule.findData(MORPHOSPACE_STABILITY))
    assert dialog.rule.currentText() == "Morphospace stability (Recommended)"
    assert "pairwise shape distances" in dialog.detail.text()
    if policy["mode"] != MORPHOSPACE_STABILITY:
        assert dialog.options() == {
            "iteration_limit": None,
            "joint_policy": independent_policy(MORPHOSPACE_STABILITY, monitor=policy["monitor"]),
        }
    else:
        assert dialog.unlimited.isChecked() == (maximum is None)
    dialog.unlimited.setChecked(False)
    dialog.limit.setText("2250")
    dialog.rule.setCurrentIndex(dialog.rule.findData(ITERATION_TARGET))
    assert dialog.options()["iteration_limit"] == 2250
    assert dialog.unlimited.isHidden()
    dialog.rule.setCurrentIndex(dialog.rule.findData(MORPHOSPACE_STABILITY))
    assert not dialog.unlimited.isChecked()
    assert dialog.options() == {
        "iteration_limit": 2250,
        "joint_policy": independent_policy(
            MORPHOSPACE_STABILITY, unlimited_iterations=False, monitor=policy["monitor"],
        ),
    }
    dialog.close()


@pytest.mark.parametrize("mode", INDEPENDENT_MODES)
def test_desktop_request_rechecks_mathematical_policy_including_origin_zero(tmp_path, mode):
    from test_desktop_reference_execution_worker import _request

    plan = QualityContinuation(
        mode, 0, 420, "native_tolerance", GRADIENT_CONVERGENCE, 100, 1e-6,
        "a" * 64, "b" * 64, independent_policy(mode, unlimited_iterations=False),
    )
    request = replace(
        _request(tmp_path), resume_source=tmp_path / "source", quality_continuation=plan,
    )
    serialized = request.as_dict()
    assert serialized["reference_launch_request_version"] == "0.8"
    assert DesktopReferenceLaunchRequest.from_dict(serialized) == request
    assert plan.resume_options() == {"iteration_limit": 420, "joint_policy": plan.policy}
    serialized["quality_continuation"]["joint_policy"]["mode"] = OPTIMIZER_CONVERGENCE
    with pytest.raises(DesktopReferencePrelaunchError):
        DesktopReferenceLaunchRequest.from_dict(serialized)


def _sample():
    return dict(
        iteration=1602, primary=DEFORMETRICA_CONVERGENCE, primary_id="deformetrica_1e-6",
        maximum_iterations=2000, tolerance=1e-6, joint_origin_iteration=0,
        relative_change=None, gradient_measure=3.0e-5,
        tracking={"deformetrica_1e-4": 0, "deformetrica_1e-6": 0,
                  "gradient_1e-6": 0, "gradient_3e-05": 1600, "morphospace_stability": 0},
        hits={"deformetrica_1e-4": 917, "gradient_3e-05": 1602},
    )


def test_progress_observed_hits_and_undefined_change_never_impersonate_a_primary_stop(app):
    from diffeoforge.desktop.widgets import DiffeoForgeWindow

    window = DiffeoForgeWindow()
    sample = _sample()

    def show():
        event = DesktopReferenceWorkerEvent("ui", 3, "stopping_progress", sample)
        window._reference_atlas_event(event)
        return window.run_stop_rule_label.text()

    assert "Relative objective change undefined · target < 1e-06" in show()
    disclosure = window.run_criteria
    assert not disclosure.isHidden() and disclosure.panel.isHidden()
    disclosure.toggle_button.click()
    assert not disclosure.panel.isHidden()
    summary = disclosure.content_widget.text()
    assert "Deformetrica 10⁻⁴   Iteration 917" in summary
    assert "Observed at iteration 1,602 · unknown before 1,600" in summary
    assert "Morphospace stability   In progress" in summary
    sample.update(primary=GRADIENT_CONVERGENCE, primary_id="gradient_1e-6")
    assert "Scaled gradient 3e-05 · target ≤ 1e-06" in show()
    assert not disclosure.panel.isHidden()
    sample.update(primary=ITERATION_TARGET, primary_id="iteration_target_2000", tolerance=None)
    sample["tracking"]["iteration_target_2000"] = 1600
    assert "1,602 of 2,000 accepted iterations · 398 left" == show()
    window._clear_engine_project_state()
    assert disclosure.isHidden() and not disclosure.content_widget.text()
    window.close()
    sample["evaluated"] = ["deformetrica_1e-6"]
    text = criteria_summary(sample, completed=True)
    assert "Deformetrica 10⁻⁶   Not reached" in text
    assert "Morphospace stability   Not evaluable" in text


def test_worker_ledger_rejects_rewrites_regressions_and_impossible_live_hits():
    from test_desktop_reference_worker_protocol import REQUEST_ID, _ledger_with_phases

    ledger = _ledger_with_phases("verify_request", "preflight", "prepare", "execute")
    sample = _sample()
    ledger.accept(DesktopReferenceWorkerEvent(REQUEST_ID, 5, "stopping_progress", sample))
    for changed in (
        {"iteration": 1601}, {"iteration": 1603, "hits": {"deformetrica_1e-4": 917}},
        {"iteration": 1603, "hits": {"gradient_3e-05": 1599}},
        {"iteration": 1603, "hits": {"gradient_3e-05": 1604}},
        {"iteration": 1603, "relative_change": float("inf")},
    ):
        with pytest.raises(DesktopReferenceWorkerProtocolError):
            ledger.accept(DesktopReferenceWorkerEvent(
                REQUEST_ID, 6, "stopping_progress", {**sample, **changed},
            ))


def test_exact_stationarity_has_no_convergence_claim_or_continuation(tmp_path, monkeypatch):
    from diffeoforge.desktop import convergence_advice

    evidence = {
        "terminal": {"reason": "exact_stationarity", "export": "complete"},
        "policy": independent_policy(ITERATION_TARGET), "observations": [],
    }
    monkeypatch.setattr(convergence_advice, "run_advice", lambda *_: (300, "Previous"))
    monkeypatch.setattr(convergence_advice, "read_morphospace_stability", lambda _: evidence)
    maximum, text, plan = convergence_advice._review_advice(tmp_path)
    assert maximum is None and plan is None
    assert "Gradient is zero" in text and "selected criterion unmet" in text
    assert "No further optimization" in text and "convergence" not in text


def test_stability_cap_displays_unmet_primary_even_when_gradient_hit(tmp_path, monkeypatch):
    from diffeoforge.desktop import reference_result_review as result

    policy = independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=False)
    report = SimpleNamespace(
        manifest={"effective_config": {"project": {"atlas_stop": policy}}}, max_iterations=300,
    )
    terminal = {"iteration": 300, "reason": "iteration_limit", "checkpoint_sha256": "a" * 64}
    evidence = {"terminal": terminal, "observations": []}
    register = {
        "terminal": dict(terminal), "joint_origin_iteration": 0, "policy": policy,
        "tracking": {"gradient_1e-6": 0, MORPHOSPACE_STABILITY: 0},
        "hits": {"gradient_1e-6": 247}, "evaluated": ["gradient_1e-6"],
    }
    monkeypatch.setattr(result, "read_morphospace_stability", lambda *a, **k: evidence)
    monkeypatch.setattr(result, "read_stopping_report", lambda _: register)
    review = result._atlas_stop_review(tmp_path, report)
    assert review.label == "Iteration limit reached · stability criterion unmet"
    assert "Gradient 10⁻⁶   Iteration 247" in review.criteria
    assert "Morphospace stability   Not evaluable" in review.criteria


@pytest.mark.parametrize("qc_only", [True, False])
def test_unmonitored_archive_never_implies_unrecorded_first_hits(tmp_path, qc_only):
    from test_reference_pca import _completed_reference_run

    from diffeoforge.desktop.reference_result_review import review_reference_result

    run = _completed_reference_run(tmp_path)
    review = review_reference_result(run, qc_only=qc_only)
    assert review.optimizer_termination_reason == "tolerance_threshold"
    assert [row.value for row in review.optimization if row.label == "First hits"] == ["Unknown"]
    assert review.stopping_criteria is None
    assert not (run / "output" / "Stopping criteria summary.csv").exists()


def test_verified_report_displays_metric_and_rejects_foreign_terminal(tmp_path, monkeypatch):
    from diffeoforge.desktop import reference_result_review as result

    policy = independent_policy(DEFORMETRICA_CONVERGENCE, tolerance=1e-6)
    report = SimpleNamespace(
        manifest={"effective_config": {"project": {"atlas_stop": policy}}}, max_iterations=2000,
    )
    terminal = {"iteration": 1602, "reason": "native_tolerance", "checkpoint_sha256": "a" * 64}
    evidence = {"terminal": terminal, "observations": []}
    data = _sample()
    data["hits"]["deformetrica_1e-6"] = 1602
    data.update(terminal=dict(terminal), policy=policy, evaluated=list(data["hits"]),
                latest={"iteration": 1602, "relative_change": 9.999999999999997e-7})
    monkeypatch.setattr(result, "read_morphospace_stability", lambda *a, **k: evidence)
    monkeypatch.setattr(result, "read_stopping_report", lambda _: data)
    review = result._atlas_stop_review(tmp_path, report)
    assert review.label == "Deformetrica convergence criterion met"
    assert "9.999999999999997e-07" in review.items[-1].value
    assert "Deformetrica 10⁻⁶   Iteration 1,602" in review.criteria
    data["terminal"]["reason"] = "line_search_exhausted"
    with pytest.raises(result.ModernResultReviewError, match="could not be verified"):
        result._atlas_stop_review(tmp_path, report)
