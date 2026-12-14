"""A stopped comparison may offer a different protocol, never restore its optimizer."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_adaptive_desktop_flow import bounded, retained_reference
from test_guided_suitable_dialog import panel as panel

from diffeoforge import guided_strategy
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import pilot_failed_comparison as replacement
from diffeoforge import reference_calibration_study as study
from diffeoforge.mesh import sha256_file


@pytest.fixture
def failed(panel, monkeypatch):
    root = panel.snapshot.study_directory
    identifier = panel.candidate.candidate_id
    ref = retained_reference(root)
    marks = [dict(purpose="fixed"), dict(purpose="problem")]
    plan = dict(purpose="cp_probe", iterations=40)
    mark = dict(plan=plan, contract=dict(probe_profile=policy.WIDE_PROBES))
    panel.snapshot.attachment_comparison["guided"] = panel.info
    panel.info.update(strategy=dict(adaptive_fit=mark), history=[dict(outcome="earlier")])
    panel.candidate.status = "failed"
    panel.candidate.metrics = None
    panel.candidate.error = "Nonfinite objective"
    panel.snapshot.visual_reviews.clear()
    state = SimpleNamespace(
        head="3" * 64, contract=dict(marks_sha256=policy.digest(marks)),
        active=dict(plan=deepcopy(plan), binding=dict(stage="comparison")),
        held=40, baseline=dict(preparation_sha256="4" * 64),
    )
    source = root / "source"
    source.mkdir()
    for folder in (root, source):
        (folder / study.STUDY_MANIFEST).write_text("{}")
    original = dict(
        target=ref["target"], methods=[ref["method"]], values=ref["values"],
        seed_reference=ref, strategy=dict(baseline=ref, anchor=ref, previous={}),
        approved=[], goal="regional", feedback=dict(regions=marks),
        source_directory=str(source), source_manifest_sha256=sha256_file(source / "study.json"),
    )
    evidence = dict(reference=ref, marks=deepcopy(marks), regions_cleared=False,
                    failure=dict(reason="nonfinite_or_invalid_objective"))
    monkeypatch.setattr(adaptive, "_context", lambda _: (None, state, original))
    monkeypatch.setattr(adaptive, "_child_binding", lambda *_: dict(stage="comparison"))
    monkeypatch.setattr(adaptive, "finished_reference", lambda _: ref)
    monkeypatch.setattr(replacement, "resolve", lambda *_: (None, evidence))
    monkeypatch.setattr(replacement.guided, "record", lambda _: panel.info)
    monkeypatch.setattr(study, "load_reference_calibration_study",
                        lambda directory: panel.snapshot if directory == root else source)
    panel.candidate_id = identifier
    panel.original = original
    panel.evidence = evidence
    panel.state = state
    panel.mark = mark
    panel.offer = replacement.preview(panel.snapshot, identifier)
    assert panel.offer["profile"] == policy.ITERATIVE_PROBES
    return panel


@pytest.mark.parametrize("seconds", [None, 3600])
def test_new_action_uses_seed_and_marks_without_dispatching(failed, monkeypatch, seconds):
    from diffeoforge import guided_feedback

    before = deepcopy(failed.original)
    captured, journal = [], []
    root = failed.snapshot.study_directory
    monkeypatch.setattr(guided_feedback, "require_starting_fit_choice", lambda *_a, **_kw: None)
    monkeypatch.setattr(study, "_append_event", lambda *args: journal.append(args))
    def prepare(args, *, wall_seconds=None):
        assert wall_seconds == seconds
        captured.append(args)
        return SimpleNamespace(study_directory=root)

    monkeypatch.setattr(adaptive, "prepare", prepare)
    guided_strategy.transition(failed.snapshot, replacement.ACTION, failed.candidate_id,
                               goal=dict(failed.offer, **({"wall_seconds": seconds}
                                                         if seconds else {})))
    assert len(captured) == len(journal) == 1
    plan = captured[0]
    assert plan["previous"] is failed.snapshot
    assert plan["spent"] == failed.info["screen_trials_spent"]
    assert plan["strategy"]["baseline"] == before["seed_reference"]
    assert plan["feedback"]["regions"] == failed.evidence["marks"]
    assert plan["history"][-1]["comparison_replacement"] == failed.offer
    assert not journal[0][2]["optimizer_started"]
    assert not journal[0][2]["anatomical_approval_created"]
    assert failed.original == before and failed.state.held == 40


@pytest.mark.parametrize("change", ["stable", "stale", "phase", "held", "field", "marks",
                                    "binding", "successor", "failure", "candidate", "seal"])
def test_changed_or_unverified_legacy_state_cannot_prepare(failed, change):
    if change == "stable":
        failed.mark["contract"]["probe_profile"] = policy.STABLE_PROBES
    elif change == "stale":
        failed.state.head = "5" * 64
    elif change == "phase":
        failed.state.active["plan"]["purpose"] = "motion_probe"
    elif change == "held":
        failed.state.held = 0
    elif change == "field":
        failed.evidence["reference"] = {}
    elif change == "marks":
        failed.evidence["marks"].reverse()
    elif change == "binding":
        failed.state.active["binding"] = {}
    elif change == "successor":
        (failed.snapshot.study_directory / "fit-search-latest.json").write_text("{}")
    elif change == "failure":
        failed.evidence["failure"]["reason"] = "inconsistent_FG_for_identical_parameters"
    elif change == "candidate":
        failed.candidate.status = "completed"
    else:
        failed.evidence["failure"]["result_sha256"] = "6" * 64
    assert replacement.preview(failed.snapshot, failed.candidate_id) != failed.offer
    with pytest.raises(ValueError, match="changed"):
        replacement.plan(failed.snapshot, failed.candidate_id, failed.offer)


@pytest.mark.parametrize("alternative", [False, True])
def test_qt_prepare_is_explicit_only_and_unchanged_review_stays_available(failed, alternative):
    from PySide6.QtWidgets import QComboBox, QLabel

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    identifier, window = failed.candidate_id, failed.window
    ref = failed.evidence["reference"]
    action = bounded(closed=True, recommendation=ref)
    action.update(held=40, purpose="cp_probe", retained_label="Test 2")
    proposals = ({"goal:density": dict(title="Control comparison", available=True,
                                      reason="Change spacing")} if alternative else {})
    failed.guidance.update(
        bounded_adaptive=action, feedback={}, proposals={}, replacement_comparison=failed.offer,
        guard_failures={identifier: dict(message="Nonfinite objective", verified=True)},
        failed_parents={identifier: dict(reference=ref, available=True, parent_label="Test 2",
                                         area_labels=["A", "B"])},
        failed_proposals={identifier: proposals},
    )
    window.layout().addWidget(window.start_button)
    window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(window))
    failed.render()
    assert not failed.invoked and not window.start_button.isVisible()
    assert any(label.text() == "Varifold · Additional control points"
               for label in window.content.findChildren(QLabel))
    assert "40 reserved" in window.findChild(QLabel, "adaptiveEffort").text()
    assert "narrower kernel was not tested" in window.findChild(QLabel, "adaptiveResult").text()
    assert "Test 2 with areas A, B" in window.findChild(QLabel, "replacementPlan").text()
    assert window.review_next_button.isVisible()
    assert window.review_next_button.objectName() != "primary"
    assert window._guided_review_target["reference"] == ref
    if alternative:
        selector = window.findChild(QComboBox, "retainedAdjustment-" + identifier)
        selector.setCurrentIndex(1)
        assert window._guided_footer_action[1] == "adaptive_recover_from_retained"
        assert window.findChild(QLabel, "replacementPlan").isHidden()
        selector.setCurrentIndex(0)
    assert window.next_step_button.text() == "Prepare new adaptive correction · Test 2"
    assert window.next_step_button.isVisible() and window.next_step_button.objectName() == "primary"
    window._worker = object()
    window.next_step_button.click()
    window._worker = None
    assert not failed.invoked
    window.next_step_button.click()
    assert failed.invoked == [((), dict(adaptive=False,
        guided_action=("adaptive_replace_failed_comparison", identifier, failed.offer)))]
    assert failed.snapshot.visual_reviews == {}
