"""Recovered locations are suggestions only, scoped to a verified original surface."""

import json

import pytest
from test_shape_descriptor import cube

from diffeoforge.desktop.pilot_mark_recovery import saved_locations
from diffeoforge.mesh import sha256_file, write_vtk_polydata
from diffeoforge.pilot_adaptive_fit import digest
from diffeoforge.pilot_regions import EDIT_VERSION


@pytest.fixture
def recovery(tmp_path):
    study = tmp_path / "calibration" / "guided-pilot-new"
    study.mkdir(parents=True)
    target = tmp_path / "mesh.vtk"
    v, f = cube()
    write_vtk_polydata(target, v, f, title="Synthetic target")
    sha = sha256_file(target)
    draft = tmp_path / ".diffeoforge" / "mark-recovery" / (sha + ".json")
    draft.parent.mkdir(parents=True)
    row = dict(version=EDIT_VERSION, source_sha256=sha, center=v[f[0]].mean(axis=0).tolist(),
               radius=0.25, purpose="problem", symptom="unsure", space="original_mesh_coordinates")
    data = dict(version="original-brush-draft-v1", subject=target.name, regions=[row],
                source_review_sha256="b" * 64)
    draft.write_text(json.dumps(dict(data, sha256=digest(data))), encoding="utf-8")
    return (study, "guided-varifold", target.name, sha), draft, data


def test_recovery_requires_matching_study_target_and_location_only(recovery):
    params, draft, data = recovery
    study, _, subject, sha = params
    assert saved_locations(*params) == data["regions"]
    assert not saved_locations(study, "guided-current", subject, sha)
    assert not saved_locations(study, "guided-varifold", subject, "f" * 64)
    assert not saved_locations(study, "guided-varifold", "other.vtk", sha)
    assert not saved_locations(study / "child", *params[1:])
    for update in (dict(reconstruction={}), dict(purpose="fixed"), dict(radius=-1),
                   dict(source_sha256="f" * 64), dict(symptom="position")):
        changed = dict(data, regions=[dict(data["regions"][0], **update)])
        draft.write_text(json.dumps(dict(changed, sha256=digest(changed))), encoding="utf-8")
        assert not saved_locations(*params)
    for invalid in ("{}", "{" * 18000, json.dumps(dict(data, sha256="d" * 64))):
        draft.write_text(invalid, encoding="utf-8")
        assert not saved_locations(*params)


def test_draft_waits_for_explicit_choice_then_save(recovery, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.region_feedback_dialog import RegionFeedbackDialog
    from diffeoforge.desktop.region_marking_geometry import load_region_marking_mesh

    app = QApplication.instance() or QApplication([])
    params, _, data = recovery
    target = params[0].parents[1] / params[2]
    mesh = load_region_marking_mesh(target, params[3])
    rows = saved_locations(*params)
    for save in (False, True):
        ui = RegionFeedbackDialog(mesh, recovery_draft=rows)
        assert not ui.save.isEnabled() and ui.regions is None and not ui._rows
        ui.reuse.click()
        assert ui.save.isEnabled() and ui.regions is None and ui.reuse.isHidden()
        if save:
            ui.save.click()
            assert ui.regions == data["regions"]
        else:
            ui.reject()
            assert ui.regions is None
        ui.close()
    ui = RegionFeedbackDialog(mesh, recovery_draft=rows, regions=rows)
    assert ui.reuse is None
    ui.close()
    app.processEvents()
