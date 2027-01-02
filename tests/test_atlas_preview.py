"""Joint display taps read only a selected, already-computed accepted deformation."""

import ast
import hashlib
import json
import os
import time
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
import yaml
from test_pilot_live_frames import _run
from test_pilot_preview_assets import _Tensor
from test_reference_atlas_handoff import completed_joint_pilot as completed_joint_pilot
from test_reference_tolerance_continuation import (
    NATIVE_TOLERANCE_STOP,
    _execute_tolerance_fixture,
    _run_hashes,
)
from test_runs import write_run_config

from diffeoforge.atlas_preview_assets import ATLAS_SOURCE, GRID_ATLAS_SOURCE
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file, write_vtk_polydata
from diffeoforge.pilot_live_frames import ATLAS_VERSION, prepare, read_frame, release
from diffeoforge.pilot_preview_configuration import (
    ASSET,
    ATLAS_DECLARATION,
    GRID_ATLAS_DECLARATION,
    extend_engine_files,
    mark,
    mark_atlas,
    resume_adapter,
)
from diffeoforge.reference_atlas_handoff import choose_direct_joint_start
from diffeoforge.runs import prepare_resume_run, prepare_run, verify_prepared_run


def _joint_config(*, frozen=False):
    return dict(
        project=dict(parameter_provenance={}),
        runtime=dict(processes=1),
        optimization=dict(method="gradient_ascent", freeze_template=frozen),
        output=dict(checkpoint_mode="compact_convergence_export"),
    )


@pytest.mark.parametrize("frozen", [False, True])
def test_explicit_joint_declaration_preserves_prior_configs_and_optimizer(frozen):
    config = _joint_config(frozen=frozen)
    original = {"sitecustomize.py": b"# prior observer\n", "model.xml": b"unchanged"}
    assert extend_engine_files(config, 3, original) is original
    before = json.dumps(config["optimization"])
    mark(config, {"attachment_comparison": {"guided": {"phase": "joint"}},
                  "inputs": {"subjects": ["a", "b", "c"]}})
    assert config["project"]["parameter_provenance"]["pilot_live_preview"] == GRID_ATLAS_DECLARATION
    rendered = extend_engine_files(config, 3, original)
    assert rendered[ASSET] == GRID_ATLAS_SOURCE
    assert rendered["sitecustomize.py"].startswith(original["sitecustomize.py"])
    assert rendered["model.xml"] == original["model.xml"]
    assert json.dumps(config["optimization"]) == before
    config["project"]["parameter_provenance"]["pilot_live_preview"] = dict(ATLAS_DECLARATION)
    assert extend_engine_files(config, 3, original)[ASSET] == ATLAS_SOURCE

    single = _joint_config()
    mark_atlas(single)
    assert extend_engine_files(single, 1, original)[ASSET] == GRID_ATLAS_SOURCE
    single["runtime"]["processes"] = 2
    assert extend_engine_files(single, 1, original) is original
    del single["project"]["parameter_provenance"]
    mark_atlas(single)
    assert single["project"] == {}


def _joint_run(path, *, version=ATLAS_VERSION, source=ATLAS_SOURCE):
    vertices = _run(path, version=version)
    engine = path / "engine"
    (engine / ASSET).write_bytes(source)
    mesh = path / "input/second.vtk"
    write_vtk_polydata(mesh, vertices + 2, np.array([[0, 1, 4]]), title="Second")
    names = ("target.vtk", "second.vtk")
    dataset = engine / "data_set.xml"
    dataset.write_text("<data_set>" + "".join(
        f'<subject id="{name}"><visit><filename object_id="surface">'
        f'../input/{name}</filename></visit></subject>' for name in names
    ) + "</data_set>", encoding="utf-8")
    model = engine / "model.xml"
    model.write_text(model.read_text(encoding="utf-8").replace(
        '<object id="other">', '<object id="other">'
        '<deformable-object-type>Landmark</deformable-object-type>'), encoding="utf-8")
    manifest = path / "manifest.json"
    data = json.loads(manifest.read_bytes())
    data["inputs"].append(dict(role="subject", staged_path="input/second.vtk"))
    data["protected_artifacts"] = [
        dict(path=f.relative_to(path).as_posix(), sha256=sha256_file(f))
        for folder in (path / "input", engine) for f in folder.iterdir()
    ]
    manifest.write_text(json.dumps(data), encoding="utf-8")
    (path / "manifest.sha256").write_text(f"{sha256_file(manifest)}  manifest.json\n")
    runtime = ModuleType("atlas_preview_runtime")
    ast.parse(source.decode(), feature_version=(3, 8))
    exec(compile(source, ASSET, "exec"), runtime.__dict__)
    publisher = runtime.Publisher(engine)
    return vertices, runtime, publisher


def _fake_estimator(vertices, runtime, publisher):
    targets = [object(), object()]
    copies, calls = [], []
    template = np.vstack((np.zeros((2, 3)), vertices + 1))

    def tensor(array):
        return _Tensor(array, copies)

    class Atlas:
        name = "DeterministicAtlas"
        number_of_processes = 1

        @staticmethod
        def _deform_and_compute_attachment_and_regularity(*args):
            flow, target = args[0], args[7]
            index = targets.index(target)
            calls.append(index)
            flow.endpoint = tensor(template + index + 10)
            flow.control_points_t = [tensor(np.ones((512, 3)) * index)]
            return 5., -2.

    class Gradient:
        def _evaluate_model_fit(self, parameters, with_grad=False):
            model = self.statistical_model
            for target, in self.dataset.deformable_objects:
                assert model._deform_and_compute_attachment_and_regularity(
                    model.exponential, {"landmark_points": tensor(template)},
                    None, None, None, None, None, target, None) == (5., -2.)
            if parameters.get("error"):
                raise RuntimeError("native error")
            return parameters["value"], -3., {}

    runtime._attach(publisher, Gradient, Atlas)
    estimator = Gradient()
    estimator.current_parameters = {"value": 7.}
    estimator.current_iteration = 8
    estimator.dataset = SimpleNamespace(
        subject_ids=publisher.subjects,
        deformable_objects=[[target] for target in targets],
    )
    estimator.statistical_model = Atlas()
    estimator.statistical_model.template = SimpleNamespace(object_list=[
        SimpleNamespace(type="landmark", get_number_of_points=lambda: 2),
        SimpleNamespace(type="surfacemesh", get_number_of_points=lambda: len(vertices)),
    ])
    flow = SimpleNamespace(flow_is_modified=False, shoot_is_modified=False)
    flow.get_template_points = lambda: {"landmark_points": flow.endpoint}
    estimator.statistical_model.exponential = flow
    return estimator, calls, copies


def _wait(publisher):
    end = time.monotonic() + 5
    while publisher.busy and time.monotonic() < end:
        time.sleep(.005)
    assert not publisher.busy


@pytest.mark.parametrize("index", [0, 1])
def test_joint_selected_subject_and_moving_template_come_from_same_accepted_fit(tmp_path, index):
    vertices, runtime, publisher = _joint_run(tmp_path)
    binding = prepare(tmp_path, "a" * 32, subject_index=index)
    assert binding.subjects == ("target.vtk", "second.vtk")
    assert binding.target.path.name == binding.subjects[index]
    estimator, calls, copies = _fake_estimator(vertices, runtime, publisher)
    publisher._load()
    parameters = estimator.current_parameters
    # A proposal, even with numerically identical values, is not an accepted point.
    estimator._evaluate_model_fit(parameters)
    estimator._evaluate_model_fit(dict(parameters), with_grad=True)
    assert not copies and publisher.ready is not None
    assert estimator._evaluate_model_fit(parameters, with_grad=True) == (7., -3., {})
    _wait(publisher)
    frame = read_frame(binding, 7)
    assert frame.iteration == 8 and frame.phase == "joint"
    assert frame.target is binding.target
    np.testing.assert_array_equal(frame.template.vertices, vertices[binding.indices] + 1)
    np.testing.assert_array_equal(frame.fit.vertices, vertices[binding.indices] + 1 + index + 10)
    np.testing.assert_array_equal(frame.controls, np.ones((128, 3)) * index)
    assert copies == [len(binding.indices), len(binding.indices), 128]
    assert calls == [0, 1] * 3  # exactly one native deformation per target/evaluation
    assert publisher.next_frame > time.monotonic() + 10
    assert read_frame(binding, 8) is None
    other = prepare(tmp_path, "b" * 32, subject_index=1 - index)
    release(binding)
    assert read_frame(other, -1) is None
    assert publisher._request()["subject_index"] == 1 - index
    # A stale frame must not be relabelled, even if a request id is reused.
    old_id = prepare(tmp_path, "b" * 32, subject_index=index)
    with np.load(binding.folder / "frame.npz") as archive:
        data = dict(archive)
    data["id"] = np.asarray(old_id.identifier, dtype="U32")
    data["subject_index"] = np.asarray(1 - index, dtype=np.int64)
    np.savez(binding.folder / "frame.npz", **data)
    assert read_frame(old_id, -1) is None


@pytest.mark.parametrize(("version", "digest"), [
    ("pilot-live-preview-v3", "238f6e4978ed4f1dcf98187db3875ee60ed7cab2a7a8c88b8941233b7da31ea0"),
    ("pilot-live-preview-v4", "2017c0eb7614d65b3e4998eee2f52ea61032a5ba1e85b2efb8e2970e4ecc786c"),
])
def test_sealed_joint_preview_still_reads_and_resumes_with_original_publisher(
    tmp_path, version, digest,
):
    config = _joint_config()
    config["project"]["parameter_provenance"]["pilot_live_preview"] = {"version": version}
    rendered = extend_engine_files(config, 2, {})
    source = rendered[ASSET]
    assert hashlib.sha256(source).hexdigest() == digest
    protected = [{"path": "engine/" + ASSET, "sha256": digest}]
    assert resume_adapter(config, 2, "", protected) == rendered["sitecustomize.py"].decode()
    mark_atlas(config)
    assert resume_adapter(config, 2, "", protected) == ""
    vertices, runtime, publisher = _joint_run(tmp_path, version=version, source=source)
    binding = prepare(tmp_path, "e" * 32, subject_index=1)
    estimator, _, _ = _fake_estimator(vertices, runtime, publisher)
    publisher._load()
    estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    _wait(publisher)
    assert read_frame(binding, -1).iteration == 8


@pytest.mark.parametrize("final_subject", [0, 1])
def test_joint_preview_recovers_when_every_first_trial_is_rejected(tmp_path, final_subject):
    vertices, runtime, publisher = _joint_run(tmp_path)
    original = prepare(tmp_path, "a" * 32, subject_index=0)
    estimator, calls, copies = _fake_estimator(vertices, runtime, publisher)
    publisher._load()
    estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    _wait(publisher)
    assert read_frame(original, -1).iteration == 8
    release(original)
    other = prepare(tmp_path, "b" * 32, subject_index=1)
    publisher._load()
    release(other)
    selected = prepare(tmp_path, "c" * 32, subject_index=final_subject)
    assert read_frame(selected, -1) is None
    calls.clear()
    copies.clear()
    estimator._df_sg_pending = True
    # Model the writer still busy at the start of the next search. Its
    # late frame belongs to the retired request and must be discarded.
    publisher.next_frame = 0
    estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    estimator._df_sg_preview()
    _wait(publisher)
    assert not copies
    assert read_frame(selected, -1) is None
    calls.clear()
    publisher.busy = True
    seen = []
    for iteration in range(9, 15):
        publisher.next_frame = 0
        for attempt in (1, 2):
            publisher.next_poll = 0
            estimator._df_sg_preview = None
            proposal = dict(estimator.current_parameters)
            estimator._evaluate_model_fit(proposal, with_grad=True)
            if attempt == 1:
                # The optimizer drops this callback on its next trial.
                if iteration == 9:
                    publisher.busy = False
                _wait(publisher)
                continue
            estimator.current_parameters = proposal
            estimator.current_iteration = iteration
            if estimator._df_sg_preview is not None:
                estimator._df_sg_preview()
            _wait(publisher)
        frame = read_frame(selected, seen[-1] if seen else 8)
        if frame is not None:
            assert frame.iteration == iteration
            np.testing.assert_array_equal(frame.controls, np.full((128, 3), final_subject))
            seen.append(iteration)
    assert seen == [10, 11, 12, 13, 14]
    assert calls == [0, 1] * 12
    assert copies == [len(selected.indices), len(selected.indices), 128] * len(seen)


def test_safeguarded_trials_publish_only_the_committed_derivative(tmp_path):
    vertices, runtime, publisher = _joint_run(tmp_path)
    binding = prepare(tmp_path, "d" * 32, subject_index=1)
    estimator, _, copies = _fake_estimator(vertices, runtime, publisher)
    estimator._df_sg_pending = True
    for accepted in (False, True):
        publisher._load()
        trial = dict(estimator.current_parameters)
        estimator._evaluate_model_fit(trial, with_grad=True)
        assert not copies
        if accepted:
            estimator.current_iteration += 1
            estimator.current_parameters = trial
        estimator._df_sg_preview()
        _wait(publisher)
    assert read_frame(binding, 8).iteration == 9


@pytest.mark.parametrize("defect", [None, "marker", "subject", "template", "controls"])
def test_initializer_requires_exact_fixed_subject_then_joint_resets_counter(tmp_path, defect):
    vertices, runtime, publisher = _joint_run(tmp_path)
    binding = prepare(tmp_path, "c" * 32, subject_index=1)
    estimator, _, copies = _fake_estimator(vertices, runtime, publisher)
    full_dataset = estimator.dataset
    selected = 0 if defect == "subject" else 1
    estimator.dataset = SimpleNamespace(
        subject_ids=[publisher.subjects[selected]],
        deformable_objects=[full_dataset.deformable_objects[selected]],
    )
    estimator._df_individual_initialization = defect != "marker"
    estimator.statistical_model.freeze_template = defect != "template"
    estimator.statistical_model.freeze_control_points = defect != "controls"
    publisher._load()
    estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    _wait(publisher)
    frame = read_frame(binding, -1)
    if defect:
        assert frame is None and not copies
        return
    assert frame.phase == "initialization" and frame.iteration == 8
    assert frame.target.path.name == "second.vtk"
    assert read_frame(binding, 1, after_phase="joint") is None
    np.testing.assert_array_equal(frame.fit.vertices, vertices[binding.indices] + 1 + 1 + 10)
    estimator.dataset = full_dataset
    estimator._df_individual_initialization = False
    estimator.statistical_model.freeze_template = False
    estimator.current_iteration = 1
    publisher.next_frame = 0
    publisher._load()
    estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    _wait(publisher)
    joint = read_frame(binding, frame.iteration, after_phase=frame.phase)
    assert joint.iteration == 1 and joint.phase == "joint"
    assert read_frame(binding, 1, after_phase="joint") is None


@pytest.mark.parametrize("failure", ["native", "order", "nan", "closed", "expired", "changed"])
def test_joint_rejects_stale_incomplete_or_failed_observations(tmp_path, failure):
    vertices, runtime, publisher = _joint_run(tmp_path)
    binding = prepare(tmp_path, "a" * 32)
    estimator, _, copies = _fake_estimator(vertices, runtime, publisher)
    publisher._load()
    if failure == "order":
        estimator.dataset.subject_ids = tuple(reversed(publisher.subjects))
    elif failure == "nan":
        estimator.current_parameters["value"] = np.nan
    elif failure == "closed":
        release(binding)
    elif failure == "expired":
        os.utime(publisher.request_path, (0, 0))
    elif failure == "changed":
        prepare(tmp_path, "b" * 32, subject_index=1)
    if failure == "native":
        estimator.current_parameters["error"] = True
        with pytest.raises(RuntimeError, match="native error"):
            estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    else:
        estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    _wait(publisher)
    assert not copies and not (binding.folder / "frame.npz").exists()


def test_joint_reader_requires_bound_order_and_valid_selection(tmp_path):
    _joint_run(tmp_path)
    for invalid in (False, -1, 2):
        with pytest.raises(ValueError, match="available preview specimen"):
            prepare(tmp_path, "a" * 32, subject_index=invalid)
    manifest = tmp_path / "manifest.json"
    doc = json.loads(manifest.read_bytes())
    doc["inputs"].reverse()
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    (tmp_path / "manifest.sha256").write_text(f"{sha256_file(manifest)}  manifest.json\n")
    with pytest.raises(ValueError, match="subject order"):
        prepare(tmp_path, "a" * 32)


def test_joint_preview_accepts_both_atlas_handoffs_without_changing_model(completed_joint_pilot):
    source = completed_joint_pilot.final_config_path
    direct = choose_direct_joint_start(source, enabled=True)
    baseline = prepare_run(direct, run_id="baseline")
    for mode, path in (("individual", source), ("direct", direct)):
        digest = sha256_file(path)
        run = prepare_run(path, run_id=mode, desktop_preview=True)
        manifest = verify_prepared_run(run)
        assert sha256_file(path) == digest
        assert (run / "engine" / ASSET).read_bytes() == GRID_ATLAS_SOURCE
        for name in ("model.xml", "data_set.xml", "optimization_parameters.xml"):
            assert (run / "engine" / name).read_bytes() == (baseline / "engine" / name).read_bytes()
        binding = prepare(run, "a" * 32, subject_index=1)
        assert binding.subject_index == 1 and len(binding.subjects) > 1
        assert verify_prepared_run(run) == manifest


@pytest.mark.parametrize("enabled", [False, True])
def test_joint_resume_rebinds_only_a_declared_protected_publisher(tmp_path, monkeypatch, enabled):
    source_path = write_run_config(tmp_path)
    config = yaml.safe_load(source_path.read_text(encoding="utf-8"))
    config["optimization"]["max_iterations"] = 1600
    ratios = dict(attachment_kernel_width=.1, deformation_kernel_width=.1,
                  initial_control_point_spacing=.1, noise_std=.05)
    config["project"]["parameter_provenance"] = dict(
        profile="advanced", scale_reference="template_bounding_box_diagonal",
        ratios=ratios, sources=dict.fromkeys(ratios, "absolute_override"),
    )
    source_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    source = prepare_run(source_path, run_id="source", desktop_preview=enabled)
    _execute_tolerance_fixture(source, monkeypatch, NATIVE_TOLERANCE_STOP, 211)
    before = _run_hashes(source)
    successor = prepare_resume_run(
        source, run_id="continued", additional_iterations=300, after_tolerance=True,
    )
    assert before == _run_hashes(source)
    manifest = verify_prepared_run(successor)
    assert manifest["effective_config"]["optimization"]["max_iterations"] == 511
    adapter = (successor / "engine/sitecustomize.py").read_bytes()
    assert adapter.count(b"from pilot_preview_runtime import install") == int(enabled)
    binding = prepare(successor, "a" * 32, subject_index=1)
    if not enabled:
        assert binding is None
        return
    assert binding.subjects == ("subject-a.vtk", "subject-b.vtk")
    assert resume_adapter(
        manifest["effective_config"], 2, "unchanged",
        [{"path": "engine/" + ASSET, "sha256": "a" * 64}],
    ) == "unchanged"
    assert verify_prepared_run(successor) == manifest
    (successor / "engine" / ASSET).write_bytes(b"changed")
    with pytest.raises(ConfigurationError, match="checksum mismatch"):
        verify_prepared_run(successor)
