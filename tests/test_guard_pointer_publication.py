"""Atomic publication of the accepted-state pointer in isolated Python engines."""

import hashlib
import json
import os
import time
from types import SimpleNamespace

import numpy as np
import pytest
from test_reference_finite_accepted_guard import config_fixture, render
from test_reference_ordinary_guard import ordinary

from diffeoforge.config import ConfigurationError, validate_schema
from diffeoforge.reference_finite_accepted_guard import (
    POINTER_POLICY,
    clear_runtime_markers,
    mark_new_configuration,
    observer_source,
)
from diffeoforge.reference_guard_assets import C5_SOURCE
from diffeoforge.reference_ordinary_guard import DECLARATION, mark
from diffeoforge.reference_surface_gather import prepare_candidate


@pytest.mark.parametrize("full", [False, True])
def test_new_candidates_pin_pointer_publication_without_changing_old_engines(tmp_path, full):
    config = (ordinary if full else config_fixture)(tmp_path)
    if full:
        mark(config)
    mark_new_configuration(config)
    historical = render(config)
    assert historical["finite_accepted_guard.py"] == C5_SOURCE
    prepare_candidate(config, {})
    validate_schema(config)
    updated = render(config)
    source = updated["finite_accepted_guard.py"]
    assert source != C5_SOURCE
    assert {k for k in updated if updated[k] != historical[k]} == {
        "finite_accepted_guard.py", "guard-policy.json"
    }
    policy = json.loads(updated["guard-policy.json"])
    assert policy["modules"]["finite_accepted_guard.py"] == hashlib.sha256(source).hexdigest()
    provenance = config["project"]["parameter_provenance"]
    provenance["guard_pointer_policy"] = "unknown"
    with pytest.raises(ConfigurationError):
        render(config)
    provenance.pop("guard_pointer_policy")
    assert render(config) == historical
    provenance["guard_pointer_policy"] = POINTER_POLICY
    clear_runtime_markers(config)
    assert "guard_pointer_policy" not in provenance


def _guard(tmp_path):
    source = observer_source({"project": {"parameter_provenance": {
        "finite_accepted_guard": DECLARATION,
        "guard_pointer_policy": POINTER_POLICY,
    }}})
    ns = {}
    exec(compile(source, "guard-test", "exec"), ns)
    root = tmp_path / "guard"
    guard = ns["FiniteAcceptedGuard"](
        np.zeros(3), root, lambda dest, x, i: dest.write_bytes(x.tobytes()),
        provenance=dict(objective_fingerprint="pointer-test"),
    )
    guard.observe_fg(np.zeros(3), np.float64(3), np.ones(3), 0)
    candidate = guard.observe_fg(np.ones(3), np.float64(2), np.ones(3), 1)
    return ns, guard, candidate, root / "best-latest.json"


@pytest.mark.parametrize("code", [5, 32, 33, 87, None])
@pytest.mark.parametrize("transient", [False, True])
def test_busy_pointer_keeps_previous_or_publishes_one_intact_snapshot(
        tmp_path, monkeypatch, code, transient):
    ns, guard, candidate, pointer = _guard(tmp_path)
    previous = pointer.read_bytes()
    writes, delays = [], []

    def publish(source, destination):
        assert destination == pointer and pointer.read_bytes() == previous
        writes.append((source, source.read_bytes()))
        if transient and len(writes) == 6:
            return os.replace(source, destination)
        error = PermissionError("locked")
        if code is not None:
            error.winerror = code
        raise error

    ns["os"] = SimpleNamespace(fsync=os.fsync, replace=publish)
    monkeypatch.setattr(time, "sleep", delays.append)
    retry = code in {5, 32, 33}
    if transient and retry:
        guard.commit(candidate, 1)
        assert pointer.read_bytes() == writes[0][1]
        assert len(writes) == 6 and guard.snapshot_count == 2
        assert not (pointer.parent / "violation.json").exists()
    else:
        with pytest.raises(ns["NumericalGuardViolation"], match="best_state_persistence_failed"):
            guard.commit(candidate, 1)
        assert len(writes) == (12 if retry else 1)
        assert pointer.read_bytes() == previous
        assert guard.status == "failed"
    assert len(set(writes)) == 1 and not writes[0][0].exists()
    assert len(delays) == len(writes) - 1 and sum(delays) < 2
    receipt = json.loads(pointer.read_bytes())["receipt_sha256"]
    folder = pointer.parent / ("best-0002" if transient and retry else "best-0001")
    assert hashlib.sha256((folder / "receipt.json").read_bytes()).hexdigest() == receipt


@pytest.mark.skipif(os.name != "nt", reason="Windows handle sharing")
def test_windows_reader_can_release_pointer_during_publication(tmp_path, monkeypatch):
    _, guard, candidate, pointer = _guard(tmp_path)
    old = pointer.read_bytes()
    with pointer.open("rb") as reader:
        def release(delay):
            assert reader.read() == old
            reader.close()
        monkeypatch.setattr(time, "sleep", release)
        guard.commit(candidate, 1)
        assert reader.closed
    assert pointer.read_bytes() != old
