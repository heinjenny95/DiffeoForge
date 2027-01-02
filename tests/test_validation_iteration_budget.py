"""Study runs must obey the frozen cap even when the source atlas has none."""

import json
import pickle
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
import yaml
from test_reference_validation import _calibrated_project
from test_runs import abandon_prepared_run, write_run_config

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_template_robustness as templates
from diffeoforge import reference_validation_study as validation
from diffeoforge.analysis.reference_convergence_visualization import (
    detect_reference_stop_evidence,
)
from diffeoforge.config import ConfigurationError, load_config
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_stop import (
    DEFORMETRICA_CONVERGENCE,
    GRADIENT_CONVERGENCE,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    atlas_iteration_limit,
    independent_policy,
    stop_policy,
)
from diffeoforge.reference_morphospace_native import adapter_source
from diffeoforge.reference_runtime import launcher_identity
from diffeoforge.runs import prepare_resume_run, prepare_run, recover_run, verify_prepared_run

UNLIMITED = stop_policy(MORPHOSPACE_STABILITY, unlimited_iterations=True)
STUDIES = [validation, holdout, templates]


@pytest.fixture(scope="module")
def atlas(tmp_path_factory):
    source = _calibrated_project(tmp_path_factory.mktemp("bounded-studies"))
    config = load_config(source)
    config["project"]["atlas_stop"] = UNLIMITED
    unbounded = source.with_name("unbounded.yaml")
    unbounded.write_text(yaml.safe_dump(config), encoding="utf-8")
    return unbounded


def _check_bound(config, limit, tolerance):
    assert atlas_iteration_limit(config) == limit
    assert config["optimization"]["convergence_tolerance"] == tolerance
    assert not adapter_source(config, ["a", "b"])


def test_validation_budget_reaches_native_optimizer_and_keeps_stop_evidence(atlas, tmp_path):
    source = load_config(atlas)
    tolerance = source["optimization"]["convergence_tolerance"]
    snapshot = validation.create_reference_validation_study(
        atlas, tmp_path / "study", resample_count=1, maximum_iterations=10,
    )
    manifest = json.loads((snapshot.study_directory / validation.VALIDATION_MANIFEST).read_bytes())
    assert manifest["maximum_iterations"] == 10
    for run in snapshot.runs:
        _check_bound(load_config(run.config_path), 10, tolerance)
    assert atlas_iteration_limit(load_config(atlas)) is None

    prepared = prepare_run(snapshot.runs[0].config_path, run_id="bounded")
    config = verify_prepared_run(prepared)["effective_config"]
    _check_bound(config, 10, tolerance)
    xml = ElementTree.parse(prepared / "engine" / "optimization_parameters.xml")
    assert xml.findtext("max-iterations") == "10"
    assert float(xml.findtext("convergence-tolerance")) == tolerance
    for message, iteration, expected in (
        ("Tolerance threshold met", 4, "tolerance_threshold"),
        ("", 10, "maximum_iterations"),
    ):
        evidence = detect_reference_stop_evidence(
            message, final_iteration=iteration, maximum_iterations=atlas_iteration_limit(config),
        )
        assert evidence.signal == expected


@pytest.mark.parametrize("policy", [
    UNLIMITED, stop_policy(ITERATION_TARGET),
    independent_policy(DEFORMETRICA_CONVERGENCE, unlimited_iterations=True),
    independent_policy(GRADIENT_CONVERGENCE, unlimited_iterations=True),
])
def test_independent_studies_do_not_inherit_joint_stopping(atlas, tmp_path, policy):
    source = load_config(atlas)
    source["project"]["atlas_stop"] = policy
    common = dict(
        config_directory=tmp_path, cohort_directory=tmp_path / "subjects",
        template_copy=tmp_path / "template.vtk",
    )
    refined = validation._validation_configuration(
        source, root=tmp_path, run_id="width-refined", finalist_values={},
        template_diagonal=1, maximum_iterations=10, **common,
    )
    frozen = holdout._holdout_configuration(
        source, control_points_copy=tmp_path / "points.txt", finalist_id="trained",
        maximum_iterations=20, **common,
    )
    arm = templates._arm_configuration(
        source, config_directory=tmp_path, subjects_directory=tmp_path / "subjects",
        template_path=tmp_path / "start.vtk", arm_id="baseline", maximum_iterations=30,
    )
    for config, limit in ((refined, 10), (frozen, 20), (arm, 30)):
        _check_bound(config, limit, source["optimization"]["convergence_tolerance"])
    assert source["project"]["atlas_stop"] == policy


def _request(module, path, *, attempts=0, maximum=10, orphaned=False):
    record = {"run_id": "test", "arm_id": "test", "config_sha256": sha256_file(path)}
    manifest = {
        "maximum_iterations": maximum, "runs": [record], "arms": [record],
        "launcher": launcher_identity(load_config(path)["runtime"]["launcher"]),
    }
    state = SimpleNamespace(
        config_path=path, attempts=attempts, arm_id="test", run_id="test",
        status="orphaned" if orphaned else "failed" if attempts else "pending",
        run_directory=(path.parent / "runs" / f"attempt-{attempts:02d}") if attempts else None,
    )
    return module._launch_request(path.parent, manifest, state)


@pytest.fixture
def spec(tmp_path):
    path = write_run_config(tmp_path)
    config = load_config(path)
    config["optimization"]["max_iterations"] = 10
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


@pytest.mark.parametrize("module", STUDIES)
@pytest.mark.parametrize("maximum,policy", [(10, UNLIMITED), (9, None), (True, None)])
def test_invalid_or_unbounded_frozen_budget_is_rejected_before_launch(
    spec, module, maximum, policy,
):
    if policy:
        config = load_config(spec)
        config["project"]["atlas_stop"] = policy
        spec.write_text(yaml.safe_dump(config), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="iteration"):
        _request(module, spec, maximum=maximum)


def study_checkpoint(run, iteration):
    from diffeoforge.reference_optimizer_state import OPTIMIZER_KEY
    from diffeoforge.reference_production import active

    state = {"current_iteration": iteration}
    if iteration is not None and active(verify_prepared_run(run)["effective_config"]):
        # Host-only budget fixture. The native codec tests exercise the complete
        # payload and reject malformed fields before an optimizer can advance.
        state[OPTIMIZER_KEY] = {"iteration": iteration}
    return None if iteration is None else pickle.dumps(state)


def _interrupt(run, iteration):
    abandon_prepared_run(run, checkpoint=study_checkpoint(run, iteration))
    recover_run(run, reason="synthetic interruption", confirm_process_stopped=True)


def test_repeated_continuation_keeps_absolute_cap_instead_of_granting_new_budget(spec):
    initial = _request(validation, spec)
    run = prepare_run(initial.config_path, run_id=initial.run_id)
    assert run == initial.destination
    for attempt, iteration in enumerate((4, 8), start=1):
        _interrupt(run, iteration)
        request = _request(validation, spec, attempts=attempt)
        assert request.resume_source == run
        assert request.additional_iterations == 0
        run = prepare_resume_run(
            request.resume_source, run_id=request.run_id,
            additional_iterations=request.additional_iterations,
        )
        assert run == request.destination
        assert atlas_iteration_limit(verify_prepared_run(run)["effective_config"]) == 10
    _interrupt(run, 10)
    with pytest.raises(ConfigurationError, match="iteration"):
        _request(validation, spec, attempts=3)


@pytest.mark.parametrize("module", STUDIES)
@pytest.mark.parametrize("iteration", [None, 11])
def test_missing_or_over_budget_checkpoint_cannot_restart_a_study_run(spec, module, iteration):
    _interrupt(prepare_run(spec, run_id="attempt-01"), iteration)
    with pytest.raises(ConfigurationError, match="checkpoint|iteration"):
        _request(module, spec, attempts=1)


def test_failed_prelaunch_keeps_last_real_checkpoint(spec):
    source = prepare_run(spec, run_id="attempt-01")
    _interrupt(source, 7)
    (source.parent / "attempt-02").mkdir()
    request = _request(holdout, spec, attempts=2)
    assert request.resume_source == source
    assert request.run_id == "attempt-03"
    assert request.additional_iterations == 0


@pytest.mark.parametrize("module", STUDIES)
def test_missing_orphan_before_preparation_does_not_reset_an_earlier_budget(spec, module):
    source = prepare_run(spec, run_id="attempt-01")
    _interrupt(source, 7)
    with pytest.raises(ConfigurationError, match="missing or misplaced"):
        _request(module, spec, attempts=2)
    request = _request(module, spec, attempts=2, orphaned=True)
    assert request.resume_source == source
    assert request.run_id == "attempt-03"
    assert request.additional_iterations == 0


def test_incomplete_execution_record_never_counts_as_prelaunch_failure(spec):
    attempt = spec.parent / "runs" / "attempt-01"
    (attempt / "logs").mkdir(parents=True)
    (attempt / "logs" / "convergence.csv").write_text("iteration\n4\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="checkpoint|iteration"):
        _request(templates, spec, attempts=1)


@pytest.mark.parametrize("outcome", ["stopped_before_prepare", "prepared_not_executed"])
def test_cancellation_before_execution_does_not_consume_a_budget(atlas, tmp_path, outcome):
    snapshot = templates.create_reference_template_robustness_study(
        atlas, tmp_path / "study", start_count=2, maximum_iterations=10,
    )
    requests = []

    class CancelBeforeExecution:
        def __init__(self, request):
            requests.append(request)

        def run(self, *, event_callback=None):
            if outcome == "prepared_not_executed":
                request = requests[-1]
                prepare_run(request.config_path, run_id=request.run_id)
            return SimpleNamespace(completed=False, outcome=outcome)

    for _ in range(2):
        templates.ReferenceTemplateRobustnessRunner(
            snapshot.study_directory, controller_factory=CancelBeforeExecution,
        ).run_all()
    assert [r.run_id for r in requests] == ["attempt-01", "attempt-02"]
    assert all(r.resume_source is None for r in requests)
