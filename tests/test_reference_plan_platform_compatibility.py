"""Compatibility of saved reference reviews with the Windows planner identity."""

import hashlib
import json
import os
import platform
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_reference_approved_preparation import _approval
from test_reference_preparation_verification import _inventory, _project, _save_plan

from diffeoforge import __version__, preparation_platform
from diffeoforge import reference_preparation_plan as plans
from diffeoforge.config import ConfigurationError
from diffeoforge.reference_approved_preparation import prepare_approved_reference_run
from diffeoforge.reference_preparation_approval import (
    create_reference_preparation_approval,
    serialize_reference_preparation_approval,
    verify_saved_reference_preparation_approval,
)
from diffeoforge.reference_preparation_verification import verify_saved_reference_preparation_plan

# Python 3.11's platform.platform() labels Windows 11 as Windows 10.
LEGACY_RELEASE = "10" if sys.version_info < (3, 12) else "11"
LEGACY_PLATFORM = f"Windows-{LEGACY_RELEASE}-10.0.26200-SP0"
RUN_ID = "platform-review"


def _windows_build(monkeypatch: pytest.MonkeyPatch, build: int) -> None:
    version = SimpleNamespace(
        major=10,
        minor=0,
        build=build,
        product_type=1,
        service_pack_major=0,
        service_pack_minor=0,
    )
    windows = SimpleNamespace(platform="win32", getwindowsversion=lambda: version)
    monkeypatch.setattr(preparation_platform, "sys", windows)


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _windows_build(monkeypatch, 26200)
    return _project(tmp_path) / "atlas.yaml"


@pytest.fixture
def legacy_plan(config: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    # Replay the original platform.platform() result only while recording the review.
    with monkeypatch.context() as legacy:
        legacy.setattr(plans, "planner_platform", lambda: LEGACY_PLATFORM)
        return plans.plan_reference_preparation(config, run_id=RUN_ID)


@pytest.fixture
def legacy_approval(config: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict, str]:
    with monkeypatch.context() as legacy:
        legacy.setattr(plans, "planner_platform", lambda: LEGACY_PLATFORM)
        return _approval(config.parent, run_id=RUN_ID)


def test_same_windows_build_preserves_complete_plan_and_legacy_fingerprint(config, legacy_plan):
    before = _inventory(config.parent)
    # The temporary paths vary, so compute the original v0.1 digest independently.
    payload = json.dumps(
        legacy_plan, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    current = plans.plan_reference_preparation(config, run_id=RUN_ID)

    assert current["schema_version"] == "0.1"
    assert current["planner"] == {
        "diffeoforge": __version__,
        "python": platform.python_version(),
        "platform": LEGACY_PLATFORM,
        "native_newline": "CRLF" if os.linesep == "\r\n" else "LF",
    }
    assert current == legacy_plan
    expected_hash = hashlib.sha256(payload).hexdigest()
    assert plans.reference_preparation_plan_fingerprint(current) == expected_hash
    assert _inventory(config.parent) == before
    assert not (config.parent / "runs").exists()


def test_saved_legacy_report_matches_fresh_rendering_byte_for_byte(config, legacy_plan):
    saved = config.parent / "plan.json"
    _save_plan(legacy_plan, saved)
    report = plans.write_reference_preparation_plan_report(legacy_plan, config.parent / "plan.html")
    reviewed = plans.reference_preparation_plan_fingerprint(legacy_plan)
    before = _inventory(config.parent)

    current = plans.plan_reference_preparation(config, run_id=RUN_ID)
    rendered = plans.render_reference_preparation_plan_html(current).encode("utf-8")
    assert rendered == report.read_bytes()
    evidence = verify_saved_reference_preparation_plan(
        saved, report_path=report, expected_fingerprint=reviewed
    )
    assert evidence["plan"]["canonical_fingerprint"] == reviewed
    assert evidence["report"]["matches_deterministic_regeneration"] is True
    assert _inventory(config.parent) == before
    assert not (config.parent / "runs").exists()


def test_changed_build_affects_only_platform_and_fingerprint(config, legacy_plan, monkeypatch):
    before = _inventory(config.parent)
    _windows_build(monkeypatch, 26201)
    current = plans.plan_reference_preparation(config, run_id=RUN_ID)

    expected_planner = {
        **legacy_plan["planner"],
        "platform": f"Windows-{LEGACY_RELEASE}-10.0.26201-SP0",
    }
    assert current == {**legacy_plan, "planner": expected_planner}
    reviewed = plans.reference_preparation_plan_fingerprint(legacy_plan)
    assert plans.reference_preparation_plan_fingerprint(current) != reviewed
    assert _inventory(config.parent) == before
    assert not (config.parent / "runs").exists()


def test_legacy_approval_still_verifies_with_identical_request_bytes(config, legacy_approval):
    path, request, request_hash = legacy_approval
    before = _inventory(config.parent)
    reviewed = request["approval"]["approved_plan_fingerprint"]
    original = json.dumps(request, ensure_ascii=True, indent=2, sort_keys=True) + "\n"
    assert hashlib.sha256(original.encode("ascii")).hexdigest() == request_hash

    evidence = verify_saved_reference_preparation_approval(path, current_config_path=config)
    assert evidence["request"]["sha256"] == request_hash
    assert evidence["current_state"]["plan_fingerprint"] == reviewed
    assert evidence["current_state"]["matches_approved_plan"] is True
    assert evidence["approval"]["scope"] == "preparation_only"
    assert evidence["approval"]["engine_execution_authorized"] is False
    fresh = create_reference_preparation_approval(
        config, run_id=RUN_ID, approved_fingerprint=reviewed
    )
    assert serialize_reference_preparation_approval(fresh) == path.read_bytes()
    assert _inventory(config.parent) == before
    assert not (config.parent / "runs").exists()


def test_changed_build_preserves_saved_approval_but_requires_new_review(
    config, legacy_approval, monkeypatch
):
    path, request, request_hash = legacy_approval
    before = _inventory(config.parent)
    _windows_build(monkeypatch, 26201)

    archived = verify_saved_reference_preparation_approval(path)
    assert archived["request"]["sha256"] == request_hash
    assert archived["current_state"] is None
    with pytest.raises(ConfigurationError, match="does not match the approved plan"):
        verify_saved_reference_preparation_approval(path, current_config_path=config)
    with pytest.raises(ConfigurationError, match="differs from the explicitly approved"):
        create_reference_preparation_approval(
            config,
            run_id=RUN_ID,
            approved_fingerprint=request["approval"]["approved_plan_fingerprint"],
        )
    assert _inventory(config.parent) == before
    assert not (config.parent / "runs").exists()


def test_changed_build_blocks_approved_preparation_before_staging(
    config, legacy_approval, monkeypatch
):
    path, _, request_hash = legacy_approval
    before = _inventory(config.parent)
    _windows_build(monkeypatch, 26201)

    with pytest.raises(ConfigurationError, match="does not exactly match the approved plan"):
        prepare_approved_reference_run(
            path, current_config_path=config, expected_request_sha256=request_hash
        )
    assert _inventory(config.parent) == before
    assert not (config.parent / "runs").exists()
