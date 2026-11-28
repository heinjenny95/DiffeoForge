from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from diffeoforge.desktop.project_review import ProjectReviewResult
from diffeoforge.desktop.project_setup import DesktopEngine
from diffeoforge.desktop.reference_prelaunch import (
    DesktopReferenceLaunchRequest,
    DesktopReferencePrelaunchError,
    build_reference_launch_request,
    build_reference_resume_launch_request,
    validate_reference_launch_request,
)
from diffeoforge.desktop.reference_readiness import DesktopReferenceReadiness
from diffeoforge.desktop.worker_protocol import sha256_file
from diffeoforge.diagnostics import DoctorCheck, DoctorReport

ROOT = Path(__file__).resolve().parents[1]


def _config(tmp_path: Path, *, container: bool = True) -> Path:
    source = "minimal-atlas-container.yaml" if container else "minimal-atlas.yaml"
    path = (tmp_path / "atlas.yaml").resolve()
    shutil.copyfile(ROOT / "examples" / source, path)
    return path


def _review(path: Path, *, engine: DesktopEngine = DesktopEngine.DEFORMETRICA_REFERENCE):
    return ProjectReviewResult(
        engine=engine,
        project_name="reference",
        config_path=path,
        config_sha256=sha256_file(path),
        report_path=path.with_suffix(".html"),
        report_label="Preflight-Report",
        subject_count=8,
        parameters=(),
        workload=(),
        warnings=(),
        scientific_boundary="test boundary",
    )


def _readiness(
    path: Path,
    *,
    digest: str | None = None,
    engine: str = "docker",
    image: str = "diffeoforge-deformetrica:4.3.0-cpu",
    status: str = "ready",
) -> DesktopReferenceReadiness:
    report = DoctorReport(
        status=status,
        workspace=str(path.parent),
        engine=engine,
        image=image,
        checks=(DoctorCheck("reference_image", "Reference image", "pass", "present"),),
    )
    return DesktopReferenceReadiness(
        config_path=path,
        config_sha256=sha256_file(path) if digest is None else digest,
        workspace=path.parent,
        engine=engine,
        image=image,
        report=report,
    )


def test_reference_prelaunch_binds_round_trip_without_mutation(tmp_path: Path) -> None:
    config = _config(tmp_path)
    review = _review(config)
    before = {
        path.relative_to(tmp_path): path.read_bytes()
        for path in tmp_path.rglob("*")
        if path.is_file()
    }

    request = build_reference_launch_request(
        review,
        _readiness(config),
        request_id="reference-test-001",
        run_id="pilot-001",
    )
    round_trip = DesktopReferenceLaunchRequest.from_dict(request.as_dict())

    assert round_trip == request
    assert request.destination == (tmp_path / "runs" / "pilot-001").resolve()
    assert request.launcher_engine == "docker"
    assert request.launcher_image == "diffeoforge-deformetrica:4.3.0-cpu"
    assert request.expected_config_sha256 == review.config_sha256
    assert not request.destination.exists()
    after = {
        path.relative_to(tmp_path): path.read_bytes()
        for path in tmp_path.rglob("*")
        if path.is_file()
    }
    assert after == before


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"digest": "0" * 64}, "different configuration bytes"),
        ({"engine": "podman"}, "different container launcher settings"),
        ({"image": "other:image"}, "different container launcher settings"),
        ({"status": "blocked"}, "readiness is blocked"),
    ],
)
def test_reference_prelaunch_rejects_mismatched_or_blocked_readiness(
    tmp_path: Path,
    kwargs: dict[str, str],
    message: str,
) -> None:
    config = _config(tmp_path)

    with pytest.raises(DesktopReferencePrelaunchError, match=message):
        build_reference_launch_request(
            _review(config),
            _readiness(config, **kwargs),
            request_id="reference-test",
            run_id="pilot-001",
        )


def test_reference_prelaunch_rejects_different_config_path(tmp_path: Path) -> None:
    config = _config(tmp_path)
    other = tmp_path / "other.yaml"
    shutil.copyfile(config, other)

    with pytest.raises(DesktopReferencePrelaunchError, match="different reviewed"):
        build_reference_launch_request(
            _review(config),
            _readiness(other.resolve()),
            request_id="reference-test",
            run_id="pilot-001",
        )


def test_reference_prelaunch_rejects_different_workspace(tmp_path: Path) -> None:
    config = _config(tmp_path)
    readiness = _readiness(config)
    other_workspace = tmp_path / "other-workspace"
    other_workspace.mkdir()
    mismatched = DesktopReferenceReadiness(
        config_path=readiness.config_path,
        config_sha256=readiness.config_sha256,
        workspace=other_workspace,
        engine=readiness.engine,
        image=readiness.image,
        report=DoctorReport(
            status="ready",
            workspace=str(other_workspace),
            engine=readiness.engine,
            image=readiness.image,
            checks=readiness.report.checks,
        ),
    )

    with pytest.raises(DesktopReferencePrelaunchError, match="different project workspace"):
        build_reference_launch_request(
            _review(config),
            mismatched,
            request_id="reference-test",
            run_id="pilot-001",
        )


def test_reference_prelaunch_rejects_changed_reviewed_bytes(tmp_path: Path) -> None:
    config = _config(tmp_path)
    review = _review(config)
    readiness = _readiness(config)
    config.write_text(config.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(DesktopReferencePrelaunchError, match="changed after"):
        build_reference_launch_request(
            review,
            readiness,
            request_id="reference-test",
            run_id="pilot-001",
        )


def test_reference_prelaunch_wraps_invalid_bound_configuration(tmp_path: Path) -> None:
    config = (tmp_path / "atlas.yaml").resolve()
    config.write_text("not: [valid\n", encoding="utf-8")
    digest = sha256_file(config)
    request = DesktopReferenceLaunchRequest(
        request_id="reference-test",
        config_path=config,
        destination=(tmp_path / "runs" / "pilot-001").resolve(),
        run_id="pilot-001",
        expected_config_sha256=digest,
        launcher_engine="docker",
        launcher_image="reference:image",
    )

    with pytest.raises(DesktopReferencePrelaunchError, match="Bound reference configuration"):
        request.verify_launch_inputs()


def test_reference_prelaunch_discards_concurrent_change(
    monkeypatch,
    tmp_path: Path,
) -> None:
    config = _config(tmp_path)
    review = _review(config)
    readiness = _readiness(config)

    def changing_hash(path: Path) -> str:
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        return sha256_file(path)

    monkeypatch.setattr(
        "diffeoforge.desktop.reference_prelaunch.sha256_file",
        changing_hash,
    )

    with pytest.raises(DesktopReferencePrelaunchError, match="changed while"):
        build_reference_launch_request(
            review,
            readiness,
            request_id="reference-test",
            run_id="pilot-001",
        )


def test_reference_prelaunch_request_rechecks_launcher_output_and_destination(
    tmp_path: Path,
) -> None:
    config = _config(tmp_path)
    base = build_reference_launch_request(
        _review(config),
        _readiness(config),
        request_id="reference-test",
        run_id="pilot-001",
    )

    wrong_launcher = DesktopReferenceLaunchRequest(
        **{**base.__dict__, "launcher_image": "different:image"}
    )
    with pytest.raises(DesktopReferencePrelaunchError, match="launcher changed"):
        wrong_launcher.verify_launch_inputs()

    wrong_destination = DesktopReferenceLaunchRequest(
        **{
            **base.__dict__,
            "destination": (tmp_path / "elsewhere" / base.run_id).resolve(),
        }
    )
    with pytest.raises(DesktopReferencePrelaunchError, match="different launch destination"):
        wrong_destination.verify_launch_inputs()

    base.destination.mkdir(parents=True)
    with pytest.raises(DesktopReferencePrelaunchError, match="already exists"):
        base.verify_launch_inputs()


def test_reference_prelaunch_rejects_nonreference_and_noncontainer_routes(
    tmp_path: Path,
) -> None:
    container = _config(tmp_path)
    with pytest.raises(DesktopReferencePrelaunchError, match="reference review"):
        build_reference_launch_request(
            _review(container, engine=DesktopEngine.MODERN_CPU),
            _readiness(container),
            request_id="reference-test",
            run_id="pilot-001",
        )

    native_root = tmp_path / "native"
    native_root.mkdir()
    native = _config(native_root, container=False)
    with pytest.raises(DesktopReferencePrelaunchError, match="different launcher settings"):
        build_reference_launch_request(
            _review(native),
            _readiness(native),
            request_id="reference-test",
            run_id="pilot-001",
        )


def test_reference_prelaunch_binds_wsl_launcher_round_trip(tmp_path: Path) -> None:
    config = _config(tmp_path)
    loaded = yaml.safe_load(config.read_text(encoding="utf-8"))
    launcher = {
        "type": "wsl",
        "distribution": "DiffeoForge-Reference-4.3",
        "executable": "/opt/diffeoforge/reference/bin/deformetrica",
    }
    loaded["runtime"]["launcher"] = launcher
    config.write_text(yaml.safe_dump(loaded, sort_keys=False), encoding="utf-8")
    report = DoctorReport(
        status="ready",
        workspace=str(tmp_path.resolve()),
        engine="wsl",
        image=(
            "DiffeoForge-Reference-4.3:"
            "/opt/diffeoforge/reference/bin/deformetrica"
        ),
        checks=(DoctorCheck("reference_runtime", "Runtime", "pass", "4.3.0"),),
        launcher=launcher,
    )
    readiness = DesktopReferenceReadiness(
        config_path=config,
        config_sha256=sha256_file(config),
        workspace=tmp_path,
        engine="wsl",
        image=report.image,
        report=report,
        launcher_type="wsl",
        launcher_distribution=launcher["distribution"],
        launcher_executable=launcher["executable"],
    )

    request = build_reference_launch_request(
        _review(config),
        readiness,
        request_id="reference-wsl",
        run_id="pilot-wsl",
    )
    round_trip = DesktopReferenceLaunchRequest.from_dict(request.as_dict())

    assert round_trip == request
    assert request.launcher == launcher


def test_reference_resume_prelaunch_binds_verified_source_and_successor(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_run = (tmp_path / "runs" / "interrupted-001").resolve()
    source_config = source_run / "config" / "source-config.yaml"
    source_config.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "examples" / "minimal-atlas-container.yaml", source_config)
    digest = sha256_file(source_config)
    effective_config = yaml.safe_load(source_config.read_text(encoding="utf-8"))
    evidence = SimpleNamespace(
        source_run=source_run,
        tolerance_continuation=None,
        quality_continuation=None,
        morphospace_history=None,
        manifest={
            "source_config": {"sha256": digest},
            "effective_config": effective_config,
            "protected_artifacts": [
                {"path": "config/source-config.yaml", "sha256": digest}
            ],
            "input_count": {"subjects": 1, "templates": 1},
            "inputs": [
                {"role": "template", "geometry": {"cells": 8, "bytes": 512}},
                {"role": "subject", "geometry": {"cells": 8, "bytes": 512}},
            ],
        },
        result={"outputs": {"total_bytes": 1_024}},
    )
    monkeypatch.setattr(
        "diffeoforge.desktop.reference_prelaunch.inspect_resume_source",
        lambda _path, **_kwargs: evidence,
    )

    request = build_reference_resume_launch_request(
        source_run,
        request_id="reference-resume-test",
        run_id="interrupted-001-resume-01",
    )
    round_trip = DesktopReferenceLaunchRequest.from_dict(request.as_dict())

    assert round_trip == request
    assert request.resume_source == source_run
    assert request.config_path == source_config
    assert request.destination == source_run.parent / "interrupted-001-resume-01"
    assert not request.destination.exists()


@pytest.mark.parametrize("field", ["request_id", "run_id"])
def test_reference_prelaunch_schema_rejects_malformed_ids(tmp_path: Path, field: str) -> None:
    config = _config(tmp_path)
    request = build_reference_launch_request(
        _review(config),
        _readiness(config),
        request_id="reference-test",
        run_id="pilot-001",
    ).as_dict()
    request[field] = "not allowed / value"

    with pytest.raises(DesktopReferencePrelaunchError, match=field):
        validate_reference_launch_request(request)


def test_reference_launch_accepts_legacy_v02_and_rejects_unbound_extension(tmp_path):
    config = _config(tmp_path)
    payload = build_reference_launch_request(
        _review(config), _readiness(config), request_id="version-test", run_id="run-v03",
    ).as_dict()
    assert payload["reference_launch_request_version"] == "0.4"
    payload["reference_launch_request_version"] = "0.2"
    payload.pop("additional_iterations")
    payload.pop("final_export_only")
    assert DesktopReferenceLaunchRequest.from_dict(payload).additional_iterations == 0
    payload["reference_launch_request_version"] = "0.3"
    payload["additional_iterations"] = 300
    with pytest.raises(DesktopReferencePrelaunchError):
        DesktopReferenceLaunchRequest.from_dict(payload)
    payload["resume_source"] = str(tmp_path / "capped")
    request = DesktopReferenceLaunchRequest.from_dict(payload)
    assert request.additional_iterations == 300
    assert request.as_dict()["additional_iterations"] == 300
