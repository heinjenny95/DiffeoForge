"""Integration comparisons must follow the portable pilot and its verified outputs."""

import json
import shutil

import pytest
from test_calibration_atlas_reference import _seal
from test_run_ownership import _files
from test_width_manual_handoff import CHOICE, _review, _select, _SyntheticFit, boundary

from diffeoforge import reference_atlas_handoff as handoff
from diffeoforge import reference_calibration_study as calibration
from diffeoforge.config import ConfigurationError, load_config
from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata
from diffeoforge.reference_width_refinement import create_reference_width_refinement_study

__all__ = ["boundary"]

ATLAS = "DeterministicAtlas__EstimatedParameters__Template_surface.vtk"


class _IntegrationFit(_SyntheticFit):
    def run(self, *, event_callback=None):
        completed = super().run(event_callback=event_callback)
        # Translate the 10, 20 and 30 point atlases by 0.001, 0.004 and 0.009.
        # Seal these synthetic outputs before the runner measures them.
        steps = load_config(self.request.config_path)["model"]["deformation"]["timepoints"]
        shift = steps**2 / 100_000
        run = self.request.destination
        atlas = run / "output" / ATLAS
        mesh = read_vtk_polydata(atlas)
        atlas.unlink()
        write_vtk_polydata(atlas, [(x + shift, y, z) for x, y, z in mesh.vertices], mesh.triangles)
        _seal(run)
        return completed


def _fit(bundle, controller=_SyntheticFit):
    stage = calibration.ReferenceCalibrationStudyRunner(
        bundle / "study", controller_factory=controller,
    ).run_current_stage()
    assert stage.status == "awaiting_review"
    assert all(c.status == "completed" for c in stage.candidates), [
        c.error for c in stage.candidates
    ]
    return stage


@pytest.fixture(scope="module")
def before_integration(boundary, tmp_path_factory):
    parent, sensitivity = boundary
    base = tmp_path_factory.mktemp("portable")
    bundle = base / "prepared"
    create_reference_width_refinement_study(
        parent.study_directory, sensitivity, bundle, pilot_max_iterations=7,
    )
    bundle = bundle.rename(base / "first")
    attachment = _fit(bundle)
    assert len(attachment.candidates) == 7
    bundle = bundle.rename(base / "review")
    attachment = calibration.load_reference_calibration_study(bundle / "study")
    _review(attachment, CHOICE)
    _select(attachment, CHOICE)
    for stage_id in ("deformation", "noise"):
        bundle = bundle.rename(base / f"{stage_id} prepared")
        advanced = calibration.load_reference_calibration_study(bundle / "study")
        assert advanced.current_stage.stage_id == stage_id
        stage = _fit(bundle)
        choice = stage.candidates[0].candidate_id
        bundle = bundle.rename(base / f"{stage_id} fitted")
        reviewed = _review(calibration.load_reference_calibration_study(bundle / "study"), choice)
        bundle = bundle.rename(base / f"{stage_id} reviewed")
        reopened = calibration.load_reference_calibration_study(bundle / "study")
        assert reopened.visual_review_revisions == reviewed.visual_review_revisions
        _select(reopened, choice)
    advanced = calibration.load_reference_calibration_study(bundle / "study")
    assert advanced.current_stage.stage_id == "timepoints"
    return bundle.rename(base / "ready")


def _legacy_journal(root):
    # Recreate the old completion format on this test's private copy, retaining
    # the real run inventories and the entire hash chain through all four stages.
    events = calibration._load_events(root)
    previous = None
    for event in events:
        if event["event"] == "candidate_completed" and event["stage_id"] == "timepoints":
            metrics = event["metrics"]
            metrics.pop("atlas_sha256", None)
            metrics["atlas_path"] = str(root / event["run_directory"] / "output" / ATLAS)
        event["previous_hash"] = previous
        del event["event_hash"]
        previous = event["event_hash"] = calibration._canonical_hash(event)
    (root / calibration.STUDY_EVENTS).write_text(
        "".join(json.dumps(event) + "\n" for event in events), encoding="utf-8",
    )


def _rms(root):
    snapshot = calibration.load_reference_calibration_study(root)
    return tuple(e.numerical_atlas_rms for e in calibration._stage_evidence(snapshot, {}))


@pytest.mark.parametrize("legacy", [False, True], ids=["relative", "legacy-absolute"])
def test_moved_integration_uses_the_local_verified_atlas(before_integration, tmp_path, legacy):
    origin = shutil.copytree(before_integration, tmp_path / "old")
    fitted = _fit(origin, _IntegrationFit)
    root = fitted.study_directory
    if legacy:
        _legacy_journal(root)
    expected = calibration.assess_reference_calibration_current_stage(root)
    before = _rms(root)
    assert expected.balanced_candidate_id == fitted.candidates[0].candidate_id
    assert before[:2] == pytest.approx((0.003, 0.005))
    assert before[2] is None  # The finest candidate has no finer reference.
    original_files = _files(origin)
    moved = origin.rename(tmp_path / "new") / "study"
    assert not origin.exists()
    assert calibration.assess_reference_calibration_current_stage(moved) == expected
    assert _rms(moved) == before

    # Even an intact original is no substitute for a changed local atlas.
    first, second, _ = (c.run_directory / "output" / ATLAS for c in fitted.candidates)
    local = moved / first.relative_to(root)
    shutil.copytree(moved.parent, origin)
    shutil.copyfile(second, local)
    with pytest.raises(calibration.ReferenceCalibrationStudyError, match="(?i)atlas"):
        calibration.assess_reference_calibration_current_stage(moved)

    # Restore the study and leave a same-topology decoy at the old location.
    # Following the old path would now give a zero first RMS.
    shutil.copyfile(first, local)
    shutil.copyfile(second, first)
    assert calibration.assess_reference_calibration_current_stage(moved) == expected
    assert _rms(moved) == before
    assert _files(moved.parent) == original_files

    ready = calibration.load_reference_calibration_study(moved)
    _review(ready, expected.balanced_candidate_id)
    completed, _ = _select(ready, expected.balanced_candidate_id)
    assert completed.status == "completed"

    # A second move after selection also takes the recorded seed location offline.
    archived = moved.parent.rename(tmp_path / "archived") / "study"
    completed = calibration.load_reference_calibration_study(archived)
    seed = handoff.learned_seed(load_config(completed.final_config_path))
    expected_run = archived / fitted.candidates[0].run_directory.relative_to(root)
    saved = _files(archived)
    calibration.verify_completed_calibration_results(completed)
    assert handoff._saved_pilot_run(completed, seed["source_run_manifest_sha256"]) == expected_run
    with pytest.raises(ConfigurationError, match="exact selected pilot"):
        handoff._saved_pilot_run(completed, "0" * 64)
    assert _files(archived) == saved


def test_width_completions_bind_output_relative_atlases(before_integration):
    root = before_integration / "study"
    # Reused approvals point back to an earlier run instead of owning outputs.
    completions = [
        e for e in calibration._load_events(root)
        if e["event"] == "candidate_completed" and not e.get("retained")
    ]
    assert sum(e["stage_id"] == "attachment" for e in completions) == 7
    for event in completions:
        atlas = root / event["run_directory"] / "output" / ATLAS
        assert event["metrics"]["atlas_path"] == ATLAS
        assert event["metrics"]["atlas_sha256"] == sha256_file(atlas)
