"""Full-size planning must remain bounded and separate from fit acceptance."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_desktop_reference_production_readiness import _preflight

from diffeoforge import reference_surface_blocks as blocks
from diffeoforge.desktop import reference_surface_memory as memory
from diffeoforge.desktop.reference_production_readiness import (
    assess_reference_production_readiness,
)
from diffeoforge.reference_production import PROFILE


def _large(tmp_path, device="cuda"):
    pf = _preflight(tmp_path, subjects=2, faces=100_000, device=device)
    pf.config["runtime"].update(
        production_profile=PROFILE, precision="float64", kernel_backend="keops",
    )
    huge = replace(pf.subjects[0], points=5_000_002, cells=10_000_000)
    return replace(pf, subjects=(huge, pf.subjects[1]))


def test_full_mesh_memory_shortage_is_advisory_for_small_cohort(tmp_path, monkeypatch):
    pf = _large(tmp_path)
    monkeypatch.setattr(memory, "_available_ram", lambda: 10**9)
    gate = assess_reference_production_readiness(pf, observed_free_bytes=10**12)
    assert gate.ready and not gate.production_scale
    # The target tree dominates, even though its attachment is streamed.
    assert gate.memory.host_bytes == 48 * 5_000_002 + 180 * 10_000_000 + 24 * (50_002 + 100_000)
    assert gate.memory.cuda_operand_bytes == 2 * blocks.KEOPS_TILE * 7 * 8
    assert "Low RAM headroom" in gate.memory.warning()
    assert "Check free VRAM" in gate.memory.warning()
    assert gate.memory.warning() in gate.warnings
    monkeypatch.setattr(memory, "_available_ram", lambda: None)
    assert "host RAM unknown" in gate.memory.warning()
    assert "Low RAM headroom" not in gate.memory.warning()


def test_resume_preserves_original_unblocked_operands(tmp_path):
    assert not memory.resume_surface_memory({"input_count": {"subjects": 4}}).warning()
    pf = _large(tmp_path)
    manifest = {
        "effective_config": pf.config,
        "inputs": [{"role": "template" if i == 0 else "subject", "geometry": vars(m)}
                   for i, m in enumerate((pf.template, *pf.subjects))],
    }
    original = memory.resume_surface_memory(manifest)
    assert original.cuda_operand_bytes == 2 * 10_000_000 * 7 * 8
    pf.config["runtime"]["surface_reduction"] = blocks.PROFILE
    assert memory.resume_surface_memory(manifest) == memory.surface_memory(pf)


def test_torch_dense_scratch_and_streaming_are_distinct(tmp_path):
    pf = _large(tmp_path, device="cpu")
    pf.config["runtime"]["kernel_backend"] = "torch"
    streamed = memory.surface_memory(pf)
    assert streamed.host_bytes < 3 * 10**9
    assert not streamed.cuda_operand_bytes and "VRAM" not in streamed.warning()
    del pf.config["runtime"]["production_profile"]
    dense = memory.surface_memory(pf)
    assert dense.host_bytes > 8 * 10_000_000**2


def test_long_template_trajectory_and_serial_study_planning(tmp_path):
    pf = _preflight(tmp_path, subjects=100, faces=100_000, device="cpu")
    pf.config["model"]["deformation"]["timepoints"] = 100
    plan = memory.surface_memory(pf)
    assert plan.host_bytes >= pf.template.points * 3 * 8 * 100 * 100
    assert plan.largest(plan) == plan
    another = memory.SurfaceMemory(10, 200)
    assert plan.largest(another) == memory.SurfaceMemory(plan.host_bytes, 200)


def test_full_cohort_counts_frozen_target_copies_and_cpu_pair_workspace():
    config = {
        "runtime": {"device": "cpu", "kernel_backend": "torch", "production_profile": PROFILE,
                    "precision": "float64", "surface_reduction": blocks.PROFILE},
        "model": {"deformation": {"timepoints": 3}, "attachment": {"type": "varifold"}},
    }
    plan = memory._plan(config, (50, 100), [(500, 1000)] * 8, blocked=True)
    geometry = (50 + 8 * 500) * 24 + (100 + 8 * 1000) * 80
    trajectory = 8 * 3 * 50 * 24
    copies = 8 * (500 + 1000) * 24
    assert plan.host_bytes == geometry + trajectory + copies + 7 * 512**2 * 8


@pytest.mark.parametrize("faces", [128, 1024])
def test_cpu_workspace_follows_new_or_retained_reduction(faces):
    runtime = dict(device="cpu", kernel_backend="torch", production_profile=PROFILE,
                   precision="float64")
    config = {"runtime": runtime, "model": {"deformation": {"timepoints": 3}}}
    mesh = SimpleNamespace(points=faces // 2, cells=faces)
    preflight = SimpleNamespace(config=config, template=mesh, subjects=[mesh])
    manifest = {
        "effective_config": config,
        "inputs": [{"role": role, "geometry": vars(mesh)} for role in ("template", "subject")],
    }
    fixed = 2 * (mesh.points * 24 + faces * 80) + 3 * mesh.points * 24
    fixed += (mesh.points + faces) * 24
    tile = min(faces, blocks.TORCH_TILE) ** 2 * 8
    assert memory.surface_memory(preflight).host_bytes == fixed + 7 * tile
    assert "surface_reduction" not in runtime
    assert memory.resume_surface_memory(manifest).host_bytes == fixed + faces**2 * 8
    for profile, scalars in ((blocks.PREVIOUS, 1), (blocks.PROFILE, 7)):
        runtime["surface_reduction"] = profile
        assert memory.surface_memory(preflight).host_bytes == fixed + scalars * tile
        assert memory.resume_surface_memory(manifest).host_bytes == fixed + scalars * tile
