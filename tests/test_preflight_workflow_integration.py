"""An approval remains usable only for the exact valid synthetic input set."""

import pytest
from test_desktop_reference_preparation_worker_controller import ROOT, _request

from diffeoforge import cli
from diffeoforge.desktop.reference_preparation_worker_controller import (
    ReferencePreparationControllerError,
    ReferencePreparationWorkerController,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.runs import verify_prepared_run


@pytest.mark.parametrize(
    ("relative_path", "original", "damaged", "diagnostic"),
    [
        ("atlas.yaml", b"0.0001", b".inf", "optimization.convergence_tolerance"),
        ("synthetic/meshes/subject-01.vtk", b"3 0 42 44", b"3 0 42 999", "out of range"),
        ("synthetic/meshes/template.vtk", b"POLYGONS 320 1280", b"POLYGONS 321 1284", "VTK"),
    ],
)
def test_invalid_inputs_block_both_clients_until_exact_restoration(
    tmp_path, capsys, relative_path, original, damaged, diagnostic
):
    request = _request(tmp_path)
    root = request.config_path.parent
    path = root / relative_path
    valid = path.read_bytes()
    assert original in valid
    path.write_bytes(valid.replace(original, damaged, 1))
    inputs = {p: sha256_file(p) for p in root.rglob("*") if p.is_file()}

    # An already reviewed plan must not mask damage between preview and publication.
    args = [str(request.config_path), "--run-id", request.run_id]
    for action in ("reference-plan", "prepare"):
        assert cli.main([action, *args]) == 2
        output = capsys.readouterr()
        assert diagnostic in output.err
        assert not request.destination.exists()
    rejected = ReferencePreparationWorkerController(request, cwd=ROOT)
    with pytest.raises(ReferencePreparationControllerError, match="no longer valid"):
        rejected.run()
    assert rejected.state == "failed"
    assert {p: sha256_file(p) for p in root.rglob("*") if p.is_file()} == inputs

    path.write_bytes(valid)
    assert cli.main(["reference-plan", *args]) == 0
    assert not request.destination.exists()
    result = ReferencePreparationWorkerController(request, cwd=ROOT).run()
    assert result.prepared_not_executed
    verify_prepared_run(request.destination)
    assert not list((request.destination / "output").iterdir())
    assert not (request.destination / "result.json").exists()
    assert sha256_file(request.approval_path) == request.expected_approval_sha256
    assert path.read_bytes() == valid
