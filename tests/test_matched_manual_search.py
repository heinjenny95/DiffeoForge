"""Prepare both choices on one reviewed field without starting the native solver."""

import numpy as np
import pytest
from test_pilot_auto_correction import ARM, _rejected
from test_pilot_auto_regions import _mesh
from test_pilot_region_feedback import patch

from diffeoforge import guided_strategy as strategy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import pilot_auto_correction as auto
from diffeoforge import pilot_auto_regions as detector
from diffeoforge import pilot_recovery, pilot_regions, reference_fit_search, regional_material_frame
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.pilot_adaptive_fit import digest
from diffeoforge.reconstruction_feedback import bind


@pytest.fixture
def comparison(tmp_path, monkeypatch):
    snapshot = _rejected(tmp_path, monkeypatch)
    target = snapshot.plan.selected_pilot_subjects[0]
    original, fitted = _mesh(0.23, 0.77), _mesh()
    monkeypatch.setattr(auto, "_local_runtime", lambda *_: True)
    monkeypatch.setattr(regional_material_frame, "warm_start_requires_residual",
                        lambda *_a, **_kw: False)
    monkeypatch.setattr(pilot_recovery, "feedback_surfaces",
                        lambda *_: (original, fitted, target.sha256, fitted.sha256, {}))

    # Keep real sampling on both meshes, replacing only the MeshLab worker.
    def synthetic_distances(queries):
        return [[np.abs(points[:, 2] - vertices[:, 2].max()) for points in groups]
                for groups, vertices, _ in queries]

    monkeypatch.setattr(reference_fit_search, "independent_surface_distances", synthetic_distances)
    marks = [patch(target.sha256, version=pilot_regions.EDIT_VERSION, purpose="problem",
                   center=[x, 0.5, 0.0], radius=0.11) for x in (0.23, 0.77)]
    return snapshot, marks, fitted


def _review(snapshot, marks):
    target = guided.record(snapshot)["target"]
    return study.record_reference_calibration_candidate_review(
        snapshot.study_directory, candidate_id=ARM, approved=False, reviewed_subjects=(target,),
        subject_decisions={target: "fail"}, problem_regions={target: marks})


def _offers(snapshot):
    return strategy.prepare_proposals(snapshot, strategy.state(snapshot))


def _plan(snapshot, offer, monkeypatch):
    captured = {}

    class Prepared(Exception):
        pass

    def prepare(plan, *, wall_seconds=None):
        assert wall_seconds == offer.get("wall_seconds")
        captured.update(plan)
        raise Prepared

    journal = snapshot.study_directory / study.STUDY_EVENTS
    before = journal.read_bytes()
    with monkeypatch.context() as stub:
        stub.setattr(adaptive, "prepare", prepare)
        with pytest.raises(Prepared):
            guided.next_action(snapshot.study_directory, "adaptive_auto_correction", ARM,
                               goal=offer)
    assert journal.read_bytes() == before
    assert captured["approved"] == [] and captured["goal"] == "regional"
    return captured


@pytest.mark.parametrize("count, seconds", [(1, None), (2, 3600)])
def test_same_brush_has_identical_material_measurements_and_recipe(
    comparison, monkeypatch, count, seconds,
):
    snapshot, brushes, fitted = comparison
    if count == 1:
        material = [dict(brushes[0], reconstruction=bind(brushes[0], fitted))]
        monkeypatch.setattr(detector, "detect", lambda *_a, **_kw: material)
    else:
        # Exercise actual area selection on two synthetic peaks above the flat fit.
        monkeypatch.setattr(detector, "independent_surface_distances", lambda queries: [
            [samples[:, 2] for samples in groups] for groups, _, _ in queries])
    initial = _offers(snapshot)
    assert not initial["matched_manual_correction"]
    timing = {"wall_seconds": seconds} if seconds else {}
    automatic = _plan(snapshot, dict(initial["automatic_correction"], **timing), monkeypatch)
    material = automatic["feedback"]["regions"]
    assert len(material) == count

    monkeypatch.setattr(detector, "detect",
                        lambda *_a, **_kw: pytest.fail("Manual selection ran detection"))
    # Give the user the same centres and radii on the original, without material IDs.
    brushes = [dict(row, symptom="unsure") for row in material]
    for row in brushes:
        row.pop("reconstruction")
    marked = _review(snapshot, brushes)
    offers = _offers(marked)
    assert not offers["automatic_correction"]
    offer = offers["matched_manual_correction"]
    assert offer["manual_marks_sha256"] == digest(brushes)
    manual = _plan(marked, dict(offer, **timing), monkeypatch)
    a, b = automatic["strategy"], manual["strategy"]
    assert "automatic_regions" not in b and "matched_manual_regions" not in a
    assert a["automatic_regions"]["local_residual"] is True
    declaration = b["matched_manual_regions"]
    assert declaration["local_residual"] is True
    assert declaration["manual_marks_sha256"] == digest(brushes)
    assert declaration["marks_sha256"] == a["automatic_regions"]["marks_sha256"] == digest(material)
    assert manual["feedback"]["regions"] == material
    for key in ("baseline", "global_baseline"):
        assert automatic["feedback"][key] == manual["feedback"][key]
    for key in ("baseline", "anchor", "regional_recipe"):
        assert a[key] == b[key]
    assert automatic["values"] == manual["values"]
    reopened = study.load_reference_calibration_study(marked.study_directory)
    assert reopened.problem_regions[ARM][manual["target"]] == brushes


def test_changed_manual_selection_cannot_start_a_search(comparison, monkeypatch):
    snapshot, brushes, _ = comparison
    marked = _review(snapshot, brushes[:1])
    offer = _offers(marked)["matched_manual_correction"]
    monkeypatch.setattr(auto, "_local_runtime", lambda *_: False)
    assert not _offers(marked)["matched_manual_correction"]
    monkeypatch.setattr(auto, "_local_runtime", lambda *_: True)
    monkeypatch.setattr(adaptive, "prepare", lambda *_a, **_kw: pytest.fail("Stale trial"))
    monkeypatch.setattr(detector, "detect", lambda *_a, **_kw: pytest.fail("Unexpected detection"))
    with pytest.raises(ValueError):
        guided.next_action(marked.study_directory, "adaptive_auto_correction", ARM,
                           goal=dict(offer, manual_marks_sha256="0" * 64))
    changed = _review(marked, brushes)
    with pytest.raises(ValueError):
        guided.next_action(changed.study_directory, "adaptive_auto_correction", ARM, goal=offer)
    assert not (changed.study_directory / "fit-search-latest.json").exists()


def test_fixed_area_cannot_be_dropped_for_a_matched_search(comparison):
    snapshot, brushes, _ = comparison
    brushes[1]["purpose"] = "fixed"
    marked = _review(snapshot, brushes)
    offers = _offers(marked)
    assert not offers["matched_manual_correction"]
    assert not offers["automatic_correction"]
    assert marked.problem_regions[ARM][guided.record(marked)["target"]] == brushes


@pytest.mark.parametrize("manual", [True, False])
def test_back_requires_an_explicit_bound_edit_and_remeasures_on_the_same_seed(
    comparison, monkeypatch, tmp_path, manual,
):
    from types import SimpleNamespace

    from diffeoforge import pilot_completed_review as review

    snapshot, brushes, fitted = comparison
    parent = _review(snapshot, brushes[:1]) if manual else snapshot
    if not manual:
        material = [dict(brushes[0], reconstruction=bind(brushes[0], fitted))]
        monkeypatch.setattr(detector, "detect", lambda *_a, **_kw: material)
    offer = _offers(parent)["matched_manual_correction" if manual else "automatic_correction"]
    plan = _plan(parent, offer, monkeypatch)
    ref = offer["reference"]
    target = ref["target"]
    candidate = next(c for c in parent.candidates if c.candidate_id == ARM)
    root = tmp_path / "prepared"
    root.mkdir()
    (root / study.STUDY_MANIFEST).write_text("{}")
    study._append_event(root, "study_created", {"fixture": True})
    plan["strategy"]["adaptive_fit"] = dict(contract=dict(wall_seconds=3600))
    child = SimpleNamespace(study_directory=root, candidates=[SimpleNamespace(status="pending")],
                            attachment_comparison=dict(guided=dict(
                                plan, screen_trials_spent=plan["spent"] + 1)))
    load = study.load_reference_calibration_study
    monkeypatch.setattr(study, "load_reference_calibration_study",
                        lambda d: child if d == root else load(d))
    monkeypatch.setattr(review, "_verified",
                        lambda *_a, **_kw: (parent, candidate, ref, None))
    called = []

    class Prepared(Exception):
        pass

    def prepare(new, *, wall_seconds):
        called.append((new, wall_seconds))
        raise Prepared

    monkeypatch.setattr(adaptive, "prepare", prepare)
    before = (parent.study_directory / study.STUDY_EVENTS).read_bytes()
    _, _, context = review.edit_context(root, ref)
    assert not called and context["open_editor"]
    assert len(context["problem_regions"].get(target, [])) == int(manual)
    decision = dict(reference=ref, replace_prepared=context["replace_prepared"],
                    inspected_subjects=[target], display_scopes={target: "preview"},
                    problem_regions={target: brushes})
    with pytest.raises(ValueError):
        review.replace_unstarted(child, ARM, dict(decision, display_scopes={}))
    with pytest.raises(Prepared):
        review.replace_unstarted(child, ARM, decision)
    [(new, seconds)] = called
    assert seconds == 3600 and new["previous"] is child
    assert new["strategy"]["baseline"] == ref and new["approved"] == plan["approved"]
    assert new["strategy"]["matched_manual_regions"]["manual_marks_sha256"] == digest(brushes)
    assert len(new["feedback"]["regions"]) == 2 and len(plan["feedback"]["regions"]) == 1
    assert (parent.study_directory / study.STUDY_EVENTS).read_bytes() == before
