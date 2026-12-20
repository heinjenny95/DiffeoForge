"""A stopped adaptive study can qualify its exact completed fit without fitting again."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_qualification_resume import cancelled_fixture
from test_reference_calibration_study import _metrics

from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge import result_report
from diffeoforge.pilot_execution_recovery import writer
from diffeoforge.reference_qualification_resume import FILES, adaptive_check_failure


def _closed_stage(tmp_path, monkeypatch):
    original, candidate, launches = cancelled_fixture(tmp_path, monkeypatch, fail_checks=True)
    root = original.study_directory
    mark = dict(ledger=str(root / 'ledger'), contract=dict(total_iterations=600),
                plan=dict(iterations=40))
    comparison = dict(guided=dict(strategy=dict(adaptive_fit=mark)))
    state = SimpleNamespace(held=40, active=dict(plan=mark['plan'], binding='child'))
    monkeypatch.setattr(adaptive, '_context', lambda mark: (None, state, None))
    monkeypatch.setattr(adaptive, '_child_binding', lambda snapshot, mark: 'child')
    load = study.load_reference_calibration_study

    def single_candidate(path):
        snapshot = load(path)
        return replace(snapshot, attachment_comparison=comparison,
                       candidates=tuple(c for c in snapshot.candidates
                                        if c.candidate_id == candidate.candidate_id))

    monkeypatch.setattr(study, 'load_reference_calibration_study', single_candidate)
    monkeypatch.setattr(result_report, 'collect_run_report', lambda run: SimpleNamespace(
        result=dict(status='completed', return_code=0), checks=[SimpleNamespace(status='pass')]))

    def finish():
        return study._append_event(root, 'adaptive_fit_finished', dict(
            ledger=mark['ledger'], contract_sha256=adaptive.policy.digest(mark['contract']),
            held_iterations=40, anatomical_approval=False))

    def resume(ending, *, cancel=False):
        runner = study.ReferenceCalibrationStudyRunner(
            root, controller_factory=lambda *_: pytest.fail('A completed fit must not be rerun'))
        runner._bounded_adaptive_dispatch = runner._method_comparison_dispatch = True
        runner._recovered_checks_only = True
        runner._adaptive_checks_resume = ending['event_hash']

        def callback(event):
            if cancel and event['event'] == 'qualification_phase':
                runner.request_cancel()

        with writer(root):
            return runner.run_current_stage(
                candidate_ids={candidate.candidate_id}, event_callback=callback)

    return single_candidate(root), finish, resume, launches


def test_repeated_failure_then_completion_are_append_only(tmp_path, monkeypatch):
    snapshot, finish, resume, launches = _closed_stage(tmp_path, monkeypatch)
    root = snapshot.study_directory
    run = snapshot.candidates[0].run_directory
    native = {name: (run / name).read_bytes() for name in FILES}
    first = finish()
    before = (root / 'events.jsonl').read_bytes()
    seal = adaptive_check_failure(snapshot, first)['completed_native_fit']
    failed = resume(first)
    assert failed.candidates[0].status == 'failed'
    second = finish()
    assert adaptive_check_failure(failed, first) is None
    assert adaptive_check_failure(failed, second)['completed_native_fit'] == seal
    with pytest.raises(study.ReferenceCalibrationStudyError, match='stale'):
        resume(first)
    monkeypatch.setattr(study, 'collect_reference_calibration_run_metrics',
                        lambda run: _metrics(run / 'atlas.vtk'))
    stopped = resume(second, cancel=True)
    assert stopped.candidates[0].status == 'interrupted'
    third = finish()
    assert adaptive_check_failure(stopped, third)['completed_native_fit'] == seal
    done = resume(third)
    assert done.candidates[0].status == 'completed'
    assert done.candidates[0].metrics['qualification_resumed_without_fitting']
    assert done.candidates[0].run_directory == run and len(launches) == 1
    assert not done.visual_reviews
    assert {name: (run / name).read_bytes() for name in FILES} == native
    assert (root / 'events.jsonl').read_bytes().startswith(before)
    starts = [e for e in study._load_events(root) if e['event'] == 'candidate_started']
    assert [s['adaptive_checks_resume'] for s in starts[1:]] == [
        first['event_hash'], second['event_hash'], third['event_hash']]
    for start in starts[1:]:
        assert start['qualification_only'] and start['iteration_offset'] == 0
        assert start['phase'] == 'qualification' and start['completed_native_fit'] == seal


@pytest.mark.parametrize('when', ['before', 'during'])
def test_changed_fit_cannot_be_resealed_or_relaunched(tmp_path, monkeypatch, when):
    snapshot, finish, resume, launches = _closed_stage(tmp_path, monkeypatch)
    ending = finish()
    run = snapshot.candidates[0].run_directory
    path = run / 'events.jsonl'

    def change():
        path.write_bytes(path.read_bytes() + b'\n')
        return _metrics(run / 'atlas.vtk')

    if when == 'before':
        change()
        assert adaptive_check_failure(snapshot, ending) is None
        with pytest.raises(study.ReferenceCalibrationStudyError, match='stale'):
            resume(ending)
    else:
        monkeypatch.setattr(study, 'collect_reference_calibration_run_metrics', lambda _: change())
        failed = resume(ending)
        assert failed.candidates[0].status == 'failed'
        assert adaptive_check_failure(failed, finish()) is None
    assert len(launches) == 1


def test_mismatched_check_only_handoff_rejected_before_append(tmp_path, monkeypatch):
    snapshot, finish, _, _ = _closed_stage(tmp_path, monkeypatch)
    ending = finish()
    failure = adaptive_check_failure(snapshot, ending)
    start = {k: failure[k] for k in ('stage_id', 'candidate_id', 'run_directory', 'phase',
                                     'completed_native_fit')}
    start.update(qualification_only=True, iteration_offset=0, attempt=failure['attempt'] + 1,
                 adaptive_checks_resume=ending['event_hash'])
    for altered in (dict(phase='fitting'), dict(iteration_offset=40),
                    dict(qualification_only=False), dict(attempt=1),
                    dict(run_directory='other'), dict(completed_native_fit={})):
        with pytest.raises(ValueError, match='previous failed qualification'):
            study._append_event(snapshot.study_directory, 'candidate_started', start | altered)
    assert study._load_events(snapshot.study_directory)[-1] == ending
