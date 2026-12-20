"""Shared settings must be compared on the same anatomy, with explicit hand-off."""

from copy import deepcopy
from threading import Event
from types import SimpleNamespace

import pytest

from diffeoforge import pilot_cohort_screen as screen
from diffeoforge.pilot_cohort_verdict import compare, verdict


def sample(name, value=1., *, approved=1., area=1., ok=True):
    rows = [dict(area=None, metric=metric, approved=[approved] * 2, observed=[value] * 2)
            for metric in ("p95", "p99")]
    rows.append(dict(area="A", metric="fit_to_original_p95", approved=[1., 1.],
                     observed=[area] * 2))
    return dict(target=name, original_sha256=name, approved_reference={"target": name},
                template_sha256="template", control_points_sha256="grid",
                retention=dict(status="comparable", warnings=[], rows=rows),
                numerical_checks=dict(passed=ok, new_intersection_faces=0 if ok else 1))


def test_only_a_complete_gain_for_the_target_can_be_recommended():
    better = compare(sample("a"), sample("a", .9))
    same = compare(sample("b"), sample("b", .98))
    targets = ["a", "b"]
    assert better["status"] == "Better"
    assert verdict([better, same], targets)["recommend"]
    for rows in ([better], [compare(sample("a"), sample("a")), same],
                 [better, compare(sample("b"), sample("b", .9, ok=False))],
                 [better, compare(sample("b", 1.5), sample("b", 1.2))]):
        assert not verdict(rows, targets)["recommend"]
    assert not verdict([better, same], targets, stopped=True)["recommend"]
    trade = compare(sample("b"), sample("b", .9, area=1.3))
    assert trade["status"] == "Mixed" and trade["marked"] == "0 better · 1 worse"
    assert verdict([better, trade], targets)["conflict"]
    assert not verdict([better, trade], targets)["recommend"]
    with pytest.raises(ValueError, match="order"):
        verdict([same, better], targets)


def test_repeat_uncertainty_missing_evidence_and_material_protection():
    right = sample("a", .96)
    right["retention"]["rows"][0]["observed"] = [.80, .96]
    assert compare(sample("a"), right)["status"] == "No clear gain"
    right["retention"]["rows"][1]["observed"] = None
    assert compare(sample("a"), right)["status"] == "Incomplete"
    left, right = sample("a"), sample("a", .7)
    for result, distance in ((left, .001), (right, .02)):
        result["retention"]["rows"].append(dict(
            area="B", metric="fixed_material_max", approved=[0., 0.], observed=[distance]*2))
    assert compare(left, right)["veto"]
    right["retention"]["rows"][0]["observed"] = [float("nan"), .1]
    with pytest.raises(ValueError, match="interval"):
        compare(left, right)


@pytest.mark.parametrize("field", ["target", "control_points_sha256", "approved_reference",
                                   "original_sha256", "template_sha256"])
def test_unmatched_inputs_fail_closed(field):
    with pytest.raises(ValueError, match="matching"):
        compare(sample("a"), dict(sample("a"), **{field: "different"}))


def test_check_the_same_regions_and_approved_measurements():
    with pytest.raises(ValueError, match="distances"):
        compare(sample("a"), sample("a", approved=1.2))
    right = sample("a")
    right["retention"]["rows"].pop()
    with pytest.raises(ValueError, match="anatomical"):
        compare(sample("a"), right)


@pytest.fixture
def case(tmp_path, monkeypatch):
    first, other = "a.vtk", "b.vtk"
    current = dict(attachment_kernel_width=2., noise_std=.25)
    trial = dict(current, attachment_kernel_width=1.5)
    seed = dict(target=first, candidate_id="method", method="varifold", values=current)
    info = dict(phase="refine", goal="form_model_check", pilot_order=[other, first],
                target=first, origin="group")
    ledger = dict(stage="model", protocol=dict(reference=seed),
                  reviews=[dict(filename=name) for name in info["pilot_order"]])
    snap = SimpleNamespace(attachment_comparison=dict(guided=info), study_directory=tmp_path,
                           visual_reviews={"method": False},
                           candidates=[SimpleNamespace(status="completed", candidate_id="method")])
    guidance = dict(form_progress_summary=dict(checked=1), common_recovery=dict(
        mode="candidate_refine", available=True, target=first, kind="detail",
        reference=seed, review_reference=seed, values=trial))
    monkeypatch.setattr(screen, "marker", lambda _: ledger)
    monkeypatch.setattr(screen, "verify_marker", lambda *a: None)
    monkeypatch.setattr(screen, "verify_reference", lambda _: snap)
    monkeypatch.setattr(screen, "_basis", lambda *a: "grid")
    monkeypatch.setattr(screen, "_seeds", lambda *a: {first: seed})
    monkeypatch.setattr(screen, "accepted_reference", lambda _, n: dict(seed, target=n))
    monkeypatch.setattr(screen, "region_state", lambda *a: ([dict(mark=1)], None))
    monkeypatch.setattr(screen, "_root", lambda k: tmp_path / "cache" / k)
    return snap, guidance, screen.offer(snap, guidance)


def test_match_both_starts_reuse_same_experiments_at_adoption(case, monkeypatch):
    snap, guidance, plan = case
    assert plan["targets"] == ["a.vtk", "b.vtk"]
    assert plan["total"] == 48 and plan["remaining"] == 4
    first, second = plan["pairs"]
    assert first[0]["args"]["seed"] == first[1]["args"]["seed"]
    assert second[0]["args"]["seed"] is None and second[1]["args"]["seed"] is None
    assert len({r["key"] for r in first + second}) == 4
    snap.visual_reviews["method"] = True
    snap.attachment_comparison["guided"]["strategy"] = dict(
        common_candidate_step=dict(reference=first[0]["args"]["seed"]))
    guidance["common_revision"] = dict(method={"available": True})
    candidate = dict(first[0]["args"]["seed"], values=first[1]["args"]["values"])
    monkeypatch.setattr(screen, "reference", lambda *a: candidate)
    adoption = screen.offer(snap, guidance)
    assert adoption["adopt"] and adoption["pairs"] == plan["pairs"]
    assert adoption["action"] != plan["action"]
    snap.attachment_comparison["regional_objective"] = {"local": True}
    assert screen.offer(snap, guidance) is None


def test_return_to_deferred_check_uses_original_matched_starts_and_latest_coverage(
        case, monkeypatch):
    previous, guidance, initial = case
    latest = deepcopy(previous)
    latest.visual_reviews["method"] = True
    review = dict(guidance["common_recovery"]["reference"],
                  directory="previous", manifest_sha256="hash")
    history = [dict(directory="previous", manifest_sha256="hash")]
    latest.attachment_comparison["guided"].update(target="b.vtk", history=history)
    choice = dict(guidance["common_recovery"], review_reference=review)
    following = dict(action="form_model_check", available=True, target="a.vtk",
                     common_reuse=choice)
    context = dict(form_progress_summary=dict(checked=1), next_forms={"method": following})
    starts = []

    def seeds(snapshot, *args):
        starts.append(snapshot)
        return {}

    monkeypatch.setattr(screen, "_seeds", seeds)
    resumed = screen.offer(latest, context)
    assert starts == [previous] and resumed["pairs"] == initial["pairs"]
    assert resumed["checked"] == 1 and resumed["inspect"] == review
    assert resumed["action"] == "adaptive_form_model_check" and not resumed["adopt"]
    assert resumed["target"] == "a.vtk" and latest.visual_reviews["method"] is True
    assert screen.offer(latest, guidance) is None
    previous.visual_reviews["method"] = True
    assert screen.offer(latest, context) is None
    previous.visual_reviews["method"] = False
    for key in ("directory", "manifest_sha256", "target"):
        choice["review_reference"] = dict(review, **{key: "changed"})
        assert screen.offer(latest, context) is None


@pytest.mark.parametrize("secondary", [False, True])
def test_deferred_comparison_opens_actual_review_before_dispatch(case, monkeypatch, secondary):
    from diffeoforge.desktop import pilot_cohort_dialog as dialog
    from diffeoforge.desktop.pilot_shared_steps import compare_before_change

    snapshot, _, original = case
    plan = dict(original, action="adaptive_form_model_check", ready=True)
    view = SimpleNamespace(snapshot=snapshot, guidance={"paired_screen": plan})
    calls = []
    window = SimpleNamespace(
        _prepared_view=view, _snapshot=snapshot, study_directory=snapshot.study_directory,
        _worker=None, _view_loading=False, _view_closed=False, _review_saving=False,
        _restoring_search=False, _open_common_saved_fit=calls.append,
        _start_pilot=lambda **kw: calls.append(kw))
    expected = (plan["action"], plan["identifier"], None)
    action = ("adaptive_common_continue", "method", "a.vtk") if secondary else expected
    monkeypatch.setattr(dialog, "open_cohort", lambda w, p, commit, inspect: inspect())
    assert compare_before_change(window, dict(guided_action=action))
    assert calls == [plan["inspect"]]
    monkeypatch.setattr(dialog, "open_cohort", lambda w, p, commit, inspect: commit())
    assert compare_before_change(window, dict(guided_action=action))
    assert calls[1:] == [dict(guided_action=expected, checked_screen=plan)]
    window._view_loading = True
    assert compare_before_change(window, dict(guided_action=action)) and len(calls) == 2


def test_veto_pauses_before_next_specimen_and_resume_is_explicit(case, monkeypatch):
    _, _, plan = case
    calls = []

    def probe(root, *, approved, values, cached_only, **kwargs):
        calls.append((approved["target"], cached_only))
        return sample(approved["target"], ok=values["attachment_kernel_width"] == 2.)

    monkeypatch.setattr(screen, "verify_plan", lambda p: p)
    monkeypatch.setattr(screen.probe, "run_probe", probe)
    result = screen.run(plan, cancel=Event())
    assert result["paused"] and not result["recommend"]
    assert calls == [("a.vtk", False)] * 2
    for part in plan["pairs"][0]:
        part["saved"] = True
    monkeypatch.setattr(screen.probe, "cached_summary",
                        lambda root, **kwargs: probe(root, cached_only=True, **kwargs))
    assert screen.display_summary(plan, partial=True)["paused"]
    done = screen.run(dict(plan, finish_all=True), cancel=Event())
    assert done["complete"] and not done["recommend"]
    assert calls[-4:] == [("a.vtk", True)]*2 + [("b.vtk", False)]*2


def test_cancel_before_second_arm_and_cached_verification_never_starts(case, monkeypatch):
    _, _, plan = case
    monkeypatch.setattr(screen, "verify_plan", lambda p: p)
    calls, stop = [], Event()

    def probe(root, *, cancel, approved, cached_only, **kwargs):
        calls.append(cached_only)
        if not cached_only:
            cancel.set()
        return sample(approved["target"])

    monkeypatch.setattr(screen.probe, "run_probe", probe)
    assert screen.run(plan, cancel=stop)["stopped"] and calls == [False]
    assert screen.run(dict(plan, ready=True), cancel=Event())["complete"]
    assert calls == [False] + [True]*4


def test_decision_is_bound_to_operator_target_current_plan_and_evidence(case, monkeypatch):
    snap, guidance, plan = case
    from diffeoforge import guided_strategy

    monkeypatch.setattr(screen.study, "load_reference_calibration_study", lambda p: snap)
    monkeypatch.setattr(guided_strategy, "state", lambda s: guidance)
    action = (plan["action"], plan["identifier"], None)
    root = snap.study_directory
    for wrong in (("other", "method", None), (*action[:2], "b.vtk")):
        with pytest.raises(ValueError, match="different"):
            screen.verify_decision(plan, root, wrong)
    with pytest.raises(ValueError, match="incomplete"):
        screen.verify_decision(dict(plan, ready=True), root, action)
    monkeypatch.setattr(screen.probe, "ready", lambda _: True)
    monkeypatch.setattr(screen.probe, "cached_summary",
                        lambda root, **kw: sample(kw["approved"]["target"]))
    screen.verify_decision(dict(plan, summary={"display": True}), root, action)
    tampered = deepcopy(plan)
    tampered["pairs"][0][0]["region_hash"] = "changed"
    with pytest.raises(ValueError, match="inputs changed"):
        screen.verify_decision(tampered, root, action)
    (root / "events.jsonl").write_text("changed")
    with pytest.raises(ValueError, match="pilot changed"):
        screen.verify_decision(plan, root, action)
