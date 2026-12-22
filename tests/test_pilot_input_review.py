"""An input alignment decision is neither an anatomical approval nor a new trial."""

from types import SimpleNamespace

import pytest
from test_guided_pilot import run_batch
from test_interactive_pilot import initial
from test_pilot_region_feedback import reject
from test_reviewed_start_progress import selected_local_after_common_failure

from diffeoforge import guided_feedback as feedback
from diffeoforge import pilot_input_review as review
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided

ID = "guided-varifold"


def submit(snapshot, goal):
    return guided.next_action(snapshot.study_directory, "adaptive_input_review", ID, goal=goal)


@pytest.mark.parametrize("common", [False, True])
def test_review_survives_reload_and_can_be_replaced_without_solving(tmp_path, monkeypatch, common):
    if common:
        parent, snapshot = selected_local_after_common_failure(tmp_path, monkeypatch)
    else:
        snapshot = parent = reject(run_batch(initial(tmp_path), monkeypatch), ID, marked=True)
    ref = feedback.reference(parent, ID)
    root = snapshot.study_directory
    assert review.status(snapshot, ID, ref) is None
    goal = dict(review.offer(snapshot, ID, ref), decision="aligned", display_scope="preview")
    with pytest.raises(ValueError):
        submit(snapshot, dict(goal, decision="approve"))
    with pytest.raises(ValueError):
        submit(snapshot, dict(goal, binding=dict(goal["binding"], marks_sha256="changed")))
    after = submit(snapshot, goal)
    assert after.study_directory == root
    reopened = study.load_reference_calibration_study(root)
    assert review.status(reopened, ID, ref) == "aligned"
    assert review.status(reopened, "guided-current", ref) is None
    assert review.status(reopened, ID, dict(ref, target="changed")) is None
    assert reopened.candidates == snapshot.candidates
    assert reopened.event_count == snapshot.event_count + 1
    with pytest.raises(ValueError, match="changed"):
        submit(reopened, goal)
    changed = submit(reopened, dict(review.offer(reopened, ID, ref),
                                   decision="needs_correction", display_scope="original"))
    assert review.status(changed, ID, ref) == "needs_correction"
    if not common:
        edited = reject(changed, ID, marked=False)
        assert review.status(edited, ID, ref) is None


def test_preview_after_input_check_requires_a_new_decision_once(tmp_path, monkeypatch):
    snapshot = run_batch(initial(tmp_path), monkeypatch)
    names = tuple(s.filename for s in snapshot.plan.selected_pilot_subjects)
    decision = dict(candidate_id=ID, approved=False, reviewed_subjects=names,
                    display_scopes={name: "preview" for name in names},
                    subject_decisions={name: "fail" for name in names})
    root = snapshot.study_directory
    save = study.record_reference_calibration_candidate_review
    initial_review = save(root, **decision)
    ref = feedback.reference(initial_review, ID)
    goal = dict(review.offer(initial_review, ID, ref),
                decision="needs_correction", display_scope="preview")
    checked = submit(initial_review, goal)
    assert review.status(checked, ID, ref) == "needs_correction"
    with pytest.raises(study.CandidateReviewConflict):
        save(root, **decision, expected_revision=initial_review.visual_review_revisions[ID])
    stale = dict(review.offer(checked, ID, ref), decision="aligned", display_scope="original")
    fresh = save(root, **decision, expected_revision=checked.visual_review_revisions[ID])
    assert review.status(fresh, ID, ref) is None
    with pytest.raises(ValueError, match="changed"):
        submit(checked, stale)
    assert save(root, **decision) == fresh
    assert len(study._read_review_journal(root)) == 2


@pytest.mark.parametrize("action", ["aligned", "needs_correction", None])
def test_inspection_requires_settled_visible_overlay_and_explicit_choice(tmp_path, action):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QVBoxLayout

    from diffeoforge.desktop.pilot_input_review import InputPair, ask

    app = QApplication.instance() or QApplication([])
    dialog = QDialog()
    dialog.setLayout(QVBoxLayout())
    dialog.canvas = SimpleNamespace(comparison_ready=False)
    dialog.display_scopes = {}
    offer = dict(binding=dict(target="form", original_sha256="a", template_sha256="b"))
    pair = InputPair("input", "form", tmp_path / "form", tmp_path / "template",
                     True, "a", "b", input_offer=offer)
    disabled = []

    def settle():
        buttons = dialog.findChildren(QPushButton)
        disabled.append(all(not b.isEnabled() for b in buttons))
        dialog.canvas.comparison_ready = True
        dialog.display_scopes["form"] = "preview"
        if action is None:
            dialog.reject()
        else:
            label = "Alignment looks right" if action == "aligned" else "Inputs need correction"
            button = next(b for b in buttons if b.text() == label)
            QTimer.singleShot(200, button.click)

    QTimer.singleShot(0, settle)
    QTimer.singleShot(2000, dialog.reject)
    decision = ask(dialog, pair)
    assert disabled == [True]
    assert decision == (dict(offer, decision=action, display_scope="preview") if action else None)
    dialog.deleteLater()
    app.processEvents()
