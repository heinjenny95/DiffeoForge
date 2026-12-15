"""Cross-form evidence only. No private data, native fitting or new approvals."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_guided_pilot import approve, origin, run_batch
from test_reference_attachment_comparison import _detail

from diffeoforge import pilot_cohort_comparison as cohort
from diffeoforge import reference_guided_pilot as guided

FORMS = ("a.vtk", "b.vtk")
CURRENT = cohort.Setting("current", 0.1, 0.2, 0.03, 0.2, 200, "grid", "template",
                          37, True, "float64", 1e-6, 120, "fresh", "solver")
VARIFOLD = replace(CURRENT, method="varifold")


def case(setting, form, distance, *, local=None, issues=()):
    intervals = {
        "p95": (distance, distance),
        "p99": (2 * distance, 2 * distance),
        "regional_tail": (4 * distance, 4 * distance),
        "0:1": (local or distance, local or distance),
    }
    return cohort.Observation(setting, form, intervals, issues)


def paired():
    return [case(CURRENT, FORMS[0], 0.01), case(CURRENT, FORMS[1], 0.015),
            case(VARIFOLD, FORMS[0], 0.02), case(VARIFOLD, FORMS[1], 0.025)]


def test_preference_requires_paired_coverage_without_a_single_local_loss():
    rows = paired()
    comparison = cohort.compare(FORMS, rows)
    assert comparison["winner"] == CURRENT
    assert comparison["rows"][0]["worst"] == FORMS[1]
    assert cohort.contrast(FORMS, *comparison["rows"])["setting"] == CURRENT
    for regression in (case(CURRENT, FORMS[1], 0.03), case(CURRENT, FORMS[1], 0.01, local=0.03)):
        result = cohort.compare(FORMS, [*rows, regression])
        assert result["winner"] is None
        assert cohort.contrast(FORMS, *result["rows"])["status"] == "tradeoff"
    assert cohort.compare(FORMS, [rows[0], rows[2]]) is None
    single = cohort.compare(FORMS, rows[:2])
    assert single["status"] == "single" and single["winner"] is None


def test_unpaired_or_incomplete_attempts_never_create_a_winner():
    rows = paired()
    order = (*FORMS, "missing.vtk")
    result = cohort.compare(order, rows)
    assert result["winner"] is None
    assert result["rows"][0]["missing"] == ("missing.vtk",)
    pair = cohort.contrast(order, *result["rows"])
    assert pair["status"] == "partial" and pair["paired"] == 2
    failed = replace(rows[-1], intervals={}, issues=("no complete result",))
    newer = cohort.compare(FORMS, [*rows, failed])
    assert newer["winner"] is None
    assert newer["rows"][1]["missing"] == (FORMS[1],)
    assert cohort.contrast(FORMS, *newer["rows"])["status"] == "insufficient"
    flagged = cohort.compare(FORMS, [*rows, replace(rows[-1], issues=("provisional",))])
    assert flagged["status"] == "review" and flagged["winner"] is None


@pytest.mark.parametrize("difference", [
    {"template": "other"}, {"iterations": 124}, {"protocol": "other"}, {"start": "learned"},
    {"timepoints": 39}, {"rk2": False}, {"precision": "float32"},
    {"tolerance": 1e-4},
])
def test_unmatched_starts_and_effort_remain_descriptive(difference):
    variants = [replace(row, setting=replace(VARIFOLD, **difference)) for row in paired()[2:]]
    comparison = cohort.compare(FORMS, [*paired()[:2], *variants])
    assert comparison["status"] == "unmatched" and comparison["winner"] is None
    assert cohort.contrast(FORMS, *comparison["rows"])["status"] == "unmatched"


def test_identical_control_count_is_not_the_same_grid():
    rows = paired()
    rows[1] = replace(rows[1], setting=replace(CURRENT, grid="other"))
    result = cohort.compare(FORMS, rows)
    assert len(result["rows"]) == 3 and result["winner"] is None
    assert result["rows"][0]["missing"] == (FORMS[1],)


def test_omitting_a_failed_third_form_must_not_favor_the_failed_setting():
    from diffeoforge.desktop.pilot_cohort_comparison import _advice, _distance

    third = "third.vtk"
    order = (*FORMS, third)
    attempt = case(CURRENT, third, 0.001)
    failed = replace(attempt, intervals={}, issues=("no complete result",))
    summary = cohort.compare(order, [*paired(), attempt, failed])
    assert summary["winner"] is None
    pair = cohort.contrast(order, *summary["rows"])
    assert pair["status"] == "review" and "setting" not in pair
    assert third in _advice(order, summary["rows"], [0, 1])
    assert "Latest of 2 trials" in _distance(summary["rows"][0], third)
    assert third in summary["rows"][0]["missing"]
    rejected = replace(attempt, issues=("needs improvement",))
    summary = cohort.compare(order, [*paired(), rejected])
    assert cohort.contrast(order, *summary["rows"])["status"] == "review"


def test_do_not_count_aliases_or_rows_outside_the_cohort_as_extra_evidence():
    assert cohort.compare((*FORMS, FORMS[0]), paired()) is None
    assert cohort.compare(FORMS, [*paired(), case(CURRENT, "extra.vtk", 1)]) is None


def test_initial_pair_maximizes_matched_coverage_instead_of_showing_unrelated_trials():
    rows = paired()
    extra = replace(CURRENT, start="saved")
    order = (*FORMS, "third.vtk")
    summary = cohort.compare(order, [*(case(extra, name, 0.001) for name in order), *rows])
    assert summary["initial_indices"] == (1, 2)
    assert summary["winner"] is None
    valid = replace(CURRENT, controls=400, grid="other")
    winner = cohort.compare(FORMS, [*rows, *(case(valid, name, 0.001) for name in FORMS)])
    assert winner["winner"] == valid
    assert winner["initial_indices"] == (2, 0)


def test_full_coverage_does_not_need_an_exhaustive_pair_search(monkeypatch):
    settings = [replace(CURRENT, noise=0.01 * i) for i in range(1, 101)]
    calls = []
    aligned = cohort._aligned

    def counted(left, right):
        calls.append((left.setting, right.setting))
        return aligned(left, right)

    monkeypatch.setattr(cohort, "_aligned", counted)
    summary = cohort.compare(FORMS, [
        case(setting, form, 0.01) for setting in settings for form in FORMS
    ])
    assert summary["initial_indices"] == (0, 1)
    assert len(calls) <= len(FORMS) * (len(settings) + 1)


def test_tradeoff_names_the_conflicting_forms_instead_of_the_largest_absolute_error():
    from diffeoforge.desktop.pilot_cohort_comparison import _advice

    order = (*FORMS, "large.vtk")
    rows = paired()
    rows[1] = case(CURRENT, FORMS[1], 0.015, local=0.045)
    summary = cohort.compare(order, [*rows, case(CURRENT, order[2], 0.09),
                                     case(VARIFOLD, order[2], 0.09)])
    for row in summary["rows"]:
        assert row["worst"] == order[2]
    pair = cohort.contrast(order, *summary["rows"])
    assert pair["status"] == "tradeoff"
    assert pair["differences"][1]["specimen"] == FORMS[1]
    assert pair["differences"][1]["metric"] == "0:1"
    assert pair["differences"][1]["gap"] == pytest.approx(0.02)
    advice = _advice(order, summary["rows"], [0, 1])
    assert "one original region" in advice and FORMS[1] in advice and order[2] not in advice


def test_original_side_bins_and_sample_overlap_block_an_unjustified_preference():
    rows = paired()
    intervals = dict(rows[0].intervals, p95=(0.01, 0.021))
    result = cohort.compare(FORMS, [replace(rows[0], intervals=intervals), *rows[1:]])
    assert result["winner"] is None
    assert cohort.contrast(FORMS, *result["rows"])["status"] == "mixed"
    intervals.pop("0:1")
    result = cohort.compare(FORMS, [replace(rows[0], intervals=intervals), *rows[1:]])
    assert cohort.contrast(FORMS, *result["rows"])["status"] == "unmatched"


def _observed_trial():
    detail = _detail([FORMS[0]], 0.02)
    row = detail["subjects"][FORMS[0]]
    row["diagonal"] = 2
    for r in row["repeats"]:
        r["regions"] = {
            "0:1": {"tail": 0.03, "count": cohort.SAMPLES},
            "1:1": {"tail": 0.06, "count": cohort.SAMPLES},
        }
    sparse = row["repeats"][1]
    sparse["regions"]["0:1"]["count"] -= 1
    sparse["regions"]["0:2"] = {"tail": 0.08, "count": 1}
    sparse.update(p95=0.03, regional_tail=0.08)
    metrics = dict(attachment_comparison=detail, completed=True, subject_reconstruction_count=1,
                   maximum_iterations=120, optimizer_stop_signal="tolerance_threshold",
                   converged=True, invalid_face_count=0, fit_scope="full_targets")
    candidate = SimpleNamespace(candidate_id="trial", status="completed", metrics=metrics)
    snapshot = SimpleNamespace(visual_reviews={})
    return row, snapshot, candidate


def test_normalized_ranges_review_and_quality_exclusions():
    row, snapshot, candidate = _observed_trial()

    def observe():
        return cohort._observe(snapshot, candidate, CURRENT, FORMS[0])

    assert observe().intervals["p95"] == (0.01, 0.015)
    assert observe().intervals["0:2"] == (0.04, 0.04)
    assert len(observe().issues) == 2
    snapshot.visual_reviews["trial"] = True
    row["ordinary_quality"] = {"passed": True}
    assert not observe().issues
    row["warnings"].append("shrinkage")
    assert observe().issues
    row["repeats"][1]["p95"] = float("nan")
    assert not observe().intervals


@pytest.mark.parametrize("difference", ["count", "repeat", "diagonal"])
def test_same_original_cell_names_are_insufficient_if_their_samples_change(difference):
    row, snapshot, candidate = _observed_trial()
    snapshot.visual_reviews["trial"] = True
    row["ordinary_quality"] = {"passed": True}
    left = cohort._observe(snapshot, candidate, CURRENT, FORMS[0])
    if difference == "repeat":
        row["repeats"].reverse()
    elif difference == "count":
        sparse = row["repeats"][1]["regions"]
        sparse["0:2"]["count"] += 1
        sparse["0:1"]["count"] -= 1
    else:
        row["diagonal"] *= 2
    right = cohort._observe(snapshot, candidate, VARIFOLD, FORMS[0])
    assert not left.issues and not right.issues
    assert left.intervals.keys() == right.intervals.keys()
    rows = paired()
    rows[0], rows[2] = left, right
    summary = cohort.compare(FORMS, rows)
    assert summary["winner"] is None
    pair = cohort.contrast(FORMS, *summary["rows"])
    assert pair["status"] == "unmatched" and pair["specimen"] == FORMS[0]


def test_missing_cells_invalid_counts_and_corrupt_distances_remain_ineligible():
    row, snapshot, candidate = _observed_trial()
    snapshot.visual_reviews["trial"] = True
    row["ordinary_quality"] = {"passed": True}
    first = row["repeats"][0]
    saved = {"diagonal": 2, "p95": 0.02, "p99": 0.04}
    candidate.metrics["original_surface_fit"] = {FORMS[0]: saved}
    assert cohort._observe(snapshot, candidate, CURRENT, FORMS[0]).issues
    saved["p95"] = 0.03
    assert not cohort._observe(snapshot, candidate, CURRENT, FORMS[0]).issues
    first["regions"]["0:1"]["count"] = 0
    assert cohort._observe(snapshot, candidate, CURRENT, FORMS[0]).issues
    first["regions"] = {}
    assert cohort._observe(snapshot, candidate, CURRENT, FORMS[0]).issues
    for invalid in (False, float("inf"), -1, first["p99"] + 1):
        first["p95"] = invalid
        assert not cohort._observe(snapshot, candidate, CURRENT, FORMS[0]).intervals


def test_prepared_view_reuses_verified_history_without_saving_a_decision(tmp_path, monkeypatch):
    from test_pilot_dead_end_journeys import dialog_for

    from diffeoforge import guided_strategy
    from diffeoforge import reference_calibration_study as study
    from diffeoforge.desktop.info_disclosure import InfoDisclosure
    from diffeoforge.desktop.pilot_view_preparation import prepare_pilot_view

    first = run_batch(guided.prepare(origin(tmp_path).study_directory), monkeypatch)
    assert cohort.prepare(first, [first]) is None
    first = approve(approve(first, "guided-current"), "guided-varifold")
    second = run_batch(guided.next_action(first.study_directory, "both_good"), monkeypatch)
    original = study._load_verified_calibration_study
    loads = []

    def counted(directory, **options):
        if options.get("_restore_reviews", True):
            loads.append(directory)
        return original(directory, **options)

    monkeypatch.setattr(study, "_load_verified_calibration_study", counted)
    app, dialog = dialog_for(second, monkeypatch)
    try:
        view = dialog._prepared_view
        assert any(w.title == "Compare settings across forms"
                   for w in dialog.content.findChildren(InfoDisclosure))
        assert loads.count(first.study_directory) == 1
    finally:
        dialog.close()
        app.processEvents()
    result = view.guidance["cohort_comparison"]
    assert len(result["rows"]) == 2 and result["winner"] is None
    for row in result["rows"]:
        assert len(row["results"]) == 2
        assert row["missing"] == result["order"][2:]
    assert not view.snapshot.visual_reviews
    assert not cohort._ordinary(replace(second, attachment_comparison=dict(
        second.attachment_comparison, regional_objective={"marker": True})))
    assert cohort.prepare(second, [first, second]) == result
    assert cohort.prepare(second, [second, first]) == result
    assert cohort.prepare(second, [first, second, first]) == result
    assert cohort.prepare(second, [first, second, replace(first)]) is None
    assert cohort.prepare(second, [first, replace(second)]) is None
    alias = replace(second.plan.selected_pilot_subjects[0],
                    sha256=first.plan.selected_pilot_subjects[0].sha256)
    duplicate = replace(second, plan=replace(second.plan, selected_pilot_subjects=(alias,)))
    duplicate_evidence = cohort.prepare(duplicate, [first, duplicate])
    assert all("duplicate source surface" in observation.issues
               for group in duplicate_evidence["rows"] for observation in group["results"].values())
    with monkeypatch.context() as mismatch:
        original_config = cohort.load_config

        def altered(path):
            config = original_config(path)
            if path == second.candidates[0].config_path:
                config["model"]["noise_std"] *= 2
            return config

        mismatch.setattr(cohort, "load_config", altered)
        assert cohort.prepare(second, [first, second]) is None
    with monkeypatch.context() as running:
        running.setattr(cohort, "prepare", lambda *_: pytest.fail("Read on running view"))
        active = prepare_pilot_view(second.study_directory, local_worker=True)
        assert "cohort_comparison" not in active.guidance
    with monkeypatch.context() as legacy:
        legacy.delitem(first.attachment_comparison, "source_manifest_sha256")
        assert cohort.prepare(second, [first, second]) is None
    with monkeypatch.context() as cancelled:
        def interrupt(_):
            raise InterruptedError

        cancelled.setattr(cohort, "load_config", interrupt)
        with pytest.raises(InterruptedError):
            cohort.prepare(second, [first, second])
    history = guided.record(second)["history"]
    monkeypatch.setitem(history[0], "manifest_sha256", "0" * 64)
    with pytest.raises(ValueError, match="history changed"):
        guided_strategy.state(second)


def test_offscreen_disclosure_supports_selecting_settings_without_changing_evidence(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QVBoxLayout, QWidget

    from diffeoforge.desktop.info_disclosure import InfoDisclosure
    from diffeoforge.desktop.pilot_cohort_comparison import present

    app = QApplication.instance() or QApplication([])
    widget = QWidget()
    window = SimpleNamespace(content_layout=QVBoxLayout(widget))
    extra = replace(VARIFOLD, controls=400, grid="denser")
    summary = cohort.compare(FORMS, [*paired(), case(extra, FORMS[0], 0.005)])
    guidance = dict(cohort_comparison=summary)
    present(window, {})
    window._worker = object()
    present(window, guidance)
    assert not window.content_layout.count()
    window._worker = None
    present(window, guidance)
    try:
        widget.show()
        disclosure = widget.findChild(InfoDisclosure)
        assert not disclosure.panel.isVisible()
        assert disclosure.content_widget.layout() is None
        disclosure.toggle_button.click()
        app.processEvents()
        assert disclosure.panel.isVisible()
        selectors = disclosure.findChildren(QComboBox)
        assert len(selectors) == 2
        selectors[1].setCurrentIndex(2)
        labels = [label.text() for label in disclosure.findChildren(QLabel)]
        assert "No matching trial" in labels
        assert any("highest P95" in text for text in labels)
        assert any("same two or more" in text for text in labels)
        assert any(FORMS[1] in text and "setting 3" in text for text in labels)
        disclosure.toggle_button.click()
        disclosure.toggle_button.click()
        assert disclosure.findChildren(QComboBox) == selectors
        assert selectors[1].currentIndex() == 2
        assert summary["rows"][2]["missing"] == (FORMS[1],)
    finally:
        widget.close()
