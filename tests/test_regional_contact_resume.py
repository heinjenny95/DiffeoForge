"""Regression coverage for independent watchdogs and retrying sealed contact sets."""

import subprocess
import threading
import time

import numpy as np
import pytest

from diffeoforge import _qualification_cache as receipts
from diffeoforge import _surface_contacts as contacts
from diffeoforge import mesh_filter_worker as worker


@pytest.fixture
def grids():
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                  [.25, .25, -1], [.25, .25, 1], [.75, .75, 0]], float)
    original = v.copy()
    original[3:, 0] += 3
    f = np.arange(6).reshape(2, 3)
    return (original, f), (v, f)


@pytest.fixture
def context(tmp_path, monkeypatch):
    root, run = tmp_path / "study", tmp_path / "study/run"
    run.mkdir(parents=True)
    (root / "study.json").write_text("{}")
    for path in ("manifest.json", "result.json", "output-inventory.json"):
        (run / path).write_text("{}")
    monkeypatch.setenv("DIFFEOFORGE_STATE_HOME", str(tmp_path / "local"))
    monkeypatch.setattr(receipts, "_worker_identity", lambda: "test")
    monkeypatch.setattr(contacts, "_LARGE", 2)
    return root, run, "sample"


def test_real_filters_match_standalone_and_reuse_in_either_order(grids, context, monkeypatch):
    originals = [worker.run_mesh_filter("intersections", vertices=v, faces=f)["faces"]
                 for v, f in grids]
    with receipts.qualification_cache(*context) as cache:
        actual = contacts.contact_faces(*grids)
        assert cache.hits["contacts"] == 0
        assert actual[1].tolist() == [0, 1] and not len(actual[0])
        assert all(a.tobytes() == b.tobytes() for a, b in zip(originals, actual, strict=True))
        monkeypatch.setattr(worker, "_worker_command", lambda: pytest.fail("unexpected refilter"))
        contacts.contact_faces(grids[1])
        assert cache.hits["contacts"] == 1
    with receipts.qualification_cache(*context) as retry:
        before, after = contacts.contact_faces(*reversed(grids))
        assert retry.hits["contacts"] == 2
        assert before.tolist() == [0, 1] and not len(after)
        with worker.mesh_filter_cancellation(lambda: True), pytest.raises(InterruptedError):
            contacts.contact_faces(*grids)
    assert receipts.current_cache() is None


def test_recheck_on_geometry_order_scope_or_receipt_change(grids, context, monkeypatch):
    calls = []

    def run(*args, **kwargs):
        calls.append(1)
        return dict(faces=np.array([0], dtype=int))

    monkeypatch.setattr(worker, "run_mesh_filter", run)
    v, f = grids[0]
    with receipts.qualification_cache(*context) as cache:
        contacts.contact_faces((v, f))
        file, = [p for p in cache.directory.iterdir() if p.name != "local.key"]
        record = file.read_bytes()
        file.write_bytes(record[:-1])
        contacts.contact_faces((v, f))
        changed = v.copy()
        changed[0, 0] = np.nextafter(0., 1.)
        contacts.contact_faces((changed, f))
        contacts.contact_faces((v, f[::-1]))
        contacts.contact_faces((v, f))
        assert len(calls) == 4 and cache.hits["contacts"] == 1
    with receipts.qualification_cache(*context[:2], "different"):
        contacts.contact_faces((v, f))
    (context[1] / "manifest.json").write_text("changed")
    with receipts.qualification_cache(*context):
        contacts.contact_faces((v, f))
    assert len(calls) == 6


def test_pair_has_separate_deadlines_and_failed_worker_is_not_cached(grids, context, monkeypatch):
    barrier = threading.Barrier(2, timeout=5)
    calls = []

    def run(operation, *, cancelled, timeout, vertices, faces):
        assert operation == "intersections" and timeout == 300
        assert cancelled is None or not cancelled()
        original = vertices[3, 0] > 1
        calls.append(original)
        if len(calls) <= 2:
            barrier.wait()
            if not original:
                # The successful sibling has been verified before this failure.
                limit = time.monotonic() + 4
                while time.monotonic() < limit and not any(
                        len(p.name) == 64 for p in cache.directory.iterdir()):
                    time.sleep(.01)
                raise RuntimeError("timeout") from subprocess.TimeoutExpired("filter", 300)
        return dict(faces=np.array([0], dtype=int))

    monkeypatch.setattr(worker, "run_mesh_filter", run)
    with receipts.qualification_cache(*context) as cache:
        with pytest.raises(RuntimeError, match="Self-intersection check timed out"):
            contacts.contact_faces(*grids)
    with receipts.qualification_cache(*context) as retry:
        contacts.contact_faces(*grids)
        assert retry.hits["contacts"] == 1
    assert len(calls) == 3 and not calls[-1]
    assert contacts._timeout(dict(faces=range(500_000))) == 300
    assert 300 < contacts._timeout(dict(faces=range(800_000))) < 600
    assert contacts._timeout(dict(faces=range(2_000_000))) == 600


def test_pair_cancellation_signals_both_children_only_from_owner(grids, context, monkeypatch):
    owner = threading.get_ident()
    started, reaped = [], []

    def stop():
        assert threading.get_ident() == owner
        return len(started) == 2

    def run(operation, *, cancelled, **kwargs):
        started.append(True)
        limit = time.monotonic() + 5
        while not cancelled() and time.monotonic() < limit:
            time.sleep(.01)
        assert cancelled()
        reaped.append(True)
        raise InterruptedError("cancelled")

    monkeypatch.setattr(worker, "run_mesh_filter", run)
    with worker.mesh_filter_cancellation(stop), pytest.raises(InterruptedError):
        contacts.contact_faces(*grids)
    assert len(reaped) == 2


@pytest.mark.parametrize("bad", [[-1], [1, 0], [1, 1], [2], [.1], [[0]]])
def test_invalid_worker_indices_are_never_cached(grids, context, monkeypatch, bad):
    monkeypatch.setattr(worker, "run_mesh_filter", lambda *a, **k: dict(faces=bad))
    with receipts.qualification_cache(*context) as cache:
        with pytest.raises(ValueError, match="indices"):
            contacts.contact_faces(grids[0])
        assert list(cache.directory.iterdir()) == [cache.directory / 'local.key']
