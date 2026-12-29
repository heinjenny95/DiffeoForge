"""Static inspection of compact joint optimizer checkpoints."""

import pickle

import pytest

from diffeoforge.config import ConfigurationError
from diffeoforge.reference_optimizer_state import OPTIMIZER_KEY, has_optimizer_state


@pytest.fixture(params=[4, 5])
def checkpoint(tmp_path, request):
    path = tmp_path / "deformetrica-state.p"
    state = {
        "current_iteration": 137,
        OPTIMIZER_KEY: {"iteration": 137, "gradient": {"momenta": [0.125]}},
    }
    path.write_bytes(pickle.dumps(state, protocol=request.param))
    return path


def test_optimizer_marker_is_inspected_without_deserialization(checkpoint, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Checkpoint inspection must not deserialize objects")

    monkeypatch.setattr(pickle, "load", forbidden)
    monkeypatch.setattr(pickle, "loads", forbidden)
    assert has_optimizer_state(checkpoint)


@pytest.mark.parametrize("suffix", [b"extra", pickle.dumps({"current_iteration": 138})])
def test_optimizer_checkpoint_rejects_data_after_stop(checkpoint, suffix):
    checkpoint.write_bytes(checkpoint.read_bytes() + suffix)
    with pytest.raises(ConfigurationError, match="optimizer-state checkpoint"):
        has_optimizer_state(checkpoint)


@pytest.mark.parametrize("cut", ["after-marker", "before-stop"])
def test_optimizer_checkpoint_rejects_incomplete_payload(checkpoint, cut):
    raw = checkpoint.read_bytes()
    marker = OPTIMIZER_KEY.encode("ascii")
    end = raw.index(marker) + len(marker) if cut == "after-marker" else -1
    checkpoint.write_bytes(raw[:end])
    with pytest.raises(ConfigurationError, match="optimizer-state checkpoint"):
        has_optimizer_state(checkpoint)


def test_optimizer_checkpoint_scans_opcodes_past_marker_even_with_valid_frame_size(checkpoint):
    raw = checkpoint.read_bytes()
    checkpoint.write_bytes(raw[:-2] + b"\xff" + raw[-1:])
    with pytest.raises(ConfigurationError, match="optimizer-state checkpoint"):
        has_optimizer_state(checkpoint)


def test_native_checkpoint_and_incidental_marker_bytes_are_not_optimizer_state(tmp_path):
    path = tmp_path / "deformetrica-state.p"
    for data in (b"", OPTIMIZER_KEY.encode("ascii")):
        path.write_bytes(pickle.dumps({"current_iteration": 137, "parameters": data}))
        assert not has_optimizer_state(path)
