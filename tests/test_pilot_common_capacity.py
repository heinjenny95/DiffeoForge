"""Complete-field CP demand, oversized shared bases and preserved approvals."""
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest

from diffeoforge import pilot_common_capacity as capacity


def test_composed_demand_counts_local_additions_without_doubling_refinements(monkeypatch):
    from diffeoforge import guided_feedback

    def ref(name):
        return dict(directory=name, candidate_id='fit')
    def field(number, mode=None, parent=None):
        return SimpleNamespace(attachment_comparison=dict(controls=dict(count=number),
            refinement=dict(initialization=mode, reference=ref(parent)) if mode else {}))
    rows = dict(base=field(200), local=field(201, 'residual', 'base'),
                second=field(75, 'residual', 'local'),
                refined=field(300, 'nested', 'base'),
                continued=field(201, 'learned', 'local'))
    rows['continued'].attachment_comparison['regional_objective'] = dict(version='test')
    monkeypatch.setattr(guided_feedback, 'verify_reference', lambda r: rows[r['directory']])
    assert capacity.count(ref('local')) == 401
    assert capacity.count(ref('second')) == 476
    assert capacity.count(ref('refined')) == 300
    assert capacity.count(ref('continued')) == 401
    rows['base'].attachment_comparison['refinement'] = dict(
        initialization='residual', reference=ref('second'))
    with pytest.raises(ValueError, match='Cyclic'):
        capacity.count(ref('second'))


def test_demand_rejects_an_unapproved_or_different_cohort_reference(monkeypatch):
    from diffeoforge import guided_feedback
    from diffeoforge import reference_guided_pilot as guided

    ref = dict(directory='accepted', candidate_id='fit')
    base = SimpleNamespace(origin='cohort', visual_reviews={'fit': True})
    accepted = SimpleNamespace(origin='cohort', visual_reviews={'fit': False},
                                attachment_comparison={'controls': {'count': 400}})
    monkeypatch.setattr(guided_feedback, 'verify_reference',
                        lambda r: base if r['directory'] == 'base' else accepted)
    monkeypatch.setattr(guided, 'record', lambda p: dict(origin=p.origin))
    value = dict(protocol=dict(reference=dict(ref, directory='base')),
                 reviews=[dict(ref, filename='animal.vtk')])
    with pytest.raises(ValueError, match='accepted'):
        capacity.demand(value)
    accepted.visual_reviews['fit'] = True
    accepted.origin = 'other'
    with pytest.raises(ValueError, match='cohort'):
        capacity.demand(value)


@pytest.mark.parametrize("current, expected", [(125, 188), (1500, 2000), (2000, 2000)])
def test_shared_step_rounds_up_and_respects_the_pilot_ceiling(monkeypatch, current, expected):
    from diffeoforge import guided_feedback

    base = SimpleNamespace(attachment_comparison=dict(controls=dict(count=current)))
    monkeypatch.setattr(guided_feedback, "verify_reference", lambda _: base)
    monkeypatch.setattr(capacity, "demand", lambda _: {"animal.vtk": 3100})
    value = dict(protocol=dict(reference=dict(candidate_id="fit")), reviews=[])
    step = capacity.describe(value)
    assert step["version"] == capacity.STEP_VERSION and step["target_count"] == expected
    assert step["available"] == (current < expected)
    if step["available"]:
        capacity.validate(step, value)
    else:
        with pytest.raises(ValueError, match="bound accepted"):
            capacity.validate(step, value)


def test_native_basis_adds_the_whole_demand_without_the_old_fifty_percent_ceiling():
    from diffeoforge.guided_density import extend

    old = np.array([[x, y, z] for x in (0., 1.) for y in (0., 1.) for z in (0., 1.)])
    dense = extend(old, .2, target_count=41)
    assert len(dense) == 41 and np.array_equal(dense[:len(old)], old)
    with pytest.raises(ValueError, match='too large'):
        extend(old, .2, target_count=2001)


def test_sparse_lattice_can_fill_a_bounded_shared_basis_without_crowding():
    from diffeoforge.guided_density import extend
    from diffeoforge.reference_control_density import InsufficientLattice, _augment
    from diffeoforge.reference_fit_search import control_grid

    bounds = (0., 2., 0., 1., 0., .7)
    original, _ = control_grid(bounds, target=300)
    candidates, _ = control_grid(bounds, target=2000)
    with pytest.raises(InsufficientLattice):
        _augment(original, candidates, .16, target_count=2000)
    dense = extend(original, .16, target_count=2000)
    assert dense.shape == (2000, 3) and np.array_equal(dense[:len(original)], original)
    assert np.array_equal(extend(original, .16, target_count=2000), dense)
    assert np.array_equal(extend(original, .16, target_count=480),
                          _augment(original, candidates, .16, target_count=480))
    for i in range(len(original), len(dense)):
        assert np.min(np.linalg.norm(dense[i] - dense[:i], axis=1)) >= .25 * .16
    dense[-1] = -1.
    assert np.all(extend(original, .16, target_count=2000)[-1] >= 0.)
    with pytest.raises(InsufficientLattice):
        extend(original, 10., target_count=2000)


def test_impossible_grid_is_reported_before_preparation_without_changing_spacing(monkeypatch):
    ref = dict(directory='fit', candidate_id='fit',
               values=dict(initial_control_point_spacing=10.))
    value = dict(protocol=dict(reference=ref), reviews=[dict(ref, filename='a.vtk')])
    monkeypatch.setattr(capacity, 'describe', lambda *args, **kwargs: dict(
        current_controls=2, target_count=2000, protocol=value['protocol'], available=True))
    monkeypatch.setattr(capacity, 'points', lambda _: np.array([[0., 0., 0.], [1., 1., 1.]]))
    blocked = capacity.choice(value, 'a.vtk')
    assert blocked['mode'] == 'stalled' and not blocked['available']
    assert blocked['retained_reference']['target'] == 'a.vtk'
    assert 'sufficiently separated' in blocked['reason']
    assert ref['values']['initial_control_point_spacing'] == 10.


def _legacy_trial(current, value, target, monkeypatch, *, seed=None):
    """Recreate a pre-change request only at dispatch, then use normal verification."""
    from diffeoforge import pilot_common_model
    from diffeoforge import reference_guided_pilot as guided

    request = capacity.describe(value, grow=False, incremental=False)
    with monkeypatch.context() as old_policy:
        old_policy.setattr(capacity, "describe", lambda _: request)
        choice = capacity.choice(value, target, reference=seed)
    with monkeypatch.context() as legacy:
        legacy.setattr(pilot_common_model, "preview", lambda *a, **k: choice)
        return guided.next_action(current.study_directory, 'adaptive_common_continue',
                                  'guided-varifold')


def test_fresh_capacity_is_shared_after_explicit_adoption_and_keeps_each_saved_field(
        tmp_path, monkeypatch):
    from test_guided_pilot import approve, run_batch
    from test_reviewed_start_progress import selected_local_after_common_failure

    from diffeoforge import guided_strategy, pilot_common_model, pilot_form_progress
    from diffeoforge import reference_guided_pilot as guided
    from diffeoforge.config import load_config
    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_pca import read_deformetrica_momenta

    local, current = selected_local_after_common_failure(tmp_path, monkeypatch)
    value = pilot_form_progress.marker(current)
    hardest = guided.record(local)['target']
    # Classification-only fixture: emulate a composed field's measured demand.
    # The field binding/approvals/basis preparation and adoption are real paths.
    monkeypatch.setattr(capacity, 'demand', lambda v: {
        r['filename']: 480 if r['filename'] == hardest else 200 for r in v['reviews']})
    protected = {p: sha256_file(p) for p in local.study_directory.rglob('*') if p.is_file()}
    child = _legacy_trial(current, value, hardest, monkeypatch)
    assert child.candidates[0].attempts == 0 and not child.visual_reviews
    assert child.attachment_comparison['controls']['count'] == 480
    assert child.attachment_comparison['iterations'] == 120
    description = guided_strategy.state(child)["common_capacity_start"]
    assert "original template" in description and "approved individual fit" in description
    assert not child.attachment_comparison.get('refinement')
    assert pilot_form_progress.marker(child) == value
    config = load_config(child.candidates[0].config_path)
    assert 'initial_momenta' not in config['model']['deformation']
    assert guided_strategy.state(child)['common_recovery']['mode'] == 'prepared'
    folders = set(child.study_directory.parent.iterdir())
    with pytest.raises(ValueError, match='Complete or resolve|already prepared'):
        guided.next_action(child.study_directory, 'adaptive_common_continue', 'guided-varifold')
    assert set(child.study_directory.parent.iterdir()) == folders
    accepted = approve(run_batch(child, monkeypatch, capped=True))
    assert pilot_form_progress.marker(accepted) == value
    from diffeoforge.pilot_common_start import prepare

    hypothetical = deepcopy(value)
    row = guided._approved_record(accepted, 'guided-varifold')
    hypothetical['reviews'] = [row if r['filename'] == hardest else r
                               for r in hypothetical['reviews']]
    selected, policy = prepare(current, hypothetical)
    assert policy['controls'] == 480 and policy['required_controls'] == 480
    assert selected['protocol']['reference']['directory'] == str(accepted.study_directory)
    adopted = guided.next_action(accepted.study_directory, 'adaptive_adopt_common_model',
                                 'guided-varifold')
    assert pilot_form_progress.marker(adopted)['reviews'] == value['reviews']
    assert adopted.attachment_comparison['controls']['sha256'] == (
        accepted.attachment_comparison['controls']['sha256'])
    assert adopted.attachment_comparison['controls']['count'] == 480
    refinement = adopted.attachment_comparison['refinement']
    assert refinement['initialization'] == 'nested'
    cp = np.loadtxt(adopted.study_directory / adopted.attachment_comparison['controls']['copy'])
    old = np.loadtxt(adopted.study_directory / refinement['source_controls']['copy'])
    weights = read_deformetrica_momenta(adopted.study_directory / refinement['momenta']['copy'],
                                       allow_singleton=True)
    previous = read_deformetrica_momenta(
        adopted.study_directory / refinement['source_momenta']['copy'], allow_singleton=True)
    assert np.array_equal(cp[:len(old)], old)
    assert np.array_equal(weights[:, :len(old)], previous)
    assert not weights[:, len(old):].any()
    assert all(sha256_file(p) == digest for p, digest in protected.items())
    # A new common phase with the same individual counts keeps the active grid
    # when there is no failed shared test on this branch.
    from diffeoforge import reference_calibration_study as study

    fixture_state = deepcopy(guided.record(current)['strategy'])
    for key in ('common_capacity_request', 'common_diagnosis_test', 'common_basis_step',
                'baseline', 'anchor', 'optimization', 'common_model_step'):
        fixture_state.pop(key, None)
    fixture_state['form_progress'] = dict(value, stage='forms')
    fixture_state['control_basis'] = value['protocol']['reference']
    previous_ref = dict(directory=str(current.study_directory),
        manifest_sha256=sha256_file(current.study_directory / study.STUDY_MANIFEST))
    fixture_state['previous'] = previous_ref
    source, _ = guided._origin(current.study_directory)
    info = guided.record(current)
    other = next(r['filename'] for r in value['reviews'] if r['filename'] != hardest)
    first = guided._batch(source, previous=None, phase='refine', target=other,
        methods=('varifold',), values=value['protocol']['reference']['values'],
        approved=info['approved'], history=[*info['history'],
        dict(previous_ref, outcome='prospective_capacity_fixture')],
        spent=info['screen_trials_spent'], strategy=fixture_state, goal='weight')
    first = approve(run_batch(first, monkeypatch))
    with monkeypatch.context() as pending:
        pending.setattr(pilot_common_model, '_saved', lambda *a: [])
        initial_common = guided.next_action(first.study_directory, 'adaptive_form_model_check',
                                            'guided-varifold')
    assert initial_common.attachment_comparison['controls']['count'] == 120
    assert guided.record(initial_common)['target'] == hardest
    assert initial_common.attachment_comparison['iterations'] == 120
    request = guided.record(child)['strategy']['common_capacity_request']
    tampered = deepcopy(request)
    tampered['target_count'] -= 1
    with pytest.raises(ValueError, match='bound accepted'):
        capacity.validate(tampered, value)
    assert request['version'] == capacity.VERSION and 'bounded' not in request


def test_oversized_composed_request_prepares_once_then_requires_review_and_adoption(
        tmp_path, monkeypatch):
    from test_guided_pilot import approve, run_batch
    from test_reviewed_start_progress import selected_local_after_common_failure

    from diffeoforge import guided_strategy, pilot_common_projection, pilot_form_progress
    from diffeoforge import reference_calibration_study as study
    from diffeoforge import reference_guided_pilot as guided

    local, current = selected_local_after_common_failure(tmp_path, monkeypatch)
    value = pilot_form_progress.marker(current)
    hardest = guided.record(local)['target']
    # Emulate only the total across multiple approved residual fields.
    monkeypatch.setattr(capacity, 'demand', lambda v: {
        r['filename']: 2400 if r['filename'] == hardest else 200 for r in v['reviews']})
    choice = guided_strategy.state(current)['common_recovery']
    assert choice['mode'] == 'capacity' and choice['available']
    step = choice['capacity_request']
    assert step['version'] == capacity.STEP_VERSION
    assert step['current_controls'] == 120 and step['target_count'] == 180
    assert step['required_controls'] == 2400 and 'bounded' not in step
    capacity.validate(step, value)
    for edited in (dict(step, target_count=2000), dict(step, grow=False),
                   dict(step, version=capacity.VERSION)):
        with pytest.raises(ValueError, match='bound accepted'):
            capacity.validate(edited, value)
    # Already-prepared bounded contracts must still reopen and require adoption.
    request = capacity.describe(value, grow=False, incremental=False)
    assert request['bounded'] and request['version'] == capacity.BOUNDED_VERSION
    assert request['required_controls'] == 2400 and request['target_count'] == 2000
    for edited in (dict(request, target_count=2400), dict(request, target_count=1999),
                   dict(request, required_controls=2000), dict(request, bounded=False)):
        with pytest.raises(ValueError, match='bound accepted'):
            capacity.validate(edited, value)
    child = _legacy_trial(current, value, hardest, monkeypatch, seed=choice['reference'])
    child = study.load_reference_calibration_study(child.study_directory)
    assert child.attachment_comparison['controls']['count'] == 2000
    assert child.attachment_comparison['iterations'] == 120
    assert not child.visual_reviews and not child.candidates[0].attempts
    assert guided_strategy.state(child)['common_recovery']['mode'] == 'prepared'
    complete = run_batch(child, monkeypatch, capped=True)
    assert guided_strategy.state(complete)['common_recovery']['mode'] == 'review'
    accepted = approve(complete)
    # The next specimen may itself have a composed fit. Explicit adoption must
    # prepare a check on the new basis before any transfer can refer to it.
    original_offer = pilot_common_projection.offer

    def offer(snapshot, *args, **kwargs):
        if snapshot.study_directory == accepted.study_directory and kwargs.get('target') != hardest:
            pytest.fail('A transfer cannot bind a pending basis revision')
        return original_offer(snapshot, *args, **kwargs)

    monkeypatch.setattr(pilot_common_projection, 'offer', offer)
    assert guided_strategy.state(accepted)['common_recovery']['mode'] == 'adopt'
    assert pilot_form_progress.marker(accepted) == value
    next_check = guided.next_action(accepted.study_directory, 'adaptive_adopt_common_model',
                                    'guided-varifold')
    revised = pilot_form_progress.marker(next_check)
    assert revised['reviews'] == value['reviews']
    assert next_check.attachment_comparison['controls']['sha256'] == (
        accepted.attachment_comparison['controls']['sha256'])
    assert guided.record(next_check)['target'] != hardest
    assert not next_check.visual_reviews and not next_check.candidates[0].attempts
    stalled = capacity.choice(revised, hardest,
                              reference=revised['protocol']['reference'])
    assert stalled['mode'] == 'stalled' and not stalled['available']
    with pytest.raises(ValueError, match='already at the 2,000-point'):
        capacity.apply(dict(strategy={}), stalled)
