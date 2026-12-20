"""Verify the comparison at the material and persisted execution boundaries."""

import json
from copy import deepcopy

import pytest
from test_adaptive_execution_profile import _seed
from test_pilot_adaptive_run import action as action
from test_pilot_auto_regions import _detect, _mesh

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as runner
from diffeoforge import pilot_auto_correction as correction
from diffeoforge.pilot_auto_regions import bind_manual
from diffeoforge.reference_varifold import LOCAL_PROFILE


def test_identical_manual_and_detected_footprints_on_both_surfaces():
    original, fitted = _mesh(0.23), _mesh(0.77)
    detected = _detect(original, fitted)
    assert len(detected) == 2
    edits = deepcopy(detected)
    for row in edits:
        row.pop("reconstruction")
        row["symptom"] = "unsure"

    def bind(rows):
        return bind_manual(original, fitted, rows, source_sha256="a"*64,
                           reconstruction_sha256=fitted.sha256)

    saved = deepcopy(edits)
    assert bind(edits) == bind(detected) == detected
    assert saved == edits
    invalid = deepcopy(detected)
    invalid[1]["reconstruction"]["sha256"] = "c"*64
    with pytest.raises(ValueError, match="material changed"):
        bind(invalid)
    with pytest.raises(ValueError, match="both surfaces"):
        bind([edits[0], dict(edits[1], center=[10, 0, 0])])
    with pytest.raises(ValueError, match="red surface brushes"):
        bind([edits[0], dict(edits[1], purpose="fixed")])


def test_same_sealed_policy_and_first_proposal_distinct_provenance(action, monkeypatch):
    _seed(monkeypatch)
    action.marks.pop()
    feedback = action.arguments["feedback"]
    feedback["global_baseline"] = dict(repeats=[
        dict(p95=1.2, p99=2.), dict(p95=1., p99=2.2)])
    original = native.baseline_receipt

    def baseline(*a, **kw):
        row = original(*a, **kw)
        row.update(green_errors={}, global_tails=native.global_tails(feedback["global_baseline"]))
        return row

    monkeypatch.setattr(native, "baseline_receipt", baseline)
    strategy = action.arguments["strategy"]
    spec = dict(local_residual=True, marks_sha256=policy.digest(action.marks))
    strategy["automatic_regions"] = dict(
        spec, version=correction.VERSION, trigger="needs_improvement")
    a = action.prepare_iterative(action.arguments)
    # Separate review branch. Its frozen seed still points to the exact same field.
    previous = deepcopy(action.base)
    previous.study_directory = action.base.study_directory.parent / "manual-review"
    previous.study_directory.mkdir()
    (previous.study_directory / "study.json").write_text("{}")
    action.arguments["previous"] = previous
    del strategy["automatic_regions"]
    strategy["matched_manual_regions"] = dict(
        spec, version=correction.MANUAL_VERSION, trigger="manual_areas", manual_marks_sha256="a"*64)
    b = action.prepare_iterative(action.arguments)

    def sealed(snapshot):
        root = snapshot.study_directory
        manifest = json.loads((root / "study.json").read_bytes())
        record = manifest["attachment_comparison"]
        runner.verify_declaration(root, manifest, record)
        mark = runner.marker(record)
        contract = mark["contract"]
        assert contract["execution_profile"] == LOCAL_PROFILE
        assert contract["global_limits"] == dict(p95=1.2, p99=2.2)
        assert contract["total_iterations"] == 600 and contract["wall_seconds"] is None
        assert mark["plan"]["iterations"] == 40
        assert mark["plan"]["initialization"] == "zero_residual"
        assert record["guided"]["strategy"]["regional_recipe"]["residual"]
        assert policy.load_ledger(mark["ledger"]).spent == 0
        return {k: v for k, v in contract.items() if k not in {"created_at", "action_id"}}

    assert a.study_directory != b.study_directory
    assert sealed(a) == sealed(b)
    assert not action.launches
    tampered = deepcopy(b.attachment_comparison)
    tampered["guided"]["strategy"]["matched_manual_regions"]["manual_marks_sha256"] = "b"*64
    with pytest.raises(ValueError, match="objective"):
        runner.verify_declaration(b.study_directory, {}, tampered)
    swapped = deepcopy(b.attachment_comparison)
    origin = swapped["guided"]["strategy"]
    origin["automatic_regions"] = origin.pop("matched_manual_regions")
    with pytest.raises(ValueError, match="objective"):
        runner.verify_declaration(b.study_directory, {}, swapped)
    strategy["automatic_regions"] = spec
    with pytest.raises(ValueError, match="matched manual"):
        action.prepare_iterative(action.arguments)
