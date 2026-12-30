from __future__ import annotations

import importlib.util
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "_diffeoforge_verify_wheel",
    ROOT / "tools" / "verify_wheel.py",
)
assert SPEC is not None and SPEC.loader is not None
WHEEL_VERIFIER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = WHEEL_VERIFIER
SPEC.loader.exec_module(WHEEL_VERIFIER)

CONSOLE_ENTRY_POINT = WHEEL_VERIFIER.CONSOLE_ENTRY_POINT
GUI_ENTRY_POINT = WHEEL_VERIFIER.GUI_ENTRY_POINT
WheelContractError = WHEEL_VERIFIER.WheelContractError
expected_package_members = WHEEL_VERIFIER.expected_package_members
main = WHEEL_VERIFIER.main
verify_wheel = WHEEL_VERIFIER.verify_wheel

VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
DIST_INFO = f"diffeoforge-{VERSION}.dist-info"


def _write_wheel(
    path: Path,
    *,
    omitted: str | None = None,
    console_entry: str = CONSOLE_ENTRY_POINT,
    gui_entry: str = GUI_ENTRY_POINT,
    metadata_version: str | None = VERSION,
    extra_members: tuple[str, ...] = (),
) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for member in sorted(expected_package_members() - {omitted}):
            archive.writestr(member, "{}\n" if member.endswith(".json") else "# module\n")
        if metadata_version is not None:
            archive.writestr(
                f"{DIST_INFO}/METADATA",
                f"Metadata-Version: 2.4\nName: diffeoforge\nVersion: {metadata_version}\n",
            )
        archive.writestr(
            f"{DIST_INFO}/entry_points.txt",
            f"[console_scripts]\ndiffeoforge = {console_entry}\n"
            f"[gui_scripts]\ndiffeoforge-desktop = {gui_entry}\n",
        )
        for member in extra_members:
            archive.writestr(member, "test\n")
    return path


def test_verifier_accepts_complete_wheel_and_cli_reports_evidence(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    wheel = _write_wheel(tmp_path / "diffeoforge.whl")

    evidence = verify_wheel(wheel)
    result = main([str(wheel)])
    output = capsys.readouterr()

    assert evidence.schema_count == sum(
        member.endswith(".json") for member in expected_package_members()
    )
    assert evidence.dist_info_directory == DIST_INFO
    assert result == 0
    assert "Verified wheel:" in output.out
    assert "Versioned JSON schemas:" in output.out
    assert output.err == ""


def test_verifier_rejects_missing_schema(tmp_path: Path) -> None:
    missing = next(
        member for member in expected_package_members() if member.endswith(".json")
    )
    wheel = _write_wheel(tmp_path / "missing.whl", omitted=missing)

    with pytest.raises(WheelContractError, match="missing required.*schema"):
        verify_wheel(wheel)


def test_verifier_rejects_wrong_console_entry_point(tmp_path: Path) -> None:
    wheel = _write_wheel(
        tmp_path / "entry.whl",
        console_entry="diffeoforge.other:main",
    )

    with pytest.raises(WheelContractError, match="console entry point differs"):
        verify_wheel(wheel)


@pytest.mark.parametrize("version", [None, "0.0.0.dev1", "1.0.0\nVersion: 1.0.1"])
def test_verifier_rejects_missing_stale_or_ambiguous_metadata(tmp_path: Path, version) -> None:
    wheel = _write_wheel(tmp_path / "metadata.whl", metadata_version=version)
    with pytest.raises(WheelContractError, match="METADATA|version differs"):
        verify_wheel(wheel)


@pytest.mark.parametrize("module", ["diffeoforge/cli.py", "diffeoforge/desktop/app.py"])
def test_verifier_requires_the_modules_of_both_entry_points(tmp_path: Path, module: str) -> None:
    wheel = _write_wheel(tmp_path / "missing.whl", omitted=module)
    with pytest.raises(WheelContractError, match="missing required"):
        verify_wheel(wheel)


def test_verifier_rejects_wrong_gui_entry_point(tmp_path: Path) -> None:
    wheel = _write_wheel(
        tmp_path / "gui-entry.whl",
        gui_entry="diffeoforge.desktop.other:main",
    )

    with pytest.raises(WheelContractError, match="GUI entry point differs"):
        verify_wheel(wheel)


def test_verifier_rejects_duplicate_archive_members(tmp_path: Path) -> None:
    with pytest.warns(UserWarning, match="Duplicate name"):
        wheel = _write_wheel(
            tmp_path / "duplicate.whl",
            extra_members=("diffeoforge/__main__.py",),
        )

    with pytest.raises(WheelContractError, match="duplicate archive member"):
        verify_wheel(wheel)


@pytest.mark.parametrize(
    ("extra_members", "message"),
    [
        (("../unsafe.txt",), "unsafe archive member"),
        (("other-1.0.dist-info/METADATA",), "exactly one .dist-info"),
    ],
)
def test_verifier_rejects_unsafe_or_ambiguous_inventory(
    tmp_path: Path,
    extra_members: tuple[str, ...],
    message: str,
) -> None:
    wheel = _write_wheel(tmp_path / "invalid.whl", extra_members=extra_members)

    with pytest.raises(WheelContractError, match=message):
        verify_wheel(wheel)
