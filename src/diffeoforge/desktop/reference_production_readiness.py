"""Storage checks for every reference run and additional production recovery gates."""

from __future__ import annotations

import math
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from diffeoforge.config import resolve_output_directory
from diffeoforge.desktop.reference_runtime_estimate import (
    SurfaceWorkload,
    cohort_workload,
    surface_workload,
)
from diffeoforge.desktop.reference_surface_memory import (
    SurfaceMemory,
    resume_surface_memory,
    surface_memory,
)
from diffeoforge.report import PreflightResult

if TYPE_CHECKING:
    from diffeoforge.runs import ResumeSourceEvidence

PRODUCTION_SUBJECT_THRESHOLD = 250
PRODUCTION_FACE_THRESHOLD = 8_000
MAX_PRODUCTION_CHECKPOINT_INTERVAL = 5
OUTPUT_SERIALIZATION_SAFETY_FACTOR = 1.25
RESUME_STORAGE_COPIES = 2
MINIMUM_FREE_DISK_RESERVE_BYTES = 2 * 1024**3


def _template_export(
    *, subjects: int, timepoints: int, points: int, cells: int, source_bytes: int
) -> tuple[int, int]:
    """All native flows and final surfaces carry the template's connectivity."""
    coordinate_bytes = points * 3 * 32
    index_digits = len(str(max(points - 1, 0)))
    connectivity_bytes = cells * (3 * (index_digits + 1) + 3)
    mesh_bytes = max(source_bytes, 4096 + coordinate_bytes + connectivity_bytes)
    count = 1 + subjects * (timepoints + 1)
    return count, math.ceil(count * mesh_bytes * OUTPUT_SERIALIZATION_SAFETY_FACTOR)


def _gb(size: int) -> str:
    if 0 < size < 100_000_000:
        return "<0.1 GB"
    return f"{size / 1_000_000_000:,.1f} GB"


@dataclass(frozen=True)
class ReferenceProductionReadiness:
    """Measured prelaunch storage and recovery contract for one reviewed cohort."""

    production_scale: bool
    subject_count: int
    maximum_subject_faces: int
    template_faces: int
    timepoints: int
    checkpoint_interval: int
    projected_vtk_file_count: int
    projected_output_bytes: int
    required_free_bytes: int
    observed_free_bytes: int
    output_root: Path
    reserve_name: str
    recovery_blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    surface_workload: SurfaceWorkload | None = None
    memory: SurfaceMemory = SurfaceMemory()

    @property
    def storage_summary(self) -> str:
        missing = max(0, self.required_free_bytes - self.observed_free_bytes)
        return (
            f"{_gb(self.observed_free_bytes)} free · {_gb(self.required_free_bytes)} required"
            f" · {_gb(missing)} missing"
        )

    @property
    def blockers(self) -> tuple[str, ...]:
        if self.observed_free_bytes < self.required_free_bytes:
            shortage = f"Insufficient {self.reserve_name}. {self.storage_summary}"
            return (*self.recovery_blockers, shortage)
        return self.recovery_blockers

    @property
    def ready(self) -> bool:
        return not self.blockers

    def refresh_disk_space(self) -> ReferenceProductionReadiness:
        return replace(self, observed_free_bytes=_free_bytes(self.output_root, None))


def _nearest_existing_directory(path: Path) -> Path:
    candidate = path
    while not candidate.exists():
        parent = candidate.parent
        if parent == candidate:
            raise OSError(f"No existing parent could be found for output root: {path}")
        candidate = parent
    if not candidate.is_dir():
        candidate = candidate.parent
    return candidate


def _free_bytes(output_root: Path, observed_free_bytes: int | None) -> int:
    if observed_free_bytes is None:
        return int(shutil.disk_usage(_nearest_existing_directory(output_root)).free)
    if isinstance(observed_free_bytes, bool) or observed_free_bytes < 0:
        raise ValueError("observed_free_bytes must be a nonnegative integer")
    return int(observed_free_bytes)


def _production_warnings(
    *,
    device: str,
    output_root: Path,
) -> list[str]:
    warnings: list[str] = []
    if device != "cuda":
        warnings.append(
            "Production-scale execution is configured for CPU only. This is allowed, "
            "but the intended RTX/KeOps route should be benchmarked before the full run."
        )
    if len(str(output_root)) > 120:
        warnings.append(
            "The configured output root is long. A short local project path reduces "
            "Windows/WSL path and generated-filename risk for thousands of artifacts."
        )
    warnings.append(
        "Projected output bytes are a conservative planning estimate, not observed "
        "peak disk use; qualification must measure the final cohort."
    )
    return warnings


def assess_reference_production_readiness(
    preflight: PreflightResult,
    *,
    observed_free_bytes: int | None = None,
) -> ReferenceProductionReadiness:
    """Assess only engineering readiness; do not infer scientific suitability."""

    if not isinstance(preflight, PreflightResult):
        raise TypeError("preflight must be a PreflightResult")
    config = preflight.config
    subject_count = len(preflight.subjects)
    maximum_subject_faces = max(subject.cells for subject in preflight.subjects)
    template_faces = int(preflight.template.cells)
    timepoints = int(config["model"]["deformation"]["timepoints"])
    checkpoint_interval = int(config["optimization"]["save_every_n_iterations"])
    workload = cohort_workload(preflight)
    memory = surface_memory(preflight)
    production_scale = bool(
        subject_count >= PRODUCTION_SUBJECT_THRESHOLD
        and max(maximum_subject_faces, template_faces) >= PRODUCTION_FACE_THRESHOLD
    )

    # Deformetrica retains one trajectory mesh per subject and time point, one
    # final reconstruction per subject, and the estimated template. The safety
    # factor covers ASCII formatting and small metadata differences without
    # pretending to be an observed byte-exact forecast.
    projected_vtk_file_count, projected_output_bytes = _template_export(
        subjects=subject_count, timepoints=timepoints, points=preflight.template.points,
        cells=template_faces, source_bytes=preflight.template.bytes,
    )
    # Reserve enough room for the first immutable run and one immutable resume
    # successor. Source data outside the project are not counted as available
    # working storage.
    required_free_bytes = (
        RESUME_STORAGE_COPIES
        * (preflight.total_input_bytes + projected_output_bytes)
        + MINIMUM_FREE_DISK_RESERVE_BYTES
    )
    output_root = resolve_output_directory(config, preflight.config_path)
    free_bytes = _free_bytes(output_root, observed_free_bytes)

    blockers: list[str] = []
    warnings: list[str] = []
    if workload.warning:
        warnings.append(workload.warning)
    if notice := memory.warning():
        warnings.append(notice)
    if production_scale:
        if checkpoint_interval > MAX_PRODUCTION_CHECKPOINT_INTERVAL:
            blockers.append(
                "Production-scale runs must save a checkpoint at least every "
                f"{MAX_PRODUCTION_CHECKPOINT_INTERVAL} iterations; the reviewed value is "
                f"{checkpoint_interval}."
            )
        warnings.extend(
            _production_warnings(
                device=str(config["runtime"]["device"]),
                output_root=output_root,
            )
        )

    return ReferenceProductionReadiness(
        production_scale=production_scale,
        subject_count=subject_count,
        maximum_subject_faces=maximum_subject_faces,
        template_faces=template_faces,
        timepoints=timepoints,
        checkpoint_interval=checkpoint_interval,
        projected_vtk_file_count=projected_vtk_file_count,
        projected_output_bytes=projected_output_bytes,
        required_free_bytes=required_free_bytes,
        observed_free_bytes=free_bytes,
        output_root=output_root,
        reserve_name="run-plus-resume reserve",
        surface_workload=workload,
        memory=memory,
        recovery_blockers=tuple(blockers),
        warnings=tuple(warnings),
    )


def assess_reference_resume_production_readiness(
    evidence: ResumeSourceEvidence,
    *,
    observed_free_bytes: int | None = None,
) -> ReferenceProductionReadiness:
    """Recheck production cadence and successor storage from protected run evidence."""

    manifest: Mapping[str, Any] = evidence.manifest
    config = manifest["effective_config"]
    inputs = manifest["inputs"]
    subjects = [item for item in inputs if item["role"] == "subject"]
    templates = [item for item in inputs if item["role"] == "template"]
    if len(templates) != 1 or not subjects:
        raise ValueError("Resume source input evidence is incomplete")
    subject_count = int(manifest["input_count"]["subjects"])
    if subject_count != len(subjects):
        raise ValueError("Resume source subject count differs from its input evidence")
    subject_faces = [int(item["geometry"]["cells"]) for item in subjects]
    template_geometry = templates[0]["geometry"]
    template_faces = int(template_geometry["cells"])
    input_bytes = sum(int(item["geometry"]["bytes"]) for item in inputs)
    timepoints = int(config["model"]["deformation"]["timepoints"])
    checkpoint_interval = int(config["optimization"]["save_every_n_iterations"])
    maximum_subject_faces = max(subject_faces)
    memory = resume_surface_memory(manifest)
    workload = surface_workload(template_faces, [
        (str(item.get("staged_path") or f"Specimen {i + 1}"), subject_faces[i])
        for i, item in enumerate(subjects)
    ])
    production_scale = bool(
        subject_count >= PRODUCTION_SUBJECT_THRESHOLD
        and max(maximum_subject_faces, template_faces) >= PRODUCTION_FACE_THRESHOLD
    )
    projected_vtk_file_count, geometric_projection = _template_export(
        subjects=subject_count, timepoints=timepoints,
        points=int(template_geometry.get("points", 3 * template_faces)),
        cells=template_faces, source_bytes=int(template_geometry["bytes"]),
    )
    observed_output_bytes = int(evidence.result["outputs"]["total_bytes"])
    history = evidence.morphospace_history
    history_bytes = history.field_bytes if history else 0
    # Geometric projections exclude measured fields; observed output already
    # includes them when the source actually published its history.
    if history and history.field_directory == "resume":
        observed_output_bytes += history_bytes
    projected_output_bytes = max(geometric_projection + history_bytes, observed_output_bytes)
    # The source already exists. Recheck that one complete immutable successor
    # still fits before any copied input or checkpoint is written.
    required_free_bytes = (
        input_bytes + history_bytes + projected_output_bytes + MINIMUM_FREE_DISK_RESERVE_BYTES
    )
    output_root = evidence.source_run.parent
    free_bytes = _free_bytes(output_root, observed_free_bytes)

    blockers: list[str] = []
    warnings: list[str] = []
    if workload.warning:
        warnings.append(workload.warning)
    if notice := memory.warning():
        warnings.append(notice)
    if production_scale:
        if checkpoint_interval > MAX_PRODUCTION_CHECKPOINT_INTERVAL:
            blockers.append(
                "Production-scale resume requires a checkpoint at least every "
                f"{MAX_PRODUCTION_CHECKPOINT_INTERVAL} iterations; the protected value is "
                f"{checkpoint_interval}."
            )
        warnings.extend(
            _production_warnings(
                device=str(config["runtime"]["device"]),
                output_root=output_root,
            )
        )

    return ReferenceProductionReadiness(
        production_scale=production_scale,
        subject_count=subject_count,
        maximum_subject_faces=maximum_subject_faces,
        template_faces=template_faces,
        timepoints=timepoints,
        checkpoint_interval=checkpoint_interval,
        projected_vtk_file_count=projected_vtk_file_count,
        projected_output_bytes=projected_output_bytes,
        required_free_bytes=required_free_bytes,
        observed_free_bytes=free_bytes,
        output_root=output_root,
        reserve_name="immutable-successor reserve",
        surface_workload=workload,
        memory=memory,
        recovery_blockers=tuple(blockers),
        warnings=tuple(warnings),
    )
