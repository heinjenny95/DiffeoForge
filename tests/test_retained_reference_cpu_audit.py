"""Integrity and bounded claims for retained, public CPU diagnostic evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parents[1] / "reference/reference-cpu-audit-v1"


def test_public_audit_checksums_and_native_static_probe_relationships():
    inventory = json.loads((ROOT / "checksums.json").read_text())
    assert len(inventory) == 13
    expected = {entry["path"] for entry in inventory}
    actual = {
        path.relative_to(ROOT).as_posix()
        for path in ROOT.rglob("*")
        if path.is_file() and path.name not in {"README.md", "checksums.json"}
    }
    assert expected == actual
    for entry in inventory:
        assert hashlib.sha256((ROOT / entry["path"]).read_bytes()).hexdigest() == entry["sha256"]

    def probe(directory, mode):
        paths = list((ROOT / directory).rglob(f"probe-{mode}.json"))
        assert len(paths) == 1
        return json.loads(paths[0].read_text())

    amd = probe("ci-amd-34829353422", "AUTO")
    intel = probe("ci-intel-34831998568", "AUTO")
    compatible = probe("ci-intel-34831998568", "COMPATIBLE")
    assert "AMD EPYC 7763" in amd["cpu_model"]
    assert "Intel" in intel["cpu_model"] and "8370C" in intel["cpu_model"]
    assert intel["threads"] == compatible["threads"] == 4
    assert compatible["subjects"] == amd["subjects"]
    _check_retained_auto_reductions(amd["subjects"], intel["subjects"])


def test_full_pair_four_thread_static_reductions():
    retained = ROOT.parent / "reference-cpu-full-pair-v1"

    def subjects(host, model, mode):
        probe = json.loads((retained / host / f"probe-{mode}.json").read_text())
        assert model in probe["cpu_model"]
        assert probe["threads"] == 4
        assert probe["environment"]["MKL_CBWR"] == mode
        assert probe["environment"]["MKL_DEBUG_CPU_TYPE"] is None
        return probe["subjects"]

    amd = subjects("amd-epyc-7763", "AMD EPYC 7763", "AUTO")
    intel = subjects("intel-xeon-8573c", "8573C", "AUTO")
    assert subjects("amd-epyc-7763", "AMD EPYC 7763", "COMPATIBLE") == amd
    assert subjects("intel-xeon-8573c", "8573C", "COMPATIBLE") == amd
    _check_retained_auto_reductions(amd, intel)


def _check_retained_auto_reductions(amd, intel):
    """Exact differences in the archived static probes only, never atlas tolerances."""
    changed = {}
    residual_deltas = []
    assert len(amd) == 5
    for index, (left, right) in enumerate(zip(amd, intel, strict=True), start=1):
        assert left["subject"] == right["subject"] == f"subject-{index:02}.vtk"
        assert left["gradient_sha256"] == right["gradient_sha256"]
        for subject in (left, right):
            terms = subject["terms"]
            assert [t["term"] for t in terms] == ["source_self", "target_self", "cross"]
            # Round the sum before subtracting, as in tools/probe_reference_cpu.py.
            source, target, cross = (np.float32(t["dot_float32"]) for t in terms)
            assert float(source + target - np.float32(2) * cross) == subject["residual"]
        residual_deltas.append(right["residual"] - left["residual"])
        for a, b in zip(left["terms"], right["terms"], strict=True):
            assert a["left_sha256"] == b["left_sha256"]
            assert a["right_sha256"] == b["right_sha256"]
            if a["dot_float32"] != b["dot_float32"]:
                changed[index, a["term"]] = b["dot_float32"] - a["dot_float32"]
            assert abs(a["dot_float64"] - b["dot_float64"]) <= 8.881784197001252e-16

    step = 2**-21  # Observed float32 dot increment, Intel minus AMD.
    assert changed == {
        (1, "target_self"): step,
        (2, "cross"): step,
        (3, "cross"): step,
        (4, "cross"): -step,
        (5, "cross"): step,
    }
    assert residual_deltas == [0, -2 * step, -2 * step, 2 * step, -2 * step]
