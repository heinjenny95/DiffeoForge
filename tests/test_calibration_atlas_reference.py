"""Calibration metrics must never reopen an untrusted or stale atlas path."""

import json
import shutil
from pathlib import Path, PureWindowsPath

import pytest
from test_reference_pca import _completed_reference_run

from diffeoforge import reference_calibration_metrics as calibration
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata
from diffeoforge.runs import _inventory_outputs


def _seal(run):
    result_path = run / "result.json"
    result = json.loads(result_path.read_bytes())
    (run / "output-inventory.json").unlink()
    result["outputs"] = _inventory_outputs(run)
    result_path.write_text(json.dumps(result), encoding="utf-8")


@pytest.fixture
def local(tmp_path):
    run = _completed_reference_run(tmp_path / "timepoints-01" / "runs")
    output = run / "output"
    atlas = next(output.glob("*__Template_*.vtk"))
    nested = output / "Unterordner Ä" / atlas.name
    nested.parent.mkdir()
    atlas.rename(nested)
    _seal(run)
    return run, nested, calibration.collect_reference_calibration_run_metrics(run)


def test_manifest_binds_exact_output_and_keeps_runtime_path_for_other_consumers(local):
    run, atlas, measured = local
    evidence = measured.as_manifest()
    assert Path(measured.atlas_path) == atlas
    assert evidence["atlas_path"] == atlas.relative_to(run / "output").as_posix()
    assert evidence["atlas_sha256"] == sha256_file(atlas)
    assert str(run) not in json.dumps(evidence)


def test_legacy_windows_and_posix_paths_bind_local_inventory_only(local):
    run, atlas, measured = local
    tail = atlas.relative_to(run.parent.parent.parent)
    for old in (str(PureWindowsPath("Z:/stale", *tail.parts)), f"/old/{tail.as_posix()}"):
        legacy = measured.as_manifest()
        legacy.pop("atlas_sha256")
        legacy["atlas_path"] = old
        first = calibration.CalibrationAtlas(run, legacy)
        second = calibration.CalibrationAtlas(run, measured.as_manifest())
        assert calibration.atlas_rms_distance(first, second) == 0


@pytest.mark.parametrize("damage", [
    "ambiguous", "inventory", "relative_without_hash", "wrong_hash", "old_wrong_output",
    "wrong_candidate", "wrong_folder", "escape", "replaced_and_resealed", "missing",
])
def test_no_guessing_or_fallback_for_unbound_atlas(local, damage):
    run, atlas, measured = local
    evidence = measured.as_manifest()
    if damage == "ambiguous":
        shutil.copyfile(atlas, run / "output" / atlas.name)
        _seal(run)
        evidence.pop("atlas_sha256")
        evidence["atlas_path"] = str(atlas)
    elif damage == "inventory":
        with (run / "output-inventory.json").open("ab") as stream:
            stream.write(b"\n")
    elif damage == "relative_without_hash":
        evidence.pop("atlas_sha256")
    elif damage == "wrong_hash":
        evidence["atlas_sha256"] = "0" * 64
    elif damage == "old_wrong_output":
        evidence.pop("atlas_sha256")
        evidence["atlas_path"] = str(atlas.with_name("another.vtk"))
    elif damage == "wrong_candidate":
        evidence.pop("atlas_sha256")
        evidence["atlas_path"] = str(atlas).replace("timepoints-01", "timepoints-02")
    elif damage == "wrong_folder":
        evidence["atlas_path"] = atlas.name
    elif damage == "escape":
        evidence["atlas_path"] = "../output/" + evidence["atlas_path"]
    elif damage == "replaced_and_resealed":
        original = read_vtk_polydata(atlas)
        atlas.unlink()
        write_vtk_polydata(
            atlas, tuple((x + 1, y, z) for x, y, z in original.vertices), original.triangles,
        )
        _seal(run)
    elif damage == "missing":
        atlas.unlink()
    source = calibration.CalibrationAtlas(run, evidence)
    with pytest.raises(ConfigurationError):
        calibration.atlas_rms_distance(source, source)
