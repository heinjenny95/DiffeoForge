"""Pilot screening against originals, followed by full-target fitting.

New searches retain the original targets unless a checked approximation
is requested explicitly. Display proxies never serve as fit inputs.
"""

from __future__ import annotations

import copy
import os
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import numpy as np

from diffeoforge.config import load_config, validate_schema
from diffeoforge.mesh import (
    inspect_vtk,
    read_vtk_arrays_with_metadata,
    sha256_file,
    write_vtk_polydata,
)
from diffeoforge.reference_calibration import CalibrationCandidate, _canonical_hash

VERSION = "surface-fit-search-v1"
TARGET_FACES = 20_000
SAMPLES = 2048


def surface_samples(vertices, faces, count=SAMPLES, *, seed=20261001):
    """Fixed-seed equal-area samples; independent of source vertex density."""
    from diffeoforge._surface_distance import _scale_exponent

    v, f = np.asarray(vertices, float), np.asarray(faces, int)
    if not v.size or not f.size:
        raise ValueError("Surface sampling needs finite positive area")
    exponent = _scale_exponent(v)
    scaled = np.ldexp(v, -exponent) if exponent else v
    # Keep one weight per face for the original global sum and cumulative
    # order. Only the corner and cross-product temporaries are blockwise.
    areas = np.empty(len(f), dtype=np.float64)
    for start in range(0, len(f), 65536):
        block = f[start:start + 65536]
        a = scaled[block[:, 0]]
        normals = np.cross(scaled[block[:, 1]] - a, scaled[block[:, 2]] - a)
        size = np.max(np.abs(normals), axis=1)
        extreme = (size > 2.**500) | ((size > 0) & (size < 2.**-500))
        if extreme.any():
            size[extreme] = np.hypot.reduce(normals[extreme], axis=1)
            size[~extreme] = np.linalg.norm(normals[~extreme], axis=1)
            areas[start:start + len(block)] = size
        else:
            areas[start:start + len(block)] = np.linalg.norm(normals, axis=1)
    if not np.isfinite(areas).all() or not areas.sum() > 0:
        raise ValueError("Surface sampling needs finite positive area")
    # Stratified area selection avoids randomly missing entire large faces.
    rng = np.random.default_rng(seed)
    idx = np.searchsorted(np.cumsum(areas), (np.arange(count) + 0.5) * areas.sum() / count)
    u, w = rng.random((2, count))
    u = np.sqrt(u)
    chosen = f[idx]
    return ((1 - u[:, None]) * v[chosen[:, 0]]
            + (u * (1 - w))[:, None] * v[chosen[:, 1]]
            + (u * w)[:, None] * v[chosen[:, 2]])


def distances_to_surface(points, vertices, faces):
    """Unsigned Float64 point-to-triangle distance on the complete opposing mesh."""
    from diffeoforge.mesh_filter_worker import run_mesh_filter

    values = run_mesh_filter(
        "distances", vertices=np.asarray(vertices, float),
        faces=np.asarray(faces, np.int32), points=np.asarray(points, float),
    )["distances"]
    return _checked_distances(values, len(points))


def _checked_distances(values, count):
    if values.shape != (count,) or not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Nonfinite surface distances")
    return values


def grouped_surface_distances(groups, vertices, faces):
    """Use one full-surface index, preserving point order and empty groups."""
    arrays = [np.asarray(group, float).reshape(-1, 3) for group in groups]
    counts = [len(group) for group in arrays]
    if not sum(counts):
        return [np.empty(0, float) for _ in arrays]
    values = distances_to_surface(np.concatenate(arrays), vertices, faces)
    return list(np.split(values, np.cumsum(counts)[:-1]))


def independent_surface_distances(queries, *, legacy=False):
    """Run grouped queries on distinct surfaces under one bounded worker at a time."""
    from diffeoforge.mesh_filter_worker import independent_measurements

    sizes = []

    def requests():
        for groups, vertices, faces in queries:
            arrays = [np.asarray(group, float).reshape(-1, 3) for group in groups]
            counts = [len(group) for group in arrays]
            sizes.append(counts)
            if sum(counts):
                request = dict(vertices=np.asarray(vertices, float),
                               faces=np.asarray(faces, np.int32), points=np.concatenate(arrays))
                if legacy:
                    request["legacy_distance"] = np.array(True)
                yield request

    measured = iter(independent_measurements("distances", requests()))
    results = []
    for counts in sizes:
        if sum(counts):
            values = _checked_distances(next(measured), sum(counts))
            results.append(list(np.split(values, np.cumsum(counts)[:-1])))
        else:
            results.append([np.empty(0, float) for _ in counts])
    return results


def surface_fit(first, second):
    return _surface_fit_arrays(first.vertices, first.triangles, second.vertices, second.triangles)


def _surface_fit_arrays(av, af, bv, bf):
    (forward,), (reverse,) = independent_surface_distances([
        ([surface_samples(av, af)], bv, bf),
        ([surface_samples(bv, bf)], av, af),
    ])
    directions = (forward, reverse)
    diagonal = float(np.linalg.norm(np.ptp(np.asarray(av), axis=0)))
    if not diagonal > 0:
        raise ValueError("Original surface has no spatial extent")
    return {
        "p95": max(float(np.quantile(d, 0.95)) for d in directions),
        "p99": max(float(np.quantile(d, 0.99)) for d in directions),
        "mean": max(float(np.mean(d)) for d in directions),
        "diagonal": diagonal,
    }


def control_grid(bounds, target=200):
    lo, hi = np.asarray(bounds)[::2], np.asarray(bounds)[1::2]
    span = hi - lo
    if not np.isfinite(span).all() or not span.max() > 0:
        raise ValueError("Control grid requires nonzero finite bounds")
    if type(target) is not int or not 27 <= target <= 2000:
        raise ValueError("Control-grid target must be between 27 and 2000")
    spacing = float(span.max()) / (6 * (target / 200) ** (1 / 3))
    for _ in range(80):
        shape = np.maximum(3, np.ceil(span / spacing).astype(int) + 1)
        if np.prod(shape) <= target:
            break
        spacing *= 1.08
    axes = [
        np.linspace(a, b, int(n)) if b > a else np.linspace(a - spacing, a + spacing, int(n))
        for a, b, n in zip(lo, hi, shape, strict=True)
    ]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    return grid, spacing


def _working_target(root, row, width, original_only):
    """Keep packed arrays local to one subject and bind unmodified VTK bytes."""
    from diffeoforge import reference_calibration_study as study
    from diffeoforge.screening_detail import prepare_target

    source = root / row["copy"]
    metadata, vertices, faces = read_vtk_arrays_with_metadata(source)
    if metadata.sha256 != row["sha256"]:
        raise ValueError("Original target changed during screening preparation")
    vertices, faces, detail = prepare_target(
        vertices, faces, attachment_width=width, target_faces=TARGET_FACES,
        allow_reduction=not original_only,
    )
    if original_only:
        # The study already holds a checksum-bound copy in inputs/subjects.
        # Reuse it even on a successor instead of re-encoding a large mesh.
        return dict(**row, source_sha256=row["sha256"], faces=len(faces), detail_check=detail)
    dst = root / "working-targets" / row["filename"]
    if detail["status"] == "original":
        study._copy_bound(source, dst, row["sha256"])
    else:
        dst.parent.mkdir(exist_ok=True)
        write_vtk_polydata(dst, vertices, faces, title="DiffeoForge scientific screening target")
    return dict(
        filename=row["filename"], copy=dst.relative_to(root).as_posix(), sha256=sha256_file(dst),
        source_sha256=row["sha256"], faces=len(faces), detail_check=detail,
    )


def prepare_working_targets(root, manifest, search):
    from diffeoforge import reference_calibration_study as study

    width = min(
        r["parameter_values"].get(
            "attachment_kernel_width", manifest["plan"]["baseline_effective_values"][
                "attachment_kernel_width"
            ]
        )
        for r in manifest["plan"]["stages"][0]["candidates"]
    )

    if search.get("sequence"):
        info = search["sequence"]
        parent = Path(info["root"])
        if not root.resolve().is_relative_to(parent.resolve()) or (
            sha256_file(parent / study.STUDY_MANIFEST) != info["root_sha256"]
        ):
            raise ValueError("Working-target source changed")
        bound = study._verify_manifest(parent)
        if bound["inputs"]["template"]["sha256"] != manifest["inputs"]["template"]["sha256"]:
            raise ValueError("Working-target template differs")
        originals = {r["filename"]: r["sha256"] for r in manifest["inputs"]["subjects"]}
        inherited = bound["fit_search"]
        rows = [r for r in inherited["working_targets"] if r["filename"] in originals]
        if {r["filename"]: r["source_sha256"] for r in rows} != originals:
            raise ValueError("Working targets differ from the selected specimen")
        if inherited.get("original_targets"):
            search["original_targets"] = True
        copies = [] if inherited.get("original_targets") else rows
        for row in [*copies, inherited["controls"]]:
            study._copy_bound(parent / row["copy"], root / row["copy"], row["sha256"])
        search.update(
            version=VERSION, working_targets=copy.deepcopy(rows),
            spacing=inherited["spacing"], controls=copy.deepcopy(inherited["controls"]),
            budget_directory=str(parent), confirmation_ids=search.get("confirmation_ids", []),
        )
        if search.get("warm_seed"):
            from diffeoforge.reference_progressive_fit import bind_seed

            search["warm_seed"] = bind_seed(root, manifest, search)
        return search

    original_only = search.setdefault("original_targets", True)
    if type(original_only) is not bool:
        raise ValueError("Invalid pilot target resolution choice")
    records = []
    inherited = None
    if search.get("working_source"):
        source = search["working_source"]
        parent = Path(source["directory"])
        if sha256_file(parent / study.STUDY_MANIFEST) != source["sha256"]:
            raise ValueError("Previous working-target source changed")
        bound = study._verify_manifest(parent)
        if bound["inputs"]["template"]["sha256"] != manifest["inputs"]["template"]["sha256"]:
            raise ValueError("Denser model must retain the same original template")
        inherited = {r["filename"]: r for r in bound["fit_search"]["working_targets"]}
    for row in manifest["inputs"]["subjects"]:
        if inherited is not None:
            previous = inherited.get(row["filename"])
            if not previous or previous["source_sha256"] != row["sha256"]:
                raise ValueError("Denser model targets differ from the original cohort")
            from diffeoforge.screening_detail import supports_width

            if original_only and bound["fit_search"].get("original_targets"):
                # The destination already contains the same verified file.
                records.append(copy.deepcopy(previous))
                continue
            if (not original_only and not bound["fit_search"].get("original_targets")
                    and supports_width(previous.get("detail_check"), width, new_search=True)):
                study._copy_bound(parent / previous["copy"], root / previous["copy"],
                                  previous["sha256"])
                records.append(copy.deepcopy(previous))
                continue
        records.append(_working_target(root, row, width, original_only))
    template = inspect_vtk(root / manifest["inputs"]["template"]["copy"])
    controls, spacing = control_grid(template.bounds, search.get("control_target", 200))
    dst = root / "search-controls.txt"
    np.savetxt(dst, controls, fmt="%.17g")
    search.update(
        version=VERSION,
        working_targets=records,
        spacing=spacing,
        controls=dict(copy=dst.name, sha256=sha256_file(dst), count=len(controls)),
        confirmation_ids=search.get("confirmation_ids", []),
        budget_directory=search.get("sequence", {}).get("root", str(root)),
    )
    return search


def verify_search(root, manifest):
    search = manifest["fit_search"]
    if search.get("version") != VERSION:
        raise ValueError("Unknown scientific screening protocol")
    from diffeoforge import reference_calibration_study as study

    if search.get("sequence"):
        from diffeoforge.reference_sequential_fit import verify_sequence

        verify_sequence(root, manifest)
    elif Path(search["budget_directory"]).resolve() != study._search_extension_series(root)[0]:
        raise ValueError("Fit search is not bound to its original series")
    originals = {r["filename"]: r["sha256"] for r in manifest["inputs"]["subjects"]}
    if {r["filename"]: r["source_sha256"] for r in search["working_targets"]} != originals:
        raise ValueError("Working targets do not cover the complete original pilot cohort")
    if "original_targets" in search and type(search["original_targets"]) is not bool:
        raise ValueError("Invalid pilot target resolution choice")
    if search.get("original_targets"):
        paths = {r["filename"]: r["copy"] for r in manifest["inputs"]["subjects"]}
        if len(search["working_targets"]) != len(paths) or any(
            r["copy"] != paths[r["filename"]] or r["sha256"] != r["source_sha256"]
            or r.get("detail_check", {}).get("status") != "original"
            for r in search["working_targets"]
        ):
            raise ValueError("The pilot requires its original targets")
    for row in [*search["working_targets"], search["controls"]]:
        path = (root / row["copy"]).resolve()
        if not path.is_relative_to(root.resolve()) or sha256_file(path) != row["sha256"]:
            raise ValueError("Scientific working geometry changed")
    if search.get("joint_seed"):
        seed = search["joint_seed"]
        path = Path(seed["path"]).resolve()
        if (
            not path.is_relative_to(Path(search["budget_directory"]))
            or sha256_file(path) != seed["sha256"]
        ):
            raise ValueError("Joint initialization changed")
    if search.get("warm_seed"):
        from diffeoforge.reference_progressive_fit import verify_seed

        verify_seed(root, manifest)


def inherit_search(source, root, manifest, proposal, confirm):
    from diffeoforge import reference_calibration_study as study

    verify_search(source, manifest)
    search = copy.deepcopy(manifest["fit_search"])
    copies = [] if search.get("original_targets") else search["working_targets"]
    for row in [*copies, search["controls"]]:
        study._copy_bound(source / row["copy"], root / row["copy"], row["sha256"])
    if confirm:
        search["confirmation_ids"].extend(c.candidate_id for c in proposal.candidates)
    return search


def configure_trial(config, root, directory, manifest, candidate_id):
    search = manifest["fit_search"]
    # Subsequent ordinary pilot stages use original inputs and the existing workflow.
    current_ids = {r["candidate_id"] for r in manifest["plan"]["stages"][0]["candidates"]}
    if candidate_id not in current_ids:
        return
    joint = search.get("sequence", {}).get("phase") == "joint"
    if candidate_id not in search["confirmation_ids"] and not joint:
        from diffeoforge.screening_detail import supports_width

        # Old immutable searches retain their declared working inputs. New checked
        # searches fall back to originals if a later trial requests finer matching
        # than its approximation supports; never silently reuse a coarse surface.
        rows = search["working_targets"]
        checked = any("detail_check" in row for row in rows)
        supported = all(supports_width(row.get("detail_check"),
                                       config["model"]["attachment"]["kernel_width"])
                        for row in rows)
        if not search.get("original_targets") and (not checked or supported):
            config["input"]["directory"] = os.path.relpath(root / "working-targets", directory)
        else:
            config["input"]["directory"] = os.path.relpath(
                root / manifest["inputs"]["subject_directory"], directory
            )
        config["optimization"]["freeze_template"] = True
        config["optimization"]["freeze_control_points"] = True
    else:
        config["optimization"].update(search["confirmation_freeze_settings"])
    if candidate_id.startswith("fit-screen-"):
        d = config["model"]["deformation"]
        for key in ("initial_momenta", "initial_momenta_subjects"):
            d.pop(key, None)
        d["initial_control_points"] = os.path.relpath(root / search["controls"]["copy"], directory)
        d["initial_control_point_spacing"] = search["spacing"]
        config["optimization"]["max_iterations"] = 40
    if search.get("sequence") and (not joint or candidate_id == "fit-joint"):
        d = config["model"]["deformation"]
        d["initial_control_points"] = os.path.relpath(root / search["controls"]["copy"], directory)
        d["initial_control_point_spacing"] = search["spacing"]
        config["optimization"]["max_iterations"] = search["iterations"]
        for key in ("initial_momenta", "initial_momenta_subjects"):
            d.pop(key, None)
        if search.get("joint_seed"):
            seed = search["joint_seed"]
            d["initial_momenta"] = os.path.relpath(seed["path"], directory)
            d["initial_momenta_subjects"] = seed["subject_labels"]
        elif search.get("warm_seed"):
            seed = search["warm_seed"]
            d["initial_momenta"] = os.path.relpath(root / seed["copy"], directory)
            d["initial_momenta_subjects"] = seed["subject_labels"]
            if (search.get("progressive") or {}).get("phase") == "continue":
                from diffeoforge.reference_pca import load_reference_momenta

                effective = load_reference_momenta(
                    seed["source_run"], allow_singleton=True
                ).run_report.manifest["effective_config"]
                config["optimization"] = copy.deepcopy(effective["optimization"])
                config["optimization"]["max_iterations"] = search["iterations"]
                config["runtime"] = copy.deepcopy(effective["runtime"])
    validate_schema(config)


def _original_fit(path, expected_sha256, reconstruction):
    metadata, vertices, faces = read_vtk_arrays_with_metadata(path)
    if metadata.sha256 != expected_sha256:
        raise ValueError("Original target changed during fit measurement")
    _, fit_vertices, fit_faces = read_vtk_arrays_with_metadata(reconstruction)
    return _surface_fit_arrays(vertices, faces, fit_vertices, fit_faces)


def measure_original_fit(root, manifest, candidate, run):
    from diffeoforge.result_report import collect_run_report

    verify_search(root, manifest)
    report = collect_run_report(run)
    outputs = {
        Path(r["path"]).name: run / "output" / r["path"]
        for r in report.inventory
        if "__Reconstruction__" in r["path"]
    }
    fits = {}
    for row in manifest["inputs"]["subjects"]:
        path = root / row["copy"]
        matches = [
            p
            for name, p in outputs.items()
            if name.endswith("__subject_" + row["filename"] + ".vtk")
        ]
        if len(matches) != 1:
            raise ValueError("Original/reconstruction identity mismatch")
        fits[row["filename"]] = _original_fit(path, row["sha256"], matches[0])
    first_ids = {r["candidate_id"] for r in manifest["plan"]["stages"][0]["candidates"]}
    confirmation = (
        manifest["fit_search"].get("sequence", {}).get("phase") == "joint"
        or candidate.candidate_id not in first_ids
        or (candidate.candidate_id in manifest["fit_search"]["confirmation_ids"])
    )
    return dict(
        fit_scope="full_targets" if confirmation else "screening",
        original_surface_fit=fits,
        subject_residual_p95={n: f["p95"] for n, f in fits.items()},
        surface_metric="area-stratified bidirectional point-to-triangle; 2048 samples/direction",
        surface_metric_limits="Sampled geometry, not anatomical correspondence or a pass threshold",
    )


def fit_key(candidate):
    fits = (candidate.metrics or {}).get("original_surface_fit", {})
    if not fits or candidate.metrics.get("invalid_face_count") != 0:
        return (float("inf"),) * 3
    return (
        max(f["p99"] / f["diagonal"] for f in fits.values()),
        max(f["p95"] / f["diagonal"] for f in fits.values()),
        sum(f["mean"] / f["diagonal"] for f in fits.values()) / len(fits),
    )


def search_plan(plan, spacing):
    values = plan.effective_values
    d, a, n = (
        values[k] for k in ("deformation_kernel_width", "attachment_kernel_width", "noise_std")
    )
    definitions = [
        ("Balanced motion", d, a, n),
        ("Broad motion", d * 2, a * 2, n),
        ("Local motion", d / 2, a, n),
        ("Detail and stronger fit", d, a / 2, n / 2),
    ]
    candidates = tuple(
        CalibrationCandidate(
            f"fit-screen-{i}",
            "Screen: " + label,
            tuple(
                sorted(
                    dict(
                        deformation_kernel_width=dw,
                        attachment_kernel_width=aw,
                        noise_std=nw,
                        initial_control_point_spacing=spacing,
                    ).items()
                )
            ),
            "Short scientific working-target fit; compare all originals before confirmation",
        )
        for i, (label, dw, aw, nw) in enumerate(definitions, 1)
    )
    first = replace(plan.stages[0], candidates=candidates, title="Surface-fit search")
    revised = replace(
        plan, fingerprint="", stages=(first, *plan.stages[1:]), search_extension_lineage=()
    )
    payload = revised.provenance
    for key in ("fingerprint", "status", "pilot_subject_count"):
        payload.pop(key)
    return replace(revised, fingerprint=_canonical_hash(payload))


def create_search(
    source, *, center_values=None, control_target=200, working_source=None,
    allow_checked_reduction=False,
):
    """Create an independent search, keeping every triangle by default."""
    from diffeoforge import reference_calibration_study as study

    if type(allow_checked_reduction) is not bool:
        raise ValueError("Specify a boolean for checked screening reduction")
    original = study.load_reference_calibration_study(source)
    if original.selected_candidate_ids or original.plan.qc_recalibration_source:
        raise ValueError(
            "Find fit starts at the first pilot stage; later stages retain their workflow"
        )
    manifest = study._verify_manifest(source)
    if center_values is not None:
        diagonal = manifest["template_diagonal"]
        original = replace(
            original,
            plan=replace(
                original.plan,
                baseline_effective_values=tuple(sorted(center_values.items())),
                baseline_parameter_ratios=tuple(
                    (key, center_values[key] / diagonal) for key in original.plan.parameter_ratios
                ),
            ),
        )
    destination = source.parent / ("reference-fit-search-" + uuid4().hex[:12])
    config = copy.deepcopy(load_config(source / manifest["source_config"]["copy"]))
    cohort = manifest["inputs"]["full_cohort"]
    config["input"]["directory"] = cohort["directory"]
    config["input"]["template"] = cohort["template"]
    config["input"]["subject_pattern"] = cohort["subject_pattern"]
    template = inspect_vtk(Path(cohort["template"]))
    _, spacing = control_grid(template.bounds, control_target)
    revised = search_plan(original.plan, spacing)
    config["project"]["parameter_provenance"]["recommendation"]["calibration_plan"] = (
        revised.provenance
    )
    launch_config = source.parent / (destination.name + ".yaml")
    study._write_yaml(launch_config, config, overwrite=False)
    return study.create_reference_calibration_study(
        launch_config,
        destination,
        pilot_max_iterations=40,
        plan_override=revised,
        fit_search=dict(
            control_target=control_target,
            original_targets=not allow_checked_reduction,
            working_source=working_source,
            confirmation_freeze_settings={
                key: config["optimization"][key]
                for key in ("freeze_template", "freeze_control_points")
            },
        ),
    )


def run_fit_search(runner, *, event_callback=None, single_stage=False):
    from diffeoforge import reference_calibration_study as study

    manifest = study._verify_manifest(runner.study_directory)
    snapshot = study.load_reference_calibration_study(runner.study_directory)
    if not manifest.get("fit_search"):
        snapshot = create_search(runner.study_directory)
        runner.study_directory = snapshot.study_directory
        manifest = study._verify_manifest(runner.study_directory)
    # Retain the legacy directory key as the immutable series/lock binding.
    # Old minutes and fit-search-budget.json are historical evidence only:
    # never rewrite a saved manifest, reset its approvals or enforce a deadline.
    lock = Path(manifest["fit_search"]["budget_directory"]) / "fit-search-active.lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError("This fit search is already running or requires crash recovery") from error

    def emit(event):
        if event_callback:
            event_callback(event)

    try:
        emit(
            dict(
                event="fit_search_started",
                snapshot=snapshot,
                study_directory=str(snapshot.study_directory),
            )
        )
        if runner._cancel_requested:
            return snapshot
        snapshot = runner.run_current_stage(event_callback=emit)
        if single_stage:
            return snapshot
        already = sum(c.candidate_id.startswith("continue-") for c in snapshot.candidates)
        for refinement in range(already, 2):
            if runner._cancel_requested or any(
                c.status != "completed" for c in snapshot.candidates
            ):
                return snapshot
            available = [
                c
                for c in snapshot.candidates
                if snapshot.visual_reviews.get(c.candidate_id) is not False
                and np.isfinite(fit_key(c)[0])
            ]
            current_manifest = study._verify_manifest(snapshot.study_directory)
            previous_id = current_manifest.get("adaptive_seed", {}).get("candidate_id")
            previous = next((c for c in available if c.candidate_id == previous_id), None)
            if previous is not None:
                before = previous.metrics["original_surface_fit"]
                available = [
                    c
                    for c in available
                    if all(
                        c.metrics["original_surface_fit"][name][key]
                        <= before[name][key] * (1 + 1e-9)
                        for name in before
                        for key in ("p95", "p99")
                    )
                ]
            if not available:
                return snapshot
            center = min(available, key=fit_key)
            # A confirmation already exists: reopening never queues another one.
            if any(
                c.metrics and c.metrics.get("fit_scope") == "full_targets"
                for c in snapshot.candidates
            ):
                return snapshot
            destination = study.next_reference_calibration_search_extension_destination(
                snapshot.study_directory
            )
            planned = next(
                c
                for c in snapshot.current_stage.candidates
                if c.candidate_id == center.candidate_id
            )
            values = {**snapshot.plan.effective_values, **planned.values}
            context = dict(
                candidate_id=center.candidate_id,
                iterations=80 if refinement == 0 else 200,
                values={
                    k: values[k]
                    for k in (
                        "attachment_kernel_width",
                        "deformation_kernel_width",
                        "initial_control_point_spacing",
                        "noise_std",
                    )
                },
            )
            limits = snapshot.search_extension_safety_limits or {
                k: (v / 8, v * 8) for k, v in context["values"].items()
            }
            if refinement == 0:
                context["finer_surface"] = True
                for key in ("attachment_kernel_width", "noise_std"):
                    context["values"][key] /= 2
            else:
                context["confirm_full_targets"] = True
            snapshot = study.create_reference_calibration_search_extension_study(
                snapshot.study_directory,
                destination,
                safety_limits=limits,
                continuation_context=context,
                confirm_full_targets=refinement == 1,
            )
            runner.study_directory = snapshot.study_directory
            emit(
                dict(
                    event="fit_search_extended",
                    snapshot=snapshot,
                    study_directory=str(snapshot.study_directory),
                    confirmation=refinement == 1,
                )
            )
            snapshot = runner.run_current_stage(event_callback=emit)
        return snapshot
    finally:
        try:
            emit(
                dict(
                    event="fit_search_stopped",
                    reason="cancelled" if runner._cancel_requested else "review_required",
                    full_target_completed=any(
                        c.status == "completed"
                        and c.metrics
                        and c.metrics.get("fit_scope") == "full_targets"
                        for c in snapshot.candidates
                    ),
                )
            )
        finally:
            lock.rmdir()
