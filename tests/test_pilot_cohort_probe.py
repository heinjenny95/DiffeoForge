"""Paired diagnostic qualification with public geometry and a synthetic native worker."""

from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from test_guided_pilot import approve, origin, run_batch
from test_pilot_common_projection import Controller, synthetic_evidence

from diffeoforge import anatomy_retention, anatomy_retention_sources, guided_feedback
from diffeoforge import pilot_cohort_probe as probe
from diffeoforge import pilot_common_projection as projection
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.config import load_config
from diffeoforge.mesh import sha256_file


@pytest.fixture
def case(tmp_path, monkeypatch):
    subject = approve(run_batch(guided.prepare(origin(tmp_path).study_directory), monkeypatch),
                      "guided-varifold")
    ref = guided_feedback.reference(subject, "guided-varifold")
    template = anatomy_retention_sources._template(subject)
    monkeypatch.setattr(anatomy_retention_sources, "_surface", lambda *_: (template, None))
    return dict(approved=ref, basis=ref, seed=ref, values=ref["values"], cancel=Event())


def test_matched_original_probe_has_one_start_per_setting_and_bound_qc(case, tmp_path, monkeypatch):
    from diffeoforge import ordinary_field_quality, runs

    requests, progress, checks = [], [], []

    class Native(Controller):
        def run(self, **kwargs):
            requests.append(self.request)
            self.request.verify_launch_inputs()
            super().run(**kwargs)
            run = self.request.destination
            (run / "logs").mkdir()
            (run / "logs/convergence.csv").write_text(
                "iteration,log_likelihood,attachment,regularity\n0,-12,-12,0\n12,-8,-7,-1\n")
            (run / "result.json").write_text('{"status":"completed","duration_seconds":4}')
            return SimpleNamespace(interrupted=False, completed=True)

    def verify(root, run, stage, data, *, budget):
        assert stage == "original" and budget == 12
        return synthetic_evidence(root, run, stage, data)

    def compare(ref, path, digest, **kw):
        checks.append((ref, kw["stage"]))
        return dict(status="regression", rows=[], anatomical_approval=False)

    monkeypatch.setattr(projection, "_evidence", verify)
    monkeypatch.setattr(projection, "_check_numerics",
                        lambda *_: dict(passed=False, new_intersection_faces=2))
    monkeypatch.setattr(ordinary_field_quality, "qualify",
                        lambda *_a, **_kw: dict(numerical_selection_suitable=True))
    monkeypatch.setattr(runs, "run_status",
                        lambda _: dict(status="completed", result=dict(status="completed")))
    monkeypatch.setattr(anatomy_retention, "_compare_approved_source", compare)
    opts = dict(case, factory=Native, progress=progress.append)
    root = tmp_path / "short"
    first = probe.run_probe(root, **opts)
    assert first["iterations"] == 12 and first["seconds"] == 4
    assert first["numerical_checks"] == dict(passed=False, new_intersection_faces=2)
    assert first["retention"]["status"] == "regression" and first["diagnostic_only"]
    assert checks == [(case["approved"], "original")] and progress
    assert probe.ready(root) and first == probe.run_probe(root, **opts, cached_only=True)
    assert first == probe.run_probe(root, **opts)
    summary = {k: v for k, v in case.items() if k != "cancel"}
    summary["region_hash"] = probe._canonical_hash([])
    with monkeypatch.context() as fast:
        fast.setattr(probe, "_inputs", lambda *a: pytest.fail("rebuilt the diagnostic"))
        assert first == probe.cached_summary(root, **summary)
        with pytest.raises(ValueError, match="areas"):
            probe.cached_summary(root, **dict(summary, region_hash="changed"))
        with pytest.raises(ValueError, match="references"):
            probe.cached_summary(root, **dict(summary, seed=None))
    assert len(requests) == 1
    finer = guided.adjusted_values(case["values"], "detail", conservative=True)
    with pytest.raises(ValueError, match="settings"):
        probe.run_probe(root, **dict(opts, values=finer))
    other = tmp_path / "finer"
    second = probe.run_probe(other, **dict(opts, values=finer))
    assert second["run_directory"] != first["run_directory"] and len(requests) == 2
    for folder in (root, other):
        cfg = load_config(folder / "projection.yaml")
        assert cfg["input"]["directory"] == str(folder / "original")
        assert cfg["optimization"]["max_iterations"] == 12
        assert cfg["optimization"]["freeze_control_points"]
        assert cfg["optimization"]["freeze_template"]
        assert sha256_file(folder / "controls.txt") == sha256_file(root / "controls.txt")
        assert sha256_file(folder / "momenta.txt") == sha256_file(root / "momenta.txt")
    assert cfg["model"]["attachment"]["kernel_width"] == finer["attachment_kernel_width"]
    Path(first["path"]).write_text("replaced mesh")
    with pytest.raises(ValueError, match="reconstruction"):
        probe.run_probe(root, **opts, cached_only=True)
    with pytest.raises(ValueError, match="reconstruction"):
        probe.cached_summary(root, **summary)
    (root / "controls.txt").write_text("different grid")
    with pytest.raises(ValueError, match="input"):
        probe.cached_summary(root, **summary)
    assert len(requests) == 2


def test_invalid_or_cancelled_pairs_never_start(case, tmp_path):
    root = tmp_path / "absent"
    opts = dict(case, factory=lambda _: pytest.fail("launched a native run"))
    with pytest.raises(ValueError, match="completed evidence"):
        probe.run_probe(root, **opts, cached_only=True)
    with pytest.raises(ValueError, match="attachment width"):
        probe.run_probe(root, **dict(opts, values=dict(case["values"], deformation_kernel_width=2)))
    with pytest.raises(ValueError, match="own direct field"):
        probe.run_probe(root, **dict(opts, seed=dict(case["seed"], target="different.vtk")))
    case["cancel"].set()
    with pytest.raises(InterruptedError):
        probe.run_probe(root, **opts)
    assert not root.exists()


def test_zero_start_and_live_cancel(case, tmp_path):
    received = Event()
    root = tmp_path / "zero"

    class Cancelling(Controller):
        def request_cancel(self):
            received.set()
            return True

        def run(self, *, event_callback=None):
            self.request.verify_launch_inputs()
            case["cancel"].set()
            assert received.wait(3)
            return SimpleNamespace(interrupted=True)

    with pytest.raises(InterruptedError):
        probe.run_probe(root, **dict(case, seed=None, factory=Cancelling))
    assert not probe.ready(root)
    assert "initial_momenta" not in load_config(root / "projection.yaml")["model"]["deformation"]
    assert not (root / "momenta.txt").exists()
    before, state = probe.previous_projection(root)
    assert state == "missing"
    case["cancel"].clear()
    received.clear()
    with pytest.raises(InterruptedError):
        probe.run_probe(root, **dict(case, seed=None, factory=Cancelling))
    after, state = probe.previous_projection(root)
    assert state == "missing" and after != before
    case["cancel"].clear()
    probe.study._write_json(root / "last-projection-attempt.json", dict(name=before.name),
                            overwrite=True)
    with pytest.raises(ValueError, match="terminal"):
        probe.run_probe(root, **dict(case, seed=None, factory=Cancelling))


def test_source_witnesses_are_shared_only_within_the_pair(case, monkeypatch):
    seen = []
    real = anatomy_retention_sources.approved_source

    def derive(ref, stop):
        seen.append(ref)
        return real(ref, stop)

    monkeypatch.setattr(anatomy_retention_sources, "approved_source", derive)
    ref, cancel = case["approved"], case["cancel"]
    with probe.paired_measurements():
        source = probe._source(ref, cancel)
        assert probe._source(dict(ref), cancel) is source and len(seen) == 1
    with probe.paired_measurements():
        assert probe._source(ref, cancel) is not source and len(seen) == 2
        journal = Path(ref["directory"]) / probe.study.STUDY_EVENTS
        with journal.open("a", encoding="utf-8") as handle:
            handle.write("\n")
        with pytest.raises(ValueError, match="changed"):
            probe._source(ref, cancel)


def test_baseline_measurements_are_reusable_but_marks_and_surface_are_rechecked(
        tmp_path, monkeypatch):
    from test_anatomy_retention import marks, surface

    original = surface(tmp_path, "original.vtk")
    approved = surface(tmp_path, "approved.vtk", .25)
    proposed = surface(tmp_path, "proposed.vtk", .15)
    stages = (anatomy_retention_sources._stage("approved", approved),
              anatomy_retention_sources._stage("common", proposed))
    cache, calls = {}, []
    regions = marks(original)[:1]

    def distances(*args):
        calls.append(args[2])
        return {(None, "p95"): (1., 1.)}, ()

    def measure(areas):
        return anatomy_retention.assess_stages("original", original, areas, stages,
                                               _approved_distances=cache)

    monkeypatch.setattr(anatomy_retention, "_distances", distances)
    assert measure(regions) == measure(regions)
    assert len(calls) == 3
    measure([])
    assert len(calls) == 5
    approved.path.write_bytes(original.path.read_bytes())
    with pytest.raises(ValueError, match="changed"):
        measure(regions)


def test_early_native_guard_rejection_vetoes_even_without_intersections(tmp_path, monkeypatch):
    from test_anatomy_retention import surface

    from diffeoforge import mesh_filter_worker, ordinary_field_quality
    from diffeoforge.reference_ordinary_guard import DECLARATION

    mesh = surface(tmp_path, "source.vtk")
    cfg = dict(project=dict(parameter_provenance=dict(finite_accepted_guard=DECLARATION)))
    data = dict(assets=dict(template=dict(copy=mesh.path.name)), regions=[])
    ref = dict(target="original.vtk")
    endpoint = dict(path=str(mesh.path), sha256=mesh.sha256,
                    approved_reference=ref, template_sha256=mesh.sha256)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/convergence.csv").write_text(
        "iteration,log_likelihood,attachment,regularity\n0,-12,-12,0\n1,-8,-7,-1\n")
    (tmp_path / "result.json").write_text('{"status":"completed","duration_seconds":3}')
    monkeypatch.setattr(projection, "_evidence", lambda *a, **k: endpoint)
    monkeypatch.setattr(mesh_filter_worker, "run_mesh_filter", lambda *a, **k: dict(faces=[]))
    monkeypatch.setattr(ordinary_field_quality, "qualify", lambda *a, **k: dict(
        numerical_selection_suitable=False, temporal_grid_stable=False))
    monkeypatch.setattr(probe, "_source", lambda *_: ())
    monkeypatch.setattr(anatomy_retention, "_compare_approved_source",
                        lambda *a, **k: dict(status="comparable"))
    result = probe._assess(tmp_path, tmp_path, cfg, data, Event(), lambda *_: None)
    checks = result["numerical_checks"]
    assert result["iterations"] == 1 and result["retention"]["status"] == "comparable"
    assert checks["new_intersection_faces"] == 0 and checks["passed"] is False
    assert checks["fixed_field_quality"]["temporal_grid_stable"] is False
