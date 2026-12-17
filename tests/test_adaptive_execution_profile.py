"""Adaptive execution identity with synthetic configurations and journals only."""

import copy
import json

import pytest
from test_adaptive_surface_precision import action as declaration
from test_adaptive_surface_precision import seal_runtime
from test_pilot_adaptive_run import action as action
from test_pilot_iterative_runner import _two_surfaces
from test_reference_finite_accepted_guard import config_fixture

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as runner
from diffeoforge import reference_guided_pilot as guided
from diffeoforge import reference_surface_gather as surface
from diffeoforge.config import ConfigurationError, validate_schema
from diffeoforge.reference_finite_accepted_guard import DECLARATION as GUARD
from diffeoforge.reference_varifold import CURRENT_PROFILE, PROFILE


def _seed(monkeypatch, *, device="cuda", kernel="keops", method="varifold"):
    inspect = native.inspect_start

    def verified(*args):
        field = inspect(*args)
        field["config"]["runtime"] = dict(device=device, kernel_backend=kernel)
        field["reference"]["method"] = method
        return field

    monkeypatch.setattr(native, "inspect_start", verified)


@pytest.mark.parametrize("device,kernel,method,legacy", [
    ("cpu", "keops", "varifold", False), ("cuda", "torch", "varifold", False),
    ("cuda", "keops", "current", True), ("cuda", "keops", "varifold", True),
])
def test_unqualified_or_legacy_action_has_no_new_key(
    action, monkeypatch, device, kernel, method, legacy,
):
    _seed(monkeypatch, device=device, kernel=kernel, method=method)
    action.seed["method"] = method
    action.arguments["methods"] = (method,)
    prepare = action.prepare_search if legacy else action.prepare_iterative
    # Inspect the newly sealed request before the fixture's Varifold-only batch.
    monkeypatch.setattr(guided, "_batch", lambda **args: args["strategy"]["adaptive_fit"])
    mark = prepare(action.arguments)
    assert "execution_profile" not in mark["contract"]
    assert "execution_profile" not in policy.load_ledger(mark["ledger"]).contract
    with pytest.raises(ValueError, match="execution profile"):
        policy._contract(dict(mark["contract"], execution_profile=PROFILE if legacy else "other"))


def test_new_current_action_preserves_the_full_objective(action, monkeypatch):
    _seed(monkeypatch, method="current")
    action.seed["method"] = "current"
    action.arguments["methods"] = ("current",)
    monkeypatch.setattr(guided, "_batch", lambda **args: args["strategy"]["adaptive_fit"])
    mark = action.prepare_iterative(action.arguments)
    assert mark["contract"]["execution_profile"] == CURRENT_PROFILE
    assert "global_limits" not in mark["contract"]
    assert policy.load_ledger(mark["ledger"]).contract == mark["contract"]


def test_missing_profile_cannot_reserve_even_one_iteration(action, monkeypatch):
    _seed(monkeypatch)
    snapshot = action.prepare_iterative(action.arguments)
    mark = runner.marker(snapshot.attachment_comparison)
    assert mark["contract"]["execution_profile"] == PROFILE
    root = snapshot.study_directory
    # The isolated batch fixture deliberately writes only historical runtime markers.
    with pytest.raises(ConfigurationError, match="execution profile"):
        runner.authorize_launch(root, json.loads((root / "study.json").read_bytes()),
                                snapshot.candidates[0].candidate_id)
    state = policy.load_ledger(mark["ledger"])
    assert not state.held and not state.spent and not action.launches


def test_all_arms_and_extension_reuse_sealed_execution_profile(action, monkeypatch):
    _seed(monkeypatch)
    batch = guided._batch

    def prepared(**kwargs):
        snapshot = batch(**kwargs)
        mark = runner.marker(snapshot.attachment_comparison)
        assert mark["contract"]["execution_profile"] == PROFILE
        path = snapshot.candidates[0].config_path
        config = json.loads(path.read_bytes())
        config["project"]["parameter_provenance"].update(
            execution_profile=PROFILE, finite_accepted_guard=GUARD, regional_fit={"test": True},
        )
        config["runtime"].update(device="cuda", kernel_backend="keops")
        config["model"] = dict(attachment=dict(type="varifold"))
        config["optimization"]["method"] = "lbfgs"
        path.write_text(json.dumps(config))
        return snapshot

    monkeypatch.setattr(guided, "_batch", prepared)
    first = _two_surfaces(action, monkeypatch)
    result = runner.run(action.Runner(first.study_directory))
    view = runner.presentation(result)
    assert view["spent"] == 600 and view["extension"]["iterations"] == 300
    extra = runner.prepare_extension(result, view["extension"])
    ledger, state, context = runner._context(runner.marker(extra.attachment_comparison))
    assert state.contract.pop("execution_profile") == PROFILE
    with pytest.raises(ValueError, match="verified 600-iteration parent"):
        runner._verify_extension_parent(ledger, state, context)
    assert sum(action.launches) == 600


@pytest.mark.parametrize("method,profile,other", [
    ("varifold", PROFILE, "current"), ("current", CURRENT_PROFILE, "varifold"),
])
def test_cuda_requires_explicit_consistent_profile_even_for_v4(tmp_path, method, profile, other):
    config = config_fixture(tmp_path)
    config["runtime"].update(device="cuda", kernel_backend="keops",
                             launcher=dict(type="wsl", distribution="Ubuntu",
                                           executable="/bin/deformetrica"))
    config["model"]["attachment"]["type"] = method
    legacy = declaration(policy.ITERATIVE_PROBES)
    record = copy.deepcopy(legacy)
    record["guided"]["strategy"]["adaptive_fit"]["contract"]["execution_profile"] = profile
    before = copy.deepcopy(config)
    surface.prepare_candidate(config, record)
    validate_schema(config)
    assert surface.validate_execution_profile(config) == profile
    surface.prepare_candidate(before, legacy)
    assert surface.validate_execution_profile(before) is None
    with pytest.raises(ConfigurationError, match="execution profile"):
        surface.validate_candidate(config, legacy)
    with pytest.raises(ConfigurationError, match="execution profile"):
        surface.validate_candidate(before, record)
    for path, value in (
        (("runtime", "device"), "cpu"), (("runtime", "precision"), "float32"),
        (("runtime", "kernel_backend"), "torch"), (("model", "attachment", "type"), other),
        (("optimization", "freeze_template"), False),
        (("project", "parameter_provenance", "execution_profile"), "other"),
        (("project", "parameter_provenance", "surface_gather"), surface.DECLARATION),
    ):
        changed = copy.deepcopy(config)
        item = changed
        for key in path[:-1]:
            item = item[key]
        item[path[-1]] = value
        with pytest.raises(ConfigurationError):
            validate_schema(changed)
        with pytest.raises(ConfigurationError, match="execution profile"):
            surface.validate_candidate(changed, record)


def test_guarded_field_keeps_worker_receipt_in_inventory_and_prefix_identity(tmp_path):
    from test_reference_guarded_field import fixture, record

    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_guarded_field import bind_original_control_points
    from diffeoforge.reference_python_child_isolation import DECLARATION as ISOLATION

    data, _, _ = fixture(tmp_path)
    config = data.run_report.manifest["effective_config"]
    config.update(runtime=dict(device="cuda", kernel_backend="keops", precision="float64"),
                  model=dict(attachment=dict(type="varifold")))
    config["project"]["parameter_provenance"].update(
        execution_profile=PROFILE, surface_gather=surface.DOUBLE_GATHER,
        python_child_isolation=ISOLATION,
    )
    with pytest.raises(ValueError, match="execution evidence"):
        bind_original_control_points(data)
    receipt = seal_runtime(tmp_path)
    with pytest.raises(ValueError, match="sealed in the output inventory"):
        bind_original_control_points(data)
    data.run_report.inventory.append(record(tmp_path / "output", receipt))
    bound = bind_original_control_points(data)
    assert bound.source_hashes["output/" + receipt.name] == sha256_file(receipt)
    receipt.write_bytes(receipt.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Guard evidence changed"):
        bind_original_control_points(data)
