"""A bounded nested basis test, retaining the saved singleton's initial field."""

import math
from functools import lru_cache
from pathlib import Path

import numpy as np

from diffeoforge.pilot_control_capacity import MAX_CONTROLS


def controls_for(record, candidate_id):
    """Return the selected arm's basis, or the historical shared basis."""
    comparison = record.get("early_density_comparison")
    if not comparison or candidate_id == comparison["denser_candidate_id"]:
        return record["controls"]
    if candidate_id != comparison["reference_candidate_id"]:
        raise ValueError("Unknown control-density comparison candidate")
    retained = record["refinement"]
    return dict(retained["source_controls"], count=comparison["initial_control_count"],
                spacing=retained["reference"]["values"]["initial_control_point_spacing"])


def refinement_for(record, candidate_id):
    """The matched reference retains the learned field on its original basis."""
    refinement = record.get("refinement") or {}
    comparison = record.get("early_density_comparison")
    if not comparison or candidate_id == comparison["denser_candidate_id"]:
        return refinement
    if candidate_id != comparison["reference_candidate_id"]:
        raise ValueError("Unknown control-density comparison candidate")
    return dict(version=refinement["version"], reference=refinement["reference"],
                initialization="learned", momenta=refinement["source_momenta"],
                source_run_sha256=refinement["reference"]["binding"]["run_manifest_sha256"],
                reason="Same frozen basis and retained initial field as the density comparison.")


def _reserve_grid(grid, spacing, count):
    """Sample a denser candidate lattice inside the same box, keeping separation."""
    lo, hi = grid.min(0), grid.max(0)
    span = hi - lo
    # Start with the widest legal range per axis. At each step split the
    # coarsest axis that still allows >= 1/4 spacing between all new sites.
    shape = np.ones(3, dtype=int)
    while math.prod(shape) < 2 * count:
        eligible = span / shape > spacing * .25
        if not eligible.any():
            break
        steps = span / np.maximum(shape - 1, 1)
        shape[np.argmax(np.where(eligible, steps, -1.))] += 1
    axes = [np.linspace(a, b, int(n)) if n > 1 else np.array([(a + b) / 2])
            for a, b, n in zip(lo, hi, shape, strict=True)]
    return np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)


def extend(points, spacing, *, target_count=None):
    count = math.ceil(len(points) * 1.5) if target_count is None else target_count
    if type(count) is not int or not len(points) < count <= MAX_CONTROLS:
        raise ValueError("This basis is already too large for the bounded pilot density test")
    if (points.shape != (len(points), 3) or points.dtype.kind not in "iuf"
            or not math.isfinite(spacing) or spacing <= 0):
        raise ValueError("Invalid control coordinates or spacing for a nested basis")
    # Cache only the pure lattice calculation on exact inputs. The caller still
    # reads and checks every bound file, and always receives an independent copy.
    return _lattice(points.tobytes(), points.dtype.str, spacing, count,
                    target_count is not None).copy()


@lru_cache(maxsize=8)
def _lattice(raw, dtype, spacing, count, shared):
    from diffeoforge.reference_control_density import InsufficientLattice, _augment
    from diffeoforge.reference_fit_search import control_grid

    points = np.frombuffer(raw, dtype=dtype).reshape(-1, 3)
    bounds = tuple(v for pair in zip(points.min(0), points.max(0), strict=True) for v in pair)
    grid, _ = control_grid(bounds, target=MAX_CONTROLS)

    try:
        return _augment(points, grid, spacing, target_count=count)
    except InsufficientLattice:
        if not shared:
            raise
        # control_grid's target is an upper bound, not an exact size. Keep
        # all successful legacy bases byte-identical. Only the candidate pool
        # grows here; the actual model is still bounded to the requested count.
        return _augment(points, _reserve_grid(grid, spacing, count), spacing, target_count=count)


def copy_basis(root, record):
    """Coverage and joint checks keep the chosen common grid, not screening defaults."""
    from diffeoforge import reference_calibration_study as study
    from diffeoforge.guided_feedback import verify_reference

    reference = record.get("guided", {}).get("strategy", {}).get("control_basis")
    if not reference:
        return None
    parent = verify_reference(reference)
    controls = controls_for(parent.attachment_comparison, reference["candidate_id"])
    source = study._safe_study_path(parent.study_directory, controls["copy"])
    destination = root / "method-controls.txt"
    request = (record.get("guided", {}).get("strategy") or {}).get("common_capacity_request")
    if request:
        from diffeoforge.pilot_common_capacity import points, validate

        value = record["guided"]["strategy"]["form_progress"]
        validate(request, value)
        spacing = controls["spacing"] * .8
        np.savetxt(destination, extend(points(value), spacing,
                                      target_count=request["target_count"]), fmt="%.17g")
        from diffeoforge.mesh import sha256_file

        return dict(copy=destination.name, sha256=sha256_file(destination),
                    count=request["target_count"], spacing=spacing)
    study._copy_bound(source, destination, controls["sha256"])
    return dict(controls, copy=destination.name)


def _extended(root, record, points, spacing):
    strategy = (record or {}).get("guided", {}).get("strategy") or {}
    transfer = strategy.get("common_basis_step")
    if transfer:
        from diffeoforge import reference_calibration_study as study
        from diffeoforge.guided_feedback import verify_reference

        reference = transfer["protocol"]["reference"]
        basis = verify_reference(reference)
        row = controls_for(basis.attachment_comparison, reference["candidate_id"])
        result = np.loadtxt(study._safe_study_path(basis.study_directory, row["copy"]), ndmin=2)
        if (not len(points) < len(result) <= MAX_CONTROLS
                or not np.array_equal(result[:len(points)], points)):
            raise ValueError("Shared basis must exactly embed this form's saved controls")
        return result
    capacity = strategy.get("common_capacity_request")
    return extend(points, spacing, target_count=capacity["target_count"] if capacity else None)


def write(root, request, controls, points, momenta, source, momenta_source, *, record=None):
    from diffeoforge import reference_calibration_study as study
    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_pca_deformations import _write_momenta

    spacing = controls["spacing"] * .8
    extended = _extended(root, record, points, spacing)
    initial = np.zeros((1, len(extended), 3))
    initial[:, :len(points)] = momenta
    cp, mp = root / "density-controls.txt", root / "density-momenta.txt"
    np.savetxt(cp, extended, fmt="%.17g")
    _write_momenta(mp, initial)
    old_cp, old_mp = root / "density-source-controls.txt", root / "density-source-momenta.txt"
    study._copy_bound(source, old_cp, controls["sha256"])
    study._copy_bound(momenta_source, old_mp, sha256_file(momenta_source))
    def row(p):
        return dict(copy=p.name, sha256=sha256_file(p))

    return dict(controls=dict(row(cp), count=len(extended), spacing=spacing),
                refinement=dict(request, initialization="nested",
                    reason="Retain every saved control point and momentum; add zero-momentum "
                    "points. New optimizer history and fresh visual review are required.",
                    momenta=row(mp), source_controls=row(old_cp), source_momenta=row(old_mp),
                    source_momenta_relative=study._relative_path(
                        Path(request["reference"]["directory"]),
                        momenta_source)))


def verify(root, manifest, record):
    """Validate the exact field embedding, not merely a density label."""
    from diffeoforge import reference_calibration_study as study
    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_pca import read_deformetrica_momenta

    request = record["refinement"]
    arrays = {}
    for key in ("source_controls", "source_momenta", "momenta"):
        row = request[key]
        path = study._safe_study_path(root, row["copy"])
        if sha256_file(path) != row["sha256"]:
            raise ValueError("Nested refinement field bytes changed")
        arrays[key] = (np.loadtxt(path, ndmin=2) if key == "source_controls" else
                       read_deformetrica_momenta(path, allow_singleton=True))
    old = arrays["source_controls"]
    points = np.loadtxt(study._safe_study_path(root, record["controls"]["copy"]), ndmin=2)
    values, previous = manifest["plan"]["baseline_effective_values"], request["reference"]["values"]
    transfer = (record.get("guided", {}).get("strategy") or {}).get("common_basis_step")
    shared_values = transfer["protocol"]["reference"]["values"] if transfer else previous
    if (record["guided"].get("goal") != "density"
            or set(record["methods"].values()) != {request["reference"]["method"]}
            or any(values[k] != shared_values[k] for k in shared_values
                   if k != "initial_control_point_spacing")
            or values["initial_control_point_spacing"]
            != previous["initial_control_point_spacing"] * .8
            or record["controls"]["spacing"] != values["initial_control_point_spacing"]
            or not np.array_equal(points, _extended(
                root, record, old, record["controls"]["spacing"]))
            or arrays["momenta"].shape != (1, len(points), 3)
            or not np.array_equal(arrays["momenta"][:, :len(old)], arrays["source_momenta"])
            or np.any(arrays["momenta"][:, len(old):] != 0)):
        raise ValueError("Nested refinement must preserve its source field exactly")
    from diffeoforge.guided_feedback import verify_reference
    reference = request["reference"]
    parent = verify_reference(reference)
    candidate = next(c for c in parent.candidates
                     if c.candidate_id == reference["candidate_id"])
    run = study.calibration_candidate_run_directory(candidate)
    original = study._safe_study_path(parent.study_directory, request["source_momenta_relative"])
    if (request["source_controls"]["sha256"]
            != controls_for(parent.attachment_comparison, reference["candidate_id"])["sha256"]
            or not original.resolve().is_relative_to(run.resolve())
            or sha256_file(original) != request["source_momenta"]["sha256"]):
        raise ValueError("Nested refinement source differs from the retained fitted field")
