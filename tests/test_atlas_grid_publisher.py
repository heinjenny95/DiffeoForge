"""Exercise the sealed native observer with synthetic CPU-only tensor doubles."""

import ast
import hashlib
import json
import time
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
from test_pilot_preview_assets import _request, _Tensor

from diffeoforge.atlas_preview_assets import GRID_ATLAS_SOURCE

_VERSION = "pilot-live-preview-v5"
_SINGLE_FIELDS = {
    "version", "id", "face_budget", "phase", "iteration", "subject_index",
    "template", "points", "controls",
}


@pytest.fixture
def native(tmp_path):
    module = ModuleType("atlas_grid_publisher")
    ast.parse(GRID_ATLAS_SOURCE.decode(), feature_version=(3, 8))
    exec(compile(GRID_ATLAS_SOURCE, "pilot_preview_runtime.py", "exec"), module.__dict__)
    engine = tmp_path / "engine"
    engine.mkdir()
    files = {
        "model.xml": b"""<model><template>
            <object id="fixed"><deformable-object-type>Landmark</deformable-object-type></object>
            <object id="surface">
                <deformable-object-type>SurfaceMesh</deformable-object-type></object>
            </template></model>""",
        "data_set.xml": ("<data_set>" + "".join(
            f'<subject id="s{i}"/>' for i in range(5)) + "</data_set>").encode(),
    }
    for name, data in files.items():
        (engine / name).write_bytes(data)
    (tmp_path / "manifest.json").write_text(json.dumps({
        "effective_config": {"model": {"object_id": "surface"}},
        "protected_artifacts": [
            {"path": "engine/" + name, "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in files.items()
        ],
    }))
    publisher = module.Publisher(engine)
    calls, copies, workers = [], [], []
    targets = [object() for _ in publisher.subjects]
    flow = SimpleNamespace(flow_is_modified=False, shoot_is_modified=False)
    flow.get_template_points = lambda: {"landmark_points": flow.endpoint}

    class Atlas:
        name = "DeterministicAtlas"
        number_of_processes = 1
        freeze_template = freeze_control_points = True
        exponential = flow
        vertices = 6

        @staticmethod
        def _deform_and_compute_attachment_and_regularity(*args):
            index = targets.index(args[7])
            calls.append(index)
            source = args[1]["landmark_points"].array
            fit = source + 10 * index
            count = 511 if index == 4 and flow.defect == "control count" else 512
            controls = np.arange(count * 3, dtype=np.float64).reshape(-1, 3) + index
            if index == 4 and flow.defect == "nonfinite":
                fit[2] = np.nan
            flow.endpoint = _Tensor(fit, copies)
            flow.control_points_t = [_Tensor(controls, copies)]
            return 5., -2.

    class Gradient:
        current_iteration = 8
        current_parameters = {"value": 7.}
        statistical_model = Atlas()
        dataset = SimpleNamespace(
            subject_ids=publisher.subjects, deformable_objects=[[t] for t in targets])

        def _evaluate_model_fit(self, parameters, with_grad=False):
            model = self.statistical_model
            data = np.arange((model.vertices + 2) * 3).reshape(-1, 3) + parameters["value"]
            material = {"landmark_points": _Tensor(data, copies)}
            flow.defect = parameters.get("defect")
            visits = self.dataset.deformable_objects
            if flow.defect == "missing":
                visits = visits[:-1]
            elif flow.defect == "duplicate":
                visits = visits + visits[-1:]
            for target, in visits:
                assert model._deform_and_compute_attachment_and_regularity(
                    flow, material, None, None, None, None, None, target, None) == (5., -2.)
            if flow.defect == "error":
                raise RuntimeError("native error")
            return parameters["value"], -3., {}

    module._attach(publisher, Gradient, Atlas)
    estimator = Gradient()
    estimator.statistical_model.template = SimpleNamespace(object_list=[
        SimpleNamespace(type="landmark", get_number_of_points=lambda: 2),
        SimpleNamespace(type="surfacemesh",
                        get_number_of_points=lambda: estimator.statistical_model.vertices),
    ])

    # Hold the writer so that any synchronous device transfers are observable.
    class Thread:
        def __init__(self, *, target, daemon, name):
            assert daemon
            self.target = target

        def start(self):
            workers.append(self.target)

    module.threading = SimpleNamespace(Thread=Thread)
    return SimpleNamespace(publisher=publisher, estimator=estimator, workers=workers,
                           calls=calls, copies=copies, frame=publisher.directory / "frame.npz")


def _load(native, **overrides):
    options = dict(version=_VERSION, face_budget=1600, subject_index=4)
    options.update(overrides)
    request = _request(native.publisher, **options)
    native.publisher._load()
    assert native.publisher.ready == request
    return request


@pytest.mark.parametrize("selection", [
    None, "4", [], [4, 4], [4, -1], [4, 5], [4, False], [4, 1.0], [1, 4], [4, 0, 1, 2, 3],
])
def test_rejects_malformed_or_ambiguous_grid_requests(native, selection):
    _request(native.publisher, version=_VERSION, face_budget=1600, subject_index=4,
             subject_indices=selection)
    assert native.publisher._request() is None


@pytest.mark.parametrize("subjects", [[4], [4, 2, 0, 3]])
def test_joint_grid_samples_only_committed_gradient_in_request_order(native, subjects):
    estimator = native.estimator
    size = 48_000
    estimator.statistical_model.vertices = size
    rows = list(reversed(range(size)))
    request = _load(native, face_budget=16_000, vertex_count=size,
                    indices=rows, subject_indices=subjects)
    estimator._df_sg_pending = True
    for value in (1., 2., 3.):
        # A new trial discards the previous derivative's callback.
        estimator._df_sg_preview = None
        proposal = {"value": value}
        assert estimator._evaluate_model_fit(proposal, with_grad=True) == (value, -3., {})
        assert not native.workers and not native.copies
        assert estimator._df_sg_preview is not None
    estimator.current_parameters = proposal
    estimator.current_iteration = 9
    estimator._df_sg_preview()
    assert native.calls == list(range(5)) * 3
    assert not native.copies and len(native.workers) == 1
    native.workers.pop()()
    assert native.copies == [size] + [size, 128] * len(subjects)
    assert native.frame.stat().st_size <= 8 * 1024**2
    assert native.publisher.next_frame > time.monotonic() + 10
    with np.load(native.frame, allow_pickle=False) as frame:
        assert set(frame.files) == _SINGLE_FIELDS | {"subject_indices"}
        assert frame["id"].item() == request["id"]
        assert frame["iteration"].item() == 9 and frame["phase"].item() == "joint"
        assert frame["version"].item() == _VERSION and frame["face_budget"].item() == 16_000
        assert frame["subject_index"].item() == subjects[0]
        assert frame["subject_indices"].dtype == np.int64
        np.testing.assert_array_equal(frame["subject_indices"], subjects)
        template = np.arange((size + 2) * 3).reshape(-1, 3)[2:][rows] + 3.
        np.testing.assert_array_equal(frame["template"], template)
        np.testing.assert_array_equal(frame["points"], [template + i * 10 for i in subjects])
        controls = np.arange(512 * 3).reshape(-1, 3)[np.linspace(0, 511, 128, dtype=np.int64)]
        np.testing.assert_array_equal(frame["controls"], [controls + i for i in subjects])


@pytest.mark.parametrize("phase", ["initialization", "joint"])
def test_single_subject_keeps_unstacked_frame_and_global_index(native, phase):
    estimator = native.estimator
    if phase == "initialization":
        estimator._df_individual_initialization = True
        estimator.dataset = SimpleNamespace(
            subject_ids=["s4"], deformable_objects=estimator.dataset.deformable_objects[4:])
        for selection in ([4], [4, 1]):
            _load(native, subject_indices=selection)
            estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
            assert not native.workers and not native.copies
    _load(native)
    estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    assert not native.copies
    native.workers.pop()()
    with np.load(native.frame, allow_pickle=False) as frame:
        assert set(frame.files) == _SINGLE_FIELDS
        assert frame["version"].item() == _VERSION and frame["phase"].item() == phase
        assert frame["subject_index"].item() == 4
        assert frame["points"].shape == (3, 3) and frame["controls"].shape == (128, 3)
        np.testing.assert_array_equal(frame["points"], frame["template"] + 40.)


@pytest.mark.parametrize("defect", [
    "missing", "duplicate", "alias", "control count", "nonfinite", "error", "replaced", "closed",
])
def test_incomplete_or_retired_selection_never_publishes_partial_frame(native, defect):
    estimator = native.estimator
    request = _load(native, subject_indices=[4, 0])
    estimator.current_parameters["defect"] = defect
    if defect == "alias":
        estimator.dataset.deformable_objects[2] = estimator.dataset.deformable_objects[4]
    if defect == "error":
        with pytest.raises(RuntimeError, match="native error"):
            estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    else:
        estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    if defect == "replaced":
        request["subject_indices"] = [4, 1]
        native.publisher.request_path.write_text(json.dumps(request))
    elif defect == "closed":
        (native.publisher.directory / ("stop-" + request["id"])).touch()
    for work in native.workers:
        work()
    assert not native.frame.exists()
    if defect != "nonfinite":
        assert not native.copies
