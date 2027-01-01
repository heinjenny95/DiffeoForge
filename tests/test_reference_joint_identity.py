"""Prevent silent cross-profile checkpoints, including in an assembled worker."""

import ast
from pathlib import Path

import pytest
from test_reference_stopping_native import _joint

from diffeoforge.reference_morphospace_native import _CHECK_IDENTITY


def test_staged_signature_mismatch_rejected_before_first_iteration():
    ast.parse(_CHECK_IDENTITY, feature_version=(3, 8))
    env = {"_df_opt_signature": "a" * 64, "_df_st_context": {"model_signature": "b" * 64}}
    with pytest.raises(RuntimeError, match="different models"):
        exec(_CHECK_IDENTITY, env)


def test_late_identity_drift_cannot_replace_the_last_checkpoint(tmp_path, monkeypatch):
    worker, env = _joint(monkeypatch, tmp_path / "output", "iteration_target", cap=1)
    worker.update()
    saved = Path(worker.state_file)
    before = saved.read_bytes()
    env["_df_st_context"]["model_signature"] = "0" * 64
    with pytest.raises(RuntimeError, match="different models"):
        worker._dump_state_file()
    assert saved.read_bytes() == before
    assert not list(saved.parent.glob(".df-checkpoint-*"))
