from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

from diffeoforge import __version__, cli
from diffeoforge.analysis.landmarks import read_landmark_csv
from diffeoforge.cli import main
from diffeoforge.diagnostics import DoctorCheck, DoctorReport


def test_example_passes_schema_only_validation(capsys) -> None:
    example = Path(__file__).parents[1] / "examples" / "minimal-atlas.yaml"

    return_code = main(["validate", str(example), "--schema-only"])

    captured = capsys.readouterr()
    assert return_code == 0
    assert "Configuration schema valid" in captured.out


def test_missing_config_returns_user_error(capsys, tmp_path: Path) -> None:
    return_code = main(["validate", str(tmp_path / "missing.yaml")])

    captured = capsys.readouterr()
    assert return_code == 2
    assert "does not exist" in captured.err


def test_package_module_entrypoint_exposes_the_same_cli(tmp_path: Path) -> None:
    version = subprocess.run(
        [sys.executable, "-m", "diffeoforge", "--version"],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    help_result = subprocess.run(
        [sys.executable, "-m", "diffeoforge", "--help"],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )

    assert version.returncode == 0
    assert version.stdout == f"diffeoforge {__version__}\n"
    assert version.stderr == ""
    assert help_result.returncode == 0
    assert help_result.stdout.startswith("usage: diffeoforge ")
    assert "reference-pca-stability" in help_result.stdout
    assert "modern-" not in help_result.stdout
    assert help_result.stderr == ""


def test_redirected_cli_preserves_unicode_project_paths(tmp_path: Path) -> None:
    project = tmp_path / "Trial 演示"
    project.mkdir()
    meshes = Path(__file__).parents[1] / "examples" / "synthetic" / "meshes"

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        # Reproduce Windows pipes with a legacy code page, without probing a real Docker.
        return subprocess.run(
            [sys.executable, "-m", "diffeoforge", *args],
            cwd=project,
            env={**os.environ, "PYTHONIOENCODING": "cp1252", "PATH": ""},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )

    created = run("init", str(meshes), "--units", "unitless")
    assert created.returncode == 0, created.stderr
    assert project.name in created.stdout
    assert (project / "atlas.yaml").is_file()
    assert (project / "atlas.preflight.html").is_file()

    doctor = run("doctor", "--json")
    assert doctor.returncode == 1
    assert Path(json.loads(doctor.stdout)["workspace"]) == project.resolve()

    missing = run("validate", "欠落.yaml")
    assert missing.returncode == 2
    assert "欠落.yaml" in missing.stderr


def test_package_module_entrypoint_preserves_parser_errors(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "diffeoforge", "not-a-command"],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("usage: diffeoforge ")
    assert "invalid choice: 'not-a-command'" in result.stderr


def test_package_module_can_be_imported_without_executing_cli(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import diffeoforge.__main__; print('imported')"],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert result.stdout == "imported\n"
    assert result.stderr == ""


def _check_import_force(capsys, args: list[str], output: Path, sources: tuple[Path, ...]) -> None:
    canonical = output.read_bytes()
    output.write_bytes(b"previous import")
    assert main([*args, str(output)]) == 2
    assert "will not be overwritten" in capsys.readouterr().err
    assert output.read_bytes() == b"previous import"
    assert main([*args, str(output), "--force"]) == 0
    assert output.read_bytes() == canonical
    for source in sources:
        original = source.read_bytes()
        assert main([*args, str(source), "--force"]) == 2
        assert "must not replace a source" in capsys.readouterr().err
        assert source.read_bytes() == original


def test_landmark_txt_import_cli_creates_canonical_csv(capsys, tmp_path: Path) -> None:
    meshes = tmp_path / "meshes"
    txt = tmp_path / "txt"
    meshes.mkdir()
    txt.mkdir()
    for name, offset in (("first", 0), ("second", 10)):
        (meshes / f"{name}.ply").write_text("placeholder\n", encoding="utf-8")
        (txt / f"{name}.txt").write_text(
            "[individuals]\n1\n[dimensions]\n3\n[landmarks]\n3\n"
            "[rawpoints]\n'#1\n"
            f"{offset + 1} 2 3\n{offset + 4} 5 6\n{offset + 7} 8 9\n",
            encoding="utf-8",
        )
    output = tmp_path / "landmarks.csv"

    args = ["landmarks-import-txt", str(meshes), str(txt), "--mesh-pattern", "*.ply", "--output"]
    return_code = main([*args, str(output)])

    captured = capsys.readouterr()
    labels, values = read_landmark_csv(output, ("first.ply", "second.ply"))
    assert return_code == 0
    assert labels == ("LM1", "LM2", "LM3")
    assert values.dtype == np.float64
    assert values[1, 0].tolist() == [11.0, 2.0, 3.0]
    assert "Matched meshes/TXT files: 2" in captured.out
    assert "no unit conversion or sliding" in captured.out
    _check_import_force(capsys, args, output, (txt / "first.txt", meshes / "second.ply"))


def test_landmark_fcsv_import_cli_creates_canonical_csv(capsys, tmp_path: Path) -> None:
    meshes = tmp_path / "meshes"
    fcsv = tmp_path / "fcsv"
    meshes.mkdir()
    fcsv.mkdir()
    for name, offset in (("first", 0), ("second", 10)):
        (meshes / f"{name}.ply").write_text("placeholder\n", encoding="utf-8")
        (fcsv / f"{name}.fcsv").write_text(
            "# Markups fiducial file version = 5.2\n"
            "# CoordinateSystem = LPS\n"
            "# columns = id,x,y,z,ow,ox,oy,oz,vis,sel,lock,label,desc,associatedNodeID\n"
            f"1,{offset + 1},2,3,0,0,0,1,1,1,0,F-1,,,2,0\n"
            f"2,{offset + 4},5,6,0,0,0,1,1,1,0,F-2,,,2,0\n"
            f"3,{offset + 7},8,9,0,0,0,1,1,1,0,F-3,,,2,0\n",
            encoding="utf-8",
        )
    output = tmp_path / "landmarks.csv"

    args = [
        "landmarks-import-fcsv", str(meshes), str(fcsv), "--mesh-pattern", "*.ply", "--output"
    ]
    return_code = main([*args, str(output)])

    captured = capsys.readouterr()
    labels, values = read_landmark_csv(output, ("first.ply", "second.ply"))
    assert return_code == 0
    assert labels == ("LM1", "LM2", "LM3")
    assert values.dtype == np.float64
    assert values[1, 0].tolist() == [11.0, 2.0, 3.0]
    assert "Matched meshes/FCSV files: 2" in captured.out
    assert "Declared coordinate system: LPS" in captured.out
    assert "no RAS/LPS conversion" in captured.out
    _check_import_force(capsys, args, output, (fcsv / "first.fcsv", meshes / "second.ply"))


def test_reference_calibration_plan_cli_exports_reproducible_methods_bundle(
    capsys,
    tmp_path: Path,
) -> None:
    meshes = Path(__file__).parents[1] / "examples" / "synthetic" / "meshes"
    output = tmp_path / "calibration"

    return_code = main(
        [
            "reference-calibration-plan",
            str(meshes),
            "--units",
            "unitless",
            "--surface-detail",
            "fine",
            "--deformation-scale",
            "local",
            "--pilot-subjects",
            "4",
            "--smallest-relevant-feature",
            "0.1",
            "--output",
            str(output),
        ]
    )

    captured = capsys.readouterr()
    assert return_code == 0
    assert "Status: planned, not executed" in captured.out
    assert "Pilot cohort: 4" in captured.out
    assert (output / "parameter-calibration-plan.json").is_file()
    assert (output / "parameter-calibration-plan.html").is_file()
    assert (output / "parameter-calibration-plan.sha256").is_file()
    assert (output / "aligned-mesh-recommendation.json").is_file()

    blocked_code = main(
        [
            "reference-calibration-plan",
            str(meshes),
            "--units",
            "unitless",
            "--surface-detail",
            "fine",
            "--deformation-scale",
            "local",
            "--output",
            str(output),
        ]
    )
    blocked = capsys.readouterr()
    assert blocked_code == 2
    assert "will not be overwritten" in blocked.err


def test_reference_calibration_plan_cli_binds_pilot_declarations(
    capsys,
    tmp_path: Path,
) -> None:
    meshes = Path(__file__).parents[1] / "examples" / "synthetic" / "meshes"
    subjects = sorted(meshes.glob("subject-*.vtk"), key=lambda path: path.name.casefold())
    declarations = tmp_path / "pilot-declarations.csv"
    declarations.write_text(
        "filename,stratum,is_extreme\n"
        f"{subjects[0].name},stratum-a,true\n"
        f"{subjects[1].name},stratum-b,false\n",
        encoding="utf-8",
    )
    output = tmp_path / "calibration-stratified"

    return_code = main(
        [
            "reference-calibration-plan",
            str(meshes),
            "--units",
            "unitless",
            "--surface-detail",
            "coarse",
            "--deformation-scale",
            "global",
            "--pilot-subjects",
            "3",
            "--pilot-declarations",
            str(declarations),
            "--output",
            str(output),
        ]
    )

    captured = capsys.readouterr()
    assert return_code == 0
    assert "2 strata; 1 explicit extremes" in captured.out
    plan = json.loads(
        (output / "parameter-calibration-plan.json").read_text(encoding="utf-8")
    )
    assert plan["version"] == "0.5"
    assert len(plan["pilot_subject_declarations"]) == 2


def test_doctor_json_uses_distinct_blocked_exit_code(capsys, monkeypatch, tmp_path: Path) -> None:
    report = DoctorReport(
        status="blocked",
        workspace=str(tmp_path),
        engine="docker",
        image="test-image",
        checks=(
            DoctorCheck(
                check_id="container_cli",
                label="Container command",
                status="fail",
                summary="missing",
            ),
        ),
    )
    monkeypatch.setattr(cli, "run_doctor", lambda *_args, **_kwargs: report)

    return_code = main(["doctor", "--workspace", str(tmp_path), "--json"])

    captured = capsys.readouterr()
    assert return_code == 1
    assert '"status": "blocked"' in captured.out
