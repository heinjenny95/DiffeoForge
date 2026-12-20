"""Regional, transition and preservation checks; no automatic anatomy decision."""

import json
import time
from pathlib import Path

import numpy as np

from diffeoforge.mesh import sha256_file
from diffeoforge.regional_fit import _components, instruction_regions, mask, read_plan
from diffeoforge.regional_frame import TEMPORAL_COUNTS, TEMPORAL_TOLERANCE


def _local_improved(current, before):
    """Require improvement in the worse surface-distance direction across seeds.

    An unsupported fitted projection is measured fit-to-original; its removal
    can leave a small original-to-fit trade-off. Neither direction alone should
    decide whether the local surface measurements improved.
    """
    if before is None:
        return False

    def symmetric_mean(row):
        return max(row['original_to_fit_mean'], row['fit_to_original_mean'])

    return max(map(symmetric_mean, current)) < min(map(symmetric_mean, before))*.95


def _distances(target, target_faces, fitted, fitted_faces, areas, *, target_face_ids=None,
               material_lineage=None):
    from diffeoforge.reference_fit_search import independent_surface_distances, surface_samples

    rows = []
    a = (target_faces[mask(target[target_faces].mean(1), areas)] if target_face_ids is None
         else target_faces[np.asarray(target_face_ids, int)])
    chosen = mask(fitted[fitted_faces].mean(1), [r for r in areas
                                               if not r.get("reconstruction")])
    if any(r.get("reconstruction") for r in areas):
        from diffeoforge.reconstruction_feedback import material_mask

        chosen |= material_mask(fitted, fitted_faces, areas, lineage=material_lineage)
    b = fitted_faces[chosen]
    if not len(a):
        raise ValueError("Regional surface verification needs faces in the marked original")
    if not len(b):
        # A genuinely missing tip may not reach the marked target region yet.
        # Measure the closest fitted face too; do not lose the completed trial.
        centre = target[a].mean(axis=(0, 1))
        nearest = np.argmin(np.linalg.norm(fitted[fitted_faces].mean(1) - centre, axis=1))
        b = fitted_faces[[nearest]]
    seeds = (2026102901, 2026102902)
    forward, reverse = independent_surface_distances([
        ([surface_samples(target, a, 2048, seed=seed) for seed in seeds], fitted, fitted_faces),
        ([surface_samples(fitted, b, 2048, seed=seed) for seed in seeds], target, target_faces),
    ])
    for x, y in zip(forward, reverse, strict=True):
        rows.append(
            dict(
                original_to_fit_mean=float(x.mean()),
                original_to_fit_p95=float(np.quantile(x, 0.95)),
                fit_to_original_mean=float(y.mean()),
                fit_to_original_p95=float(np.quantile(y, 0.95)),
            )
        )
    return rows


def _preservation_rows(tv, tf, ov, of, fv, ff, plan, position_limit):
    """Share each surface index across seeds, keeping each repeat's gate separate."""
    from diffeoforge.mesh_filter_worker import current_cancellation
    from diffeoforge.reference_fit_search import grouped_surface_distances, surface_samples

    cancelled = current_cancellation()
    groups = []
    for seed in (2026102903, 2026102904):
        if cancelled is not None and cancelled():
            raise InterruptedError("Surface checks cancelled; saved fit retained")
        points = surface_samples(tv, tf, 8192, seed=seed)
        outside = points[~mask(points, plan["focus_regions"], halo=plan["protection_halo"])]
        if not len(outside):
            # The native worker rejects empty queries. A different seed with
            # valid points must not silently turn an unmeasurable check into a pass.
            raise RuntimeError("No surface samples outside the protected halo; saved fit retained")
        groups.append(outside)

    old = grouped_surface_distances(groups, ov, of)
    keep = [values <= plan["protection_close_distance"] for values in old]
    queries = [points[ok] for points, ok in zip(groups, keep, strict=True)]
    new = grouped_surface_distances(queries, fv, ff)
    rows = []
    for distances, ok, after in zip(old, keep, new, strict=True):
        if not ok.any():
            continue
        before_p95 = float(np.quantile(distances[ok], .95))
        after_p95 = float(np.quantile(after, .95))
        bound = before_p95 + position_limit
        rows.append(dict(points=int(ok.sum()), before_p95=before_p95,
                         after_p95=after_p95, bound=bound, passed=after_p95 <= bound))
    return rows


def measure(config, fitted_path, *, source_path=None, baseline_path=None,
            automatic_baseline_path=None, material_lineage=None):
    from diffeoforge.surface_io import load_surface_mesh

    plan = read_plan(config)
    source = load_surface_mesh(config["input"]["template"]).geometry
    if plan.get("residual"):
        directory = Path(config["project"]["parameter_provenance"]["regional_fit"]["manifest"])
        source = load_surface_mesh(directory.parent / plan["residual"]["source"]["copy"]).geometry
    if source_path is not None:
        source = load_surface_mesh(source_path).geometry
    target_path = Path(config["input"]["directory"]) / plan.get("target_filename", "")
    if not target_path.is_file():
        choices = [
            p
            for p in Path(config["input"]["directory"]).glob(config["input"]["subject_pattern"])
            if sha256_file(p) == plan["target_sha256"]
        ]
        if len(choices) != 1:
            raise ValueError("The regional original target is missing or ambiguous")
        target_path = choices[0]
    target = load_surface_mesh(target_path).geometry
    fitted = load_surface_mesh(fitted_path).geometry
    sv, sf = np.asarray(source.vertices, float), np.asarray(source.triangles, int)
    tv, tf = np.asarray(target.vertices, float), np.asarray(target.triangles, int)
    fv, ff = np.asarray(fitted.vertices, float), np.asarray(fitted.triangles, int)
    if sf.shape != ff.shape or not np.array_equal(sf, ff) or sv.shape != fv.shape:
        raise ValueError("Regional verification requires full, unchanged source connectivity")
    diagonal = float(np.linalg.norm(np.ptp(tv, axis=0)))
    current = _distances(tv, tf, fv, ff, plan["focus_regions"],
                         target_face_ids=plan.get("focus_target_face_ids"),
                         material_lineage=material_lineage)
    before = None
    retained = plan.get("retained_reference")
    if retained:
        if sha256_file(Path(retained["path"])) != retained["sha256"]:
            raise ValueError("The retained comparison changed")
        original = load_surface_mesh(baseline_path or retained["path"]).geometry
        before = _distances(
            tv,
            tf,
            np.asarray(original.vertices, float),
            np.asarray(original.triangles, int),
            plan["focus_regions"],
            target_face_ids=plan.get("focus_target_face_ids"),
            material_lineage=material_lineage,
        )
    p95 = max(max(r["original_to_fit_p95"], r["fit_to_original_p95"]) for r in current)
    old_p95 = (
        max(max(r["original_to_fit_p95"], r["fit_to_original_p95"]) for r in before)
        if before
        else None
    )
    transitions = old_p95 is None or p95 <= max(old_p95 * 1.05, diagonal * 1e-4)
    ids = plan.get("protection_vertex_ids")
    if ids is None:
        # Legacy generated plans have the same protected vertex coordinates.
        from diffeoforge.mesh import read_vtk_points

        obj = next(x for x in plan["objects"] if x["id"] == "protect")
        path = Path(config["project"]["parameter_provenance"]["regional_fit"]["manifest"])
        coords = np.asarray(read_vtk_points(path.parent / obj["source"]["copy"]), float)
        index = {tuple(v): i for i, v in enumerate(sv)}
        ids = [index[tuple(v)] for v in coords]
    protection = next(x for x in plan["objects"] if x["id"] == "protect")
    from diffeoforge.mesh import read_vtk_points

    root = Path(config["project"]["parameter_provenance"]["regional_fit"]["manifest"]).parent
    expected = np.asarray(read_vtk_points(root / protection["target"]["copy"]), float)
    displacement = np.linalg.norm(fv[ids] - expected, axis=1)
    position_limit = plan.get('protection_tolerance') or diagonal*1e-4
    outside = float(np.quantile(displacement, 0.95)) <= position_limit
    from diffeoforge.regional_preservation import assess

    fixed_check = assess(fv, np.asarray(original.vertices, float) if retained else sv,
                         sf, plan.get("fixed_regions", []),
                         (plan.get("fixed_protection") or {}).get("limit", diagonal * 1e-4))
    fixed_preserved = fixed_check["passed"]
    preserved_surface = []
    if plan.get('protection_close_distance') and retained:
        automatic = original
        if plan.get('automatic_reference'):
            automatic = load_surface_mesh(automatic_baseline_path or
                root / plan['automatic_reference']['copy']).geometry
        ov, of = np.asarray(automatic.vertices, float), np.asarray(automatic.triangles, int)
        preserved_surface = _preservation_rows(tv, tf, ov, of, fv, ff, plan, position_limit)
        # Automatic confidence anchors are soft regularization of a surface,
        # not anatomical/material correspondences. Tangential remapping can
        # preserve the exact surface while moving its parameterization. Only
        # explicit fixed marks retain the strict material-position gate below.
        outside = bool(preserved_surface) and all(r['passed'] for r in preserved_surface)
    outside &= fixed_preserved
    shape_rows = []
    if plan["guidance"]:
        for item in _components(sv, sf[mask(sv[sf].mean(1), plan["regions"])]):
            faces = item["faces"]
            indices = np.unique(faces)
            a, b = sv[indices], fv[indices]
            ac, bc = a - a.mean(0), b - b.mean(0)
            u, _, vt = np.linalg.svd(bc.T @ ac)
            rotation = u @ vt
            if np.linalg.det(rotation) < 0:
                u[:, -1] *= -1
                rotation = u @ vt
            extent = max(float(np.linalg.norm(np.ptp(a, axis=0))), 1e-15)
            t = fv[faces]
            area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum()
            shape_rows.append(
                dict(
                    area_change=abs(float(area) / item["area"] - 1),
                    rigid_rms=float(np.sqrt(np.mean(np.sum((bc @ rotation - ac) ** 2, axis=1))))
                    / extent,
                )
            )
    preserved = all(r["area_change"] <= 0.01 and r["rigid_rms"] <= 0.005 for r in shape_rows)
    from diffeoforge._surface_contacts import contact_faces

    before_flags, after_flags = contact_faces((sv, sf), (fv, ff))
    new_flags = np.setdiff1d(after_flags, before_flags)
    local_improved = _local_improved(current, before)
    joint = {}
    if plan.get("joint_surface"):
        from diffeoforge.regional_joint_surface import measure_fields

        marks = instruction_regions(plan)
        seed_mesh = (load_surface_mesh(automatic_baseline_path or
                     root / plan['automatic_reference']['copy']).geometry
                     if plan.get('automatic_reference') else original if retained else source)
        measured, baseline = measure_fields(target, original if retained else seed_mesh, marks,
                                            fitted, seed_mesh)
        def tails(rows):
            return [max(v for repeat in row["repeats"] for v in repeat.values()) for row in rows]

        improvements = [after <= position_limit or after < old * .98
                        for after, old in zip(tails(measured), tails(baseline), strict=True)]
        local_improved = all(improvements)
        joint = dict(joint_measurements=measured, joint_baseline=baseline,
                     joint_marks_improved_or_within_tolerance=improvements)
    return dict(
        **joint,
        version="regional-quality-v1",
        active_surface=current,
        baseline_surface=before,
        active_surface_p95=p95,
        baseline_surface_p95=old_p95,
        transition_preserved=bool(transitions),
        outside_preserved=bool(outside),
        outside_displacement_p95=float(np.quantile(displacement, 0.95)),
        outside_displacement_max=float(displacement.max()),
        outside_position_limit=position_limit,
        unmarked_preservation_basis=('original_surface' if preserved_surface else
                                     'material_positions'),
        explicit_fixed_preserved=bool(fixed_preserved),
        fixed_protection=fixed_check,
        previously_good_surface=preserved_surface,
        marked_regions=instruction_regions(plan),
        surface_regions=plan['focus_regions'],
        shape=shape_rows,
        shape_preserved=bool(preserved),
        no_new_intersection_flags=not len(new_flags),
        preexisting_intersection_flags=before_flags.tolist(),
        new_intersection_flags=new_flags.tolist(),
        local_improved=bool(local_improved),
        local_improvement_basis=('per_mark_symmetric_patch_p95' if joint
                                 else 'worst_direction_mean_across_seeds'),
        requires_visual_review=True,
        anatomical_approval=False,
        numerical_selection_suitable=bool(
            transitions and outside and preserved and not len(new_flags)
        ),
        limitation="Finite surface/patch-shape tests, not full section, homology or path proof",
    )


def evaluate_and_measure(
    root, manifest, candidate, run, *, cancelled=lambda: False, event_callback=None
):
    from diffeoforge._fixed_replay import qualification_replays
    from diffeoforge._qualification_cache import qualification_cache
    from diffeoforge.mesh import reuse_vtk_snapshots
    from diffeoforge.mesh_filter_worker import mesh_filter_cancellation

    started = time.monotonic()

    def progress(event):
        if event_callback:
            event_callback(dict(event, qualification_elapsed_seconds=time.monotonic()-started))

    callback = progress if event_callback else None
    with (
        qualification_replays(Path(root) / "regional-evaluations"),
        reuse_vtk_snapshots(),
        mesh_filter_cancellation(cancelled),
        qualification_cache(root, run, candidate.candidate_id, callback),
    ):
        return _evaluate_and_measure(
            root, manifest, candidate, run, cancelled=cancelled,
            event_callback=callback
        )


def _evaluate_and_measure(
    root, manifest, candidate, run, *, cancelled, event_callback
):
    from diffeoforge.config import load_config
    from diffeoforge.regional_evaluation import evaluate

    record = manifest["attachment_comparison"]
    if not record.get("regional_objective"):
        return None
    started = time.monotonic()
    if cancelled():
        raise InterruptedError('Surface checks cancelled; saved fit retained')
    if event_callback:
        event_callback(dict(event='qualification_phase', message=
            'Fit complete. Checking the saved field and original surface; no new fitting.'))
    from uuid import uuid4

    destination = (
        Path(root) / "regional-evaluations" / (candidate.candidate_id + "-" + uuid4().hex[:8])
    )
    cache = {}

    def report(step):
        if event_callback:
            return lambda event: event_callback(dict(event, check_step=step))
        return None

    timing = report("Checking time resolution")
    comparing = report("Comparing the saved fit")
    receipt = evaluate(
        run, destination, cancelled=cancelled, event_callback=timing, _cache=cache
    )
    config = load_config(candidate.config_path)
    from diffeoforge.config import validate_input_paths

    summary = validate_input_paths(config, candidate.config_path)
    config["input"].update(template=str(summary.template), directory=str(summary.input_directory))
    from diffeoforge.source_refinement import refine_evaluation

    plan = read_plan(config)
    grid = Path(receipt["reference_source"]["path"])
    from diffeoforge.reference_fixed_shooting import movement
    from diffeoforge.surface_io import load_surface_mesh

    vertices = np.asarray(load_surface_mesh(summary.template).geometry.vertices, float)
    diagonal = float(np.linalg.norm(np.ptp(vertices, axis=0)))
    coarse = evaluate(
        run,
        destination.with_name(destination.name + "-grid37"),
        count=37,
        _source=grid,
        cancelled=cancelled,
        event_callback=timing,
        _cache=cache,
    )
    comparisons = []
    for count in TEMPORAL_COUNTS:
        if count != 73:
            coarse = receipt
            receipt = evaluate(
                run,
                destination.with_name(destination.name + f"-grid{count}"),
                count=count,
                _source=grid,
                cancelled=cancelled,
                event_callback=timing,
                _cache=cache,
            )
        delta = movement(
            Path(coarse["endpoint"]["path"]), Path(receipt["endpoint"]["path"]), diagonal
        )
        comparisons.append(dict(coarse=coarse["timepoints"], fine=count, **delta))
        if delta["maximum"] <= TEMPORAL_TOLERANCE:
            break
    from diffeoforge.reconstruction_material_lineage import on_staged_grid

    receipt = on_staged_grid(receipt, plan.get("starting_material_lineage"))
    receipt = refine_evaluation(
        run,
        receipt,
        destination.with_name(destination.name + "-spatial"),
        plan,
        cancelled=cancelled,
        event_callback=event_callback,
        cache=cache,
    )
    refinement = receipt.get("source_refinement")
    final_grid = Path(receipt["reference_source"]["path"])
    if sha256_file(final_grid) != sha256_file(grid):
        coarse_count = comparisons[-1]["coarse"]
        coarse = evaluate(
            run,
            destination.with_name(destination.name + "-spatial-grid-check"),
            count=coarse_count,
            _source=final_grid,
            cancelled=cancelled,
            event_callback=timing,
            _cache=cache,
        )
        delta = movement(
            Path(coarse["endpoint"]["path"]), Path(receipt["endpoint"]["path"]), diagonal
        )
        comparisons.append(dict(coarse=coarse_count, fine=receipt["timepoints"], **delta))
        while (comparisons[-1]["maximum"] > TEMPORAL_TOLERANCE
               and receipt["timepoints"] < TEMPORAL_COUNTS[-1]):
            coarse = receipt
            count = receipt["timepoints"] * 2 - 1
            receipt = evaluate(
                run,
                destination.with_name(destination.name + f"-spatial-t{count}"),
                count=count,
                _source=final_grid,
                cancelled=cancelled,
                event_callback=timing,
                _cache=cache,
            )
            if coarse.get("material_lineage"):
                # A time-grid replay changes positions, not original material
                # identities. Preserve the bound spatial ancestry for later QC.
                if receipt["reference_source"] != coarse["reference_source"]:
                    raise ValueError("Temporal replay changed the refined material grid")
                receipt = on_staged_grid(receipt, coarse["material_lineage"])
            # A finer time grid can reveal extra spatial curvature. Recheck the
            # original material mesh at that grid; an older refinement receipt
            # cannot qualify this new endpoint by being copied onto it.
            receipt = refine_evaluation(
                run, receipt,
                destination.with_name(destination.name + f'-spatial-t{count}-refine'),
                plan, cancelled=cancelled, event_callback=event_callback, cache=cache)
            refinement = receipt.get('source_refinement')
            finer_grid = Path(receipt['reference_source']['path'])
            if sha256_file(finer_grid) != sha256_file(final_grid):
                coarse = evaluate(
                    run, destination.with_name(destination.name + f'-spatial-t{count}-coarse'),
                    count=coarse['timepoints'], _source=finer_grid, _cache=cache,
                    cancelled=cancelled, event_callback=timing)
            final_grid = finer_grid
            delta = movement(
                Path(coarse["endpoint"]["path"]), Path(receipt["endpoint"]["path"]), diagonal
            )
            comparisons.append(dict(coarse=coarse["timepoints"], fine=count, **delta))
    grid = final_grid
    baseline = None
    if plan.get("retained_run"):
        parent = plan["retained_run"]
        if sha256_file(Path(parent["path"]) / "manifest.json") != parent["manifest_sha256"]:
            raise ValueError("Retained comparison run changed")
        baseline = evaluate(
            parent["path"],
            destination.with_name(destination.name + "-baseline"),
            count=receipt["timepoints"],
            _source=grid,
            cancelled=cancelled,
            event_callback=comparing,
            _cache=cache,
        )
    automatic = None
    auto_run = plan.get('automatic_reference_run')
    if auto_run:
        if sha256_file(Path(auto_run['path']) / 'manifest.json') != auto_run['manifest_sha256']:
            raise ValueError('Automatic numerical seed run changed')
        if (baseline and Path(auto_run['path']).resolve()
                == Path(plan['retained_run']['path']).resolve()):
            automatic = baseline
        else:
            automatic = evaluate(
                auto_run['path'], destination.with_name(destination.name+'-automatic'),
                count=receipt['timepoints'], _source=grid, _cache=cache,
                cancelled=cancelled, event_callback=comparing)
    source = receipt["prefix"]["endpoint"]["path"] if receipt["prefix"] else str(grid)
    from diffeoforge.reconstruction_material_lineage import from_evaluation

    lineage = from_evaluation(receipt, cancelled=cancelled, event_callback=event_callback)
    if lineage is not None:
        same_reference = automatic is baseline
        if baseline is not None:
            baseline = on_staged_grid(baseline, receipt["material_lineage"])
        if same_reference:
            automatic = baseline
        elif automatic is not None:
            automatic = on_staged_grid(automatic, receipt["material_lineage"])
    material_options = dict(material_lineage=lineage) if lineage is not None else {}
    quality = measure(
        config,
        receipt["endpoint"]["path"],
        source_path=source,
        baseline_path=baseline["endpoint"]["path"] if baseline else None,
        automatic_baseline_path=automatic['endpoint']['path'] if automatic else None,
        **material_options,
    )
    if baseline:
        quality["baseline_evaluation"] = baseline
    if automatic:
        quality['automatic_baseline_evaluation'] = automatic
    if refinement:
        receipt["source_refinement"] = refinement
    quality["spatial_resolution_sufficient"] = not (refinement or {}).get("resource_limit", False)
    quality["temporal_grid_checks"] = comparisons
    quality["temporal_grid_stable"] = comparisons[-1]["maximum"] <= TEMPORAL_TOLERANCE
    receipt["starting_frame_qualification"] = dict(
        temporal_stable=quality["temporal_grid_stable"], temporal_checks=comparisons,
        optimizer_updates=0, purpose="Dense original-source composed RK2 evaluation")
    quality["numerical_selection_suitable"] &= quality["temporal_grid_stable"]
    quality["numerical_selection_suitable"] &= quality["spatial_resolution_sufficient"]
    quality["evaluation"] = receipt
    quality['qualification_wall_seconds'] = time.monotonic()-started
    path = destination / "quality.json"
    path.write_text(json.dumps(quality, indent=2) + "\n")
    return quality
