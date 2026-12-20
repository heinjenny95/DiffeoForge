"""Bounded reuse of interpreter startup, with fresh inputs and endpoint checks."""

import io
import json
import queue
from types import SimpleNamespace

import pytest

from diffeoforge import _fixed_replay as replay
from diffeoforge import mesh, reference_fixed_shooting


def _command(path, threads="1"):
    return SimpleNamespace(argv=("wsl.exe", "--cd", str(path), "--", "env", "deformetrica",
                                 "compute", "engine/model.xml"),
                           environment={"OMP_NUM_THREADS": threads})


@pytest.fixture
def workers(monkeypatch):
    launched = []

    def start(session, command, cwd):
        replies = session.replies = queue.Queue()
        requests = []

        class Pipe(io.BytesIO):
            def write(self, packet):
                data = json.loads(packet)
                requests.append(data)
                if data:
                    replies.put(b"DF_REPLAY_OK " + data[-1].encode("ascii"))
                return super().write(packet)

        session.process = SimpleNamespace(stdin=Pipe(), stdout=io.BytesIO(),
                                          wait=lambda timeout: 0, poll=lambda: None)
        launched.append((session.process, requests, replies))

    monkeypatch.setattr(replay._Session, "_start", start)
    return launched


def _run(session, directory, count, *, threads="1", cancelled=lambda: False, progress=lambda: None):
    session.compute(_command(directory, threads), "C:/", directory,
                    count, False, cancelled, progress)


def test_one_session_refreshes_grid_directory_and_request_identity(tmp_path, workers):
    with replay.qualification_replays(tmp_path):
        session = replay._SESSION.get()
        _run(session, tmp_path / "source", 37)
        _run(session, tmp_path / "stage" / "point batch", 145)
        assert len(workers) == 1
        first, second = workers[0][1]
        assert first[:3] == ["source", 37, False]
        assert second[:3] == ["stage/point batch", 145, False]
        assert first[-1] != second[-1]
        _run(session, tmp_path / "comparison", 289, threads="2")
        assert len(workers) == 2 and workers[0][0].stdin.closed
        with pytest.raises(ValueError):
            _run(session, tmp_path.parent / "escape", 73)
    assert replay._SESSION.get() is None
    for process, requests, _ in workers:
        assert requests[-1] is None
        assert process.stdin.closed and process.stdout.closed


def test_cancellation_closes_parent_pipe_and_cannot_reuse_session(tmp_path, workers):
    with pytest.raises(InterruptedError), replay.qualification_replays(tmp_path):
        calls = iter((False, True))
        _run(replay._SESSION.get(), tmp_path / "first", 73, cancelled=lambda: next(calls))
    assert replay._SESSION.get() is None
    assert workers[0][0].stdin.closed and len(workers[0][1]) == 1
    with replay.qualification_replays(tmp_path):
        _run(replay._SESSION.get(), tmp_path / "retry", 73)
    assert len(workers) == 2


@pytest.mark.parametrize("reply", [None, b"DF_REPLAY_OK stale"])
def test_worker_death_or_an_old_ack_cannot_complete_a_shot(tmp_path, workers, reply):
    def inject():
        responses = workers[0][2]
        responses.get_nowait()
        responses.put(reply)

    with pytest.raises(ValueError, match="Shooting failed"), replay.qualification_replays(tmp_path):
        _run(replay._SESSION.get(), tmp_path / "a", 145, progress=inject)
    assert workers[0][0].stdin.closed


def test_runtime_adapter_is_self_contained_and_filters_launcher_diagnostics():
    code = replay.session_adapter(reference_fixed_shooting._GEODESIC)
    compile(code, "qualification-adapter", "exec")
    assert reference_fixed_shooting._GEODESIC in reference_fixed_shooting.ADAPTER
    channel = queue.Queue()
    replay._read_replies(io.BytesIO(b"WSL startup\n\nDF_REPLAY_OK example\n"), channel)
    assert channel.get_nowait() == b"DF_REPLAY_OK example"
    assert channel.get_nowait() is None


def test_session_eligibility_is_scoped_to_singleton_wsl_regional_checks(tmp_path, monkeypatch):
    runtime = dict(device="cuda", kernel_backend="keops",
                   launcher=dict(type="wsl", executable="/reference/bin/deformetrica"))
    monkeypatch.setattr(replay, "os", SimpleNamespace(name="nt"))

    def eligible(root=tmp_path, labels=("one",), precision="float64", rk2=True):
        return replay.active_session({"runtime": runtime}, {"subject_labels": labels},
                                     root / "child", precision, rk2)

    assert eligible() is None
    with replay.qualification_replays(tmp_path):
        assert eligible() is replay._SESSION.get()
        assert eligible(tmp_path.parent) is None
        assert eligible(labels=("one", "two")) is None
        assert eligible(precision="float32") is None
        assert eligible(rk2=False) is None
        runtime["device"] = "cpu"
        assert eligible() is None
        runtime["device"] = "cuda"
        runtime["launcher"]["type"] = "native"
        assert eligible() is None
    assert eligible() is None


def test_persistent_endpoint_cache_binds_the_worker_adapter(monkeypatch):
    from diffeoforge._regional_endpoint_cache import _index_key

    key = ("identity", "fixed inputs")
    old = _index_key(key)
    monkeypatch.setattr(replay, "_LOOP", replay._LOOP + "\n# changed\n")
    assert old != _index_key(key)


def test_scoped_verified_mesh_reuse_reads_live_bytes_and_preserves_metadata(tmp_path, monkeypatch):
    original = mesh._inspect_vtk_bytes
    calls = []

    def inspect(raw, path, **kwargs):
        calls.append(path)
        return original(raw, path, **kwargs)

    monkeypatch.setattr(mesh, "_inspect_vtk_bytes", inspect)
    one, two = tmp_path / "one.vtk", tmp_path / "two.vtk"
    raw = (b"# vtk DataFile Version 3.0\nfixture\nASCII\nDATASET POLYDATA\n"
           b"POINTS 3 double\n0 0 0\n1 0 0\n0 1 0\nPOLYGONS 1 4\n3 0 1 2\n")
    one.write_bytes(raw)
    two.write_bytes(raw)
    with mesh.reuse_vtk_snapshots():
        previous = mesh.read_vtk_polydata(one)
        metadata, current = mesh.read_vtk_polydata_with_metadata(two)
        assert previous is current and metadata.path == str(two.resolve())
        assert len(calls) == 1
        two.write_bytes(raw.replace(b"1 0 0", b"2 0 0"))
        assert mesh.read_vtk_polydata(two).vertices[1][0] == 2
        two.write_bytes(raw.replace(b"3 0 1 2", b"3 0 1 3"))
        with pytest.raises(mesh.ConfigurationError):
            mesh.read_vtk_polydata(two)
    assert previous == mesh.read_vtk_polydata(one)
    assert len(calls) == 4
