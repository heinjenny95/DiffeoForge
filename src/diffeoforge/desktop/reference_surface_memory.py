"""Advisory array sizes for surface work. Never allocate a mesh or probe CUDA here."""

from __future__ import annotations

from dataclasses import dataclass

from diffeoforge.reference_production import active
from diffeoforge.reference_surface_blocks import PROFILE, PROFILES, bind_surface_blocks, tile_size
from diffeoforge.report import PreflightResult

_MIB = 1024**2


def _available_ram() -> int | None:
    try:
        import psutil
    except (ImportError, OSError, MemoryError):
        return None
    try:
        return max(0, int(psutil.virtual_memory().available))
    except (psutil.Error, OSError, AttributeError, TypeError, ValueError, OverflowError,
            MemoryError, NotImplementedError):
        return None


def _amount(size: int) -> str:
    if size >= 10**9:
        return f"{size / 10**9:,.1f} GB"
    return f"{size / _MIB:,.1f} MiB" if size >= _MIB else "<1 MiB"


@dataclass(frozen=True)
class SurfaceMemory:
    """Approximate component sizes, independent of free space and run duration."""

    host_bytes: int = 0
    cuda_operand_bytes: int = 0

    def largest(self, other: SurfaceMemory) -> SurfaceMemory:
        # Sequential studies need the largest of each component, not their sum.
        return SurfaceMemory(
            max(self.host_bytes, other.host_bytes),
            max(self.cuda_operand_bytes, other.cuda_operand_bytes),
        )

    def warning(self) -> str:
        if not self.host_bytes:
            return ""
        available = _available_ram()
        tight = available is not None and 2 * self.host_bytes >= available
        if self.host_bytes < 512 * _MIB and not tight:
            return ""
        advice = "Low RAM headroom" if tight else "Check memory before starting"
        ram = ("available host RAM unknown" if available is None
               else f"{_amount(available)} of host RAM available")
        gpu = ""
        if self.cuda_operand_bytes:
            gpu = (f" One surface comparison uses ~{_amount(self.cuda_operand_bytes)} "
                   "for CUDA inputs alone. Check free VRAM on the selected GPU.")
        return (
            f"{advice} · model or QC arrays ~{_amount(self.host_bytes)}, {ram}.{gpu} "
            "Peak use can be higher. Allow for gradients and check runtime limits."
        )


def _plan(config, template, subjects, *, blocked: bool) -> SurfaceMemory:
    """Each mesh is a pair of Python integers (number of vertices, number of faces)."""
    runtime = config["runtime"]
    scalar = 4 if runtime.get("precision") == "float32" else 8
    times = int(config["model"]["deformation"]["timepoints"])
    meshes = [template, *subjects]
    largest = max(faces for _, faces in meshes)
    # One copy of coordinates, int64 connectivity, centres and normals,
    # plus separate weights for Varifold.
    # Deformetrica's kernel mode retains model arrays on the host even on CUDA.
    columns = 6 if config["model"].get("attachment", {}).get("type") == "current" else 7
    geometry = sum(points * 3 * scalar + faces * (3 * 8 + columns * scalar)
                   for points, faces in meshes)
    if active(config):
        # target_terms retains independent copies of both original arrays
        # to detect in-place changes. All targets can be resident together.
        geometry += sum(points * 3 * scalar + faces * 3 * 8 for points, faces in subjects)
    flow = len(subjects) * times * template[0] * 3 * scalar
    rows = min(largest, tile_size(config)) if blocked else largest
    gpu = 0
    scratch = 0
    if runtime.get("device") == "cuda":
        # Two surface operands, each with a centre, direction and (for
        # Varifold) area. KeOps never needs a dense face-by-face matrix.
        gpu = 2 * rows * columns * scalar
    elif runtime.get("kernel_backend") == "torch":
        # Only v2 retains xyz differences, their squares and a reduced
        # scalar per pair. Older adapters budget one dense matrix.
        pair_scalars = 7 if runtime.get("surface_reduction") == PROFILE else 1
        scratch = rows * rows * scalar * pair_scalars

    # Full-resolution point-to-surface QC runs separately. Budget both
    # copies of the largest mesh, its spatial tree and the retained partner.
    # The worker builds one tree at a time even for bidirectional distances.
    def tree(m):
        return m[0] * 48 + m[1] * 180

    def retained(m):
        return sum(m) * 24

    qc = max(
        tree(template) + max(map(retained, subjects)),
        retained(template) + max(map(tree, subjects)),
    )
    return SurfaceMemory(max(geometry + flow + scratch, qc), gpu)


def surface_memory(preflight: PreflightResult) -> SurfaceMemory:
    template = preflight.template
    # Apply preparation's default to a private copy. Resumes use only
    # the reduction recorded in their effective configuration.
    config = {**preflight.config, "runtime": dict(preflight.config["runtime"])}
    bind_surface_blocks(config, template, preflight.subjects)
    return _plan(
        config, (template.points, template.cells),
        [(s.points, s.cells) for s in preflight.subjects],
        blocked=config["runtime"].get("surface_reduction") in PROFILES,
    )


def resume_surface_memory(manifest) -> SurfaceMemory:
    """A continuation keeps its recorded reduction, even on a large cohort."""
    # Discovery can provide only a summary of a verified older source. A
    # missing planning input must never hide an otherwise resumable result.
    if "effective_config" not in manifest or not manifest.get("inputs"):
        return SurfaceMemory()
    config = manifest["effective_config"]
    meshes = [(item["role"], item["geometry"]) for item in manifest["inputs"]
              if item["role"] in ("subject", "template")]
    (template,) = (m for role, m in meshes if role == "template")

    def numbers(m):
        faces = int(m["cells"])
        return int(m.get("points", 3 * faces)), faces

    return _plan(
        config, numbers(template), [numbers(m) for role, m in meshes if role == "subject"],
        blocked=config["runtime"].get("surface_reduction") in PROFILES,
    )
