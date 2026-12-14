"""A refined QC grid must not change the next controlled experiment."""

import copy
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_adaptive_residual_basis import parent as parent
from test_pilot_adaptive_native import contract_for, declare

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import pilot_probe_frame as frames
from diffeoforge import reference_calibration_study as study
from diffeoforge import regional_joint_surface, regional_pilot
from diffeoforge.mesh import sha256_file


def _arm(case, purpose, basis=None):
    root = case.tmp / purpose
    root.mkdir()
    for name in ("source.vtk", "target.vtk"):
        shutil.copyfile(case.tmp / name, root / name)
    seed = dict(
        field_sha256="a" * 64,
        reference=case.ref,
        control_points_path=str(case.inputs.control_points_path),
        control_count=len(case.cp),
        basis_sha256=native.basis_sha256(case.cp),
        movement_width=0.4,
        red_errors={"R0": 0.2, "R1": 0.2},
    )
    contract = dict(contract_for(seed, case.marks), probe_profile=policy.STABLE_PROBES)
    marker = declare(case, contract, seed, purpose)
    marker["plan"]["initialization"] = "zero_residual"
    marker["ledger"] = str(case.tmp / "ledger")
    if basis:
        marker.update(basis_source=basis, parent_basis_sha256=basis["sha256"])
    inputs = dict(
        template=dict(copy="source.vtk", sha256=sha256_file(root / "source.vtk")),
        subjects=[
            dict(filename="target.vtk", copy="target.vtk", sha256=sha256_file(root / "target.vtk"))
        ],
    )
    values = dict(deformation_kernel_width=0.2 if basis else 0.4)
    manifest = dict(inputs=inputs, plan=dict(baseline_effective_values=values))
    record = dict(refinement=dict(reference=case.ref), guided=copy.deepcopy(case.info))
    return root, manifest, record


@pytest.fixture
def comparison(parent, monkeypatch):
    parent.recipe["joint_surface"] = regional_joint_surface.VERSION
    root, manifest, record = _arm(parent, "baseline_probe")
    first = regional_pilot.bind(root, manifest, record)
    regional_pilot.verify(root, manifest, first)
    child = root / study.STUDY_MANIFEST
    child.write_text(json.dumps(dict(attachment_comparison=first)))
    binding = dict(study_directory=str(root), child_manifest_sha256=sha256_file(child))
    arm = dict(status="completed", plan=adaptive.marker(first)["plan"], binding=binding)
    state = SimpleNamespace(stages=[arm])
    monkeypatch.setattr(adaptive, "_context", lambda _: (parent.tmp / "ledger", state, {}))
    monkeypatch.setattr(study, "_verify_manifest", lambda path: json.loads(
        (path / study.STUDY_MANIFEST).read_bytes()))
    # A rejected baseline has new QC evidence. The automatic and protected
    # starting materials must both come from its prepared inputs instead.
    parent.info["strategy"]["previous"] = dict(
        directory=str(root), manifest_sha256=sha256_file(child)
    )
    monkeypatch.setattr(study, "load_reference_calibration_study",
                        lambda *_: pytest.fail("Looked up a later QC grid"))
    return parent, first, arm


def test_same_grid_endpoints_protection_and_patch_order_across_all_three_arms(comparison):
    case, first, _ = comparison
    reference = json.loads(Path(first["regional_objective"]["manifest"]).read_bytes())
    basis = None
    for purpose in ("cp_probe", "motion_probe"):
        root, manifest, record = _arm(case, purpose, basis)
        current = regional_pilot.bind(root, manifest, record)
        regional_pilot.verify(root, manifest, current)
        plan = json.loads(Path(current["regional_objective"]["manifest"]).read_bytes())
        plan["residual"]["control_coverage"] = None
        assert plan == reference
        expected = first["refinement"]["parent_evaluation"]
        assert current["refinement"]["parent_evaluation"] == expected
        row = current["controls"]
        actual = adaptive._basis(root / row["copy"], row["spacing"])
        if basis:
            assert basis["basis_sha256"] == actual["basis_sha256"]
        else:
            assert actual["count"] > len(case.cp)
        basis = actual


@pytest.mark.parametrize("change", ["baseline", "uncompleted", "seed", "marks", "patch", "grid"])
def test_reject_stale_or_changed_experiment(comparison, change):
    case, first, arm = comparison
    _, _, record = _arm(case, "cp_probe")
    if change == "baseline":
        arm["binding"]["child_manifest_sha256"] = "c" * 64
    elif change == "uncompleted":
        arm["status"] = "reserved"
    elif change == "seed":
        adaptive.marker(record)["plan"]["seed"]["field_sha256"] = "b" * 64
    elif change == "marks":
        record["guided"]["feedback"]["regions"].reverse()
    else:
        frame = frames.baseline(record)
        altered = copy.deepcopy(frame.objective)
        if change == "patch":
            altered["objects"].reverse()
        else:
            altered["residual"]["original_source_grid"]["sha256"] = "0" * 64
        with pytest.raises(ValueError, match="starting material"):
            frame.verify(first, altered)
        return
    with pytest.raises(ValueError, match="baseline"):
        frames.baseline(record)


def test_legacy_arms_do_not_require_new_baseline_evidence():
    mark = dict(contract=dict(probe_profile=policy.WIDE_PROBES), plan=dict(purpose="motion_probe"))
    assert frames.baseline(dict(guided=dict(strategy=dict(adaptive_fit=mark)))) is None
