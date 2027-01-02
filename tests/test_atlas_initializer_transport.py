"""The CUDA scheduling choice belongs to the serial handoff, never the atlas."""

import copy
import json
import logging
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from test_pilot_cohort_handoff import handoff  # noqa: F401
from test_pilot_transport_kernel import _Tensor, engine  # noqa: F401
from test_reference_adaptive_calibration import setup_search
from test_reference_atlas_handoff import preserved  # noqa: F401

from diffeoforge import reference_atlas_handoff as atlas
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_production as prod
from diffeoforge.config import ConfigurationError, load_config, validate_schema
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_checkpoint_schedule import new_run_config
from diffeoforge.runs import prepare_run, verify_prepared_run


def _cuda(config):
    config["runtime"].update(
        device="cuda", precision="float64", production_profile=prod.PROFILE,
        kernel_backend="keops", processes=1,
        launcher=dict(type="wsl", distribution="Example", executable="/bin/deformetrica"),
    )
    config["model"]["deformation"]["use_rk2"] = True
    return config


@pytest.fixture
def serial(preserved):  # noqa: F811
    config, path, *_ = preserved
    return _cuda(new_run_config(config)), path


def test_finish_retry_keeps_both_old_and_new_serial_contracts(tmp_path, monkeypatch):
    _, snapshot = setup_search(tmp_path, monkeypatch)
    root = snapshot.study_directory
    manifest = study._verify_manifest(root)
    manifest["inputs"]["full_cohort"]["subject_pattern"] = "*.vtk"
    monkeypatch.setattr(study, "load_config", lambda path: _cuda(load_config(path)))
    selected = dict.fromkeys(["attachment", "deformation", "noise", "timepoints"], "test")
    selected["attachment"] = snapshot.candidates[0].candidate_id

    def finish():
        return study._final_configuration(
            root, manifest, {**snapshot.plan.effective_values, "timepoints": 10}, selected,
            dict.fromkeys(selected, "researcher_manual"), "a" * 64, continuation_source=snapshot,
        )

    path = finish()
    marked = path.read_bytes()
    assert finish().read_bytes() == marked
    config = load_config(path)
    atlas.initialization(config).pop("initializer_transport")
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    historical = path.read_bytes()
    assert finish().read_bytes() == historical


def test_serial_binding_separate_from_joint_and_protected_on_resume(serial):
    config, path = serial
    before = prod.implementation(config), prod.fingerprint(config)
    legacy = atlas.adapter_source(config)
    assert legacy.endswith(atlas.ADAPTER)
    atlas.mark_initializer_transport(config)
    binding = atlas.initialization(config)["initializer_transport"]
    assert binding["profile"] == atlas.INITIALIZER_TRANSPORT
    assert (prod.implementation(config), prod.fingerprint(config)) == before
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    direct = atlas._direct_joint_configuration(config, path)
    validate_schema(direct)
    assert "initializer_transport" not in atlas.initialization(direct)
    assert atlas.adapter_source(direct) == ""
    atlas.initialization(direct)["initializer_transport"] = binding
    with pytest.raises(ConfigurationError):
        validate_schema(direct)
    run = prepare_run(path, run_id="serial")
    verify_prepared_run(run)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    plan = atlas.initialization(manifest["effective_config"])
    plan["completed_initialization_indices"] = list(range(len(plan["subject_labels"])))
    atlas.verify_prepared_learned_seed(run, manifest)
    assert "_df_initializer[" in atlas.adapter_source(manifest["effective_config"])
    plan.pop("initializer_transport")
    with pytest.raises(ConfigurationError, match="saved handoff"):
        atlas.verify_prepared_learned_seed(run, manifest)
    plan["initializer_transport"] = copy.deepcopy(binding)
    adapter = run / "engine/sitecustomize.py"
    body = adapter.read_text(encoding="utf-8")
    adapter.write_text(body.replace(atlas._INDIVIDUAL_FLOW_CALL, "pass"), encoding="utf-8")
    for artifact in manifest["protected_artifacts"]:
        if artifact["path"] == "engine/sitecustomize.py":
            artifact["sha256"] = sha256_file(adapter)
    with pytest.raises(ConfigurationError, match="initializer transport"):
        atlas.verify_prepared_learned_seed(run, manifest)
    binding["source_sha256"] = "0" * 64
    with pytest.raises(ConfigurationError, match="initializer transport"):
        atlas.adapter_source(config)


def test_unmarked_legacy_and_ineligible_projects_keep_their_transport(serial):
    config, _ = serial
    legacy = atlas.adapter_source(config)
    for key, value in (("processes", 2), ("device", "cpu"), ("kernel_backend", "torch")):
        other = copy.deepcopy(config)
        other["runtime"][key] = value
        atlas.mark_initializer_transport(other)
        assert atlas.adapter_source(other) == legacy
    plan = atlas.initialization(config)
    plan["pilot_indices"] = list(range(len(plan["subject_labels"])))
    atlas.mark_initializer_transport(config)
    assert "initializer_transport" not in plan


def test_only_unfinished_non_pilot_rows_use_private_flow(
    serial, engine, monkeypatch, tmp_path,  # noqa: F811
):
    config, _ = serial
    atlas.mark_initializer_transport(config)
    plan = atlas.initialization(config)
    labels = plan["subject_labels"]
    remaining = sorted(set(range(len(labels))) - set(plan["pilot_indices"]))
    restored = sorted(plan["pilot_indices"] + remaining[:-1])
    atlas.configure_resume(config, tmp_path, generation=SimpleNamespace(indices=restored))
    assert plan["completed_initialization_indices"] == restored
    changed = remaining[-1]
    calls = []

    class Exponential:
        dense_mode = shoot_is_modified = False
        use_rk2_for_shoot = use_rk2_for_flow = True
        number_of_time_points = 2
        initial_template_points = {"landmark_points": _Tensor((9235, 3), 1)}
        control_points_t = momenta_t = [_Tensor((175, 3), 1)] * 2
        kernel = engine.kernel

        def flow(self):
            calls.append("joint")

        flow.__module__ = "_df_production"

    class Model:
        exponential = Exponential()
        fixed_effects = {"momenta": np.ones((len(labels), 2, 3))}

        def get_momenta(self):
            return self.fixed_effects["momenta"]

    class Gradient:
        def __init__(self, **settings):
            self.__dict__.update(settings)
            self.current_iteration = 0

        def _get_parameters(self):
            return self.statistical_model.get_momenta().copy()

        def _dump_state_file(self):
            Path(self.state_file).write_bytes(self.current_parameters.tobytes())

        def update(self):
            model = self.statistical_model
            model.exponential.flow()
            if len(self.dataset.subject_ids) == 1:
                calls.append(self.dataset.subject_ids)
                assert model.exponential is not Model.exponential
                assert model.freeze_template and model.freeze_control_points
                model.get_momenta()[:] = 2

    engine.reduce.return_value = _Tensor((9235, 3), 2)
    monkeypatch.setitem(sys.modules, "deformetrica.support", SimpleNamespace(utilities=None))
    exec(atlas.adapter_source(config), {
        "_df_ga": Gradient, "_df_os": os, "_df_tempfile": tempfile, "_df_logging": logging,
        "_df_log": logging.getLogger("test.serial"),
    })
    model = Model()
    estimator = Gradient(
        statistical_model=model,
        dataset=SimpleNamespace(
            subject_ids=labels, deformable_objects=[None] * len(labels), times=[None] * len(labels),
        ),
        max_iterations=2, convergence_tolerance=1e-4, initial_step_size=0.01,
        scale_initial_step_size=True, max_line_search_iterations=10, line_search_shrink=0.5,
        line_search_expand=1.2, print_every_n_iters=1, save_every_n_iters=5,
        output_dir=str(tmp_path), state_file=str(tmp_path / "state.p"),
    )
    estimator.update()
    assert calls == [[labels[changed]], "joint"]
    assert engine.reduce.call_count == 2
    assert all(c.kwargs["backend"] == "GPU_2D" for c in engine.reduce.call_args_list)
    assert "flow" not in vars(model.exponential)
    np.testing.assert_array_equal(model.get_momenta()[changed], 2)
    np.testing.assert_array_equal(np.delete(model.get_momenta(), changed, axis=0), 1)
