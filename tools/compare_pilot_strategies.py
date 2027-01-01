"""Read-only, paired geometric comparison of three terminal DiffeoForge strategies."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from importlib.metadata import PackageNotFoundError, version
from itertools import combinations
from pathlib import Path
from statistics import median

import numpy as np

from diffeoforge import __version__
from diffeoforge.mesh import read_vtk_polydata, sha256_file
from diffeoforge.mesh_filter_worker import run_mesh_filter
from diffeoforge.mesh_quality import assess_normalized_triangle_mesh
from diffeoforge.reference_atlas_handoff import initialization
from diffeoforge.reference_atlas_stop import atlas_iteration_limit
from diffeoforge.reference_calibration_metrics import (
    _run_duration,
    _safe_output_path,
    _safe_staged_input_path,
    _subject_from_reconstruction_name,
)
from diffeoforge.reference_fit_search import grouped_surface_distances, surface_samples
from diffeoforge.regional_fit import mask
from diffeoforge.result_report import collect_run_report
from diffeoforge.runs import _read_manifest, _verify_protected_artifacts, run_io_path
from diffeoforge.strict_json import load_strict_json_object

PROTOCOL = "pilot-strategies-v1"
ARMS = ("defaults", "global", "marked")
SEEDS = (2026121501, 2026121502)
SAMPLES = 8192
MIN_SAMPLES = 32
EVIDENCE_ERRORS = (
    ValueError,
    LookupError,
    TypeError,
    AttributeError,
    OSError,
    RuntimeError,
    OverflowError,
)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _validate_region(name, region):
    _require(name.strip() and name not in ("whole", "outside"), "Invalid region name")
    shape = region.get("shape") if isinstance(region, dict) else None
    if shape == "sphere" and set(region) == {"shape", "center", "radius"}:
        _require(isinstance(region["center"], list), "Expected a 3D center")
        values = [*region["center"], region["radius"]]
        expected = 4
    elif shape == "box" and set(region) == {"shape", "bounds"}:
        values = region["bounds"]
        expected = 6
    else:
        raise ValueError(f"{name} must be a sphere or box")
    _require(
        isinstance(values, list)
        and len(values) == expected
        and all(type(v) in (float, int) and math.isfinite(v) for v in values),
        f"Invalid coordinates in {name}",
    )
    if shape == "sphere":
        _require(values[3] > 0, "Sphere radius must be positive")
    else:
        _require(all(values[i] < values[i + 1] for i in (0, 2, 4)), "Invalid box extents")


def validate_plan(plan):
    _require(isinstance(plan, dict) and plan.get("protocol") == PROTOCOL, "Unknown protocol")
    _require(set(plan) - {"held_out"} == {"protocol", "development"}, "Invalid plan keys")
    names, digests = set(), set()
    for split in ("development", "held_out"):
        if split not in plan:
            continue
        spec = plan[split]
        _require(
            isinstance(spec, dict) and set(spec) == {"max_iterations", "subjects", "runs"},
            f"Invalid {split} plan",
        )
        cap, runs, subjects = spec["max_iterations"], spec["runs"], spec["subjects"]
        _require(type(cap) is int and cap > 0, "A positive evaluation cap is required")
        _require(isinstance(runs, dict) and set(runs) == set(ARMS), "Declare all three arms")
        _require(
            all(path is None or isinstance(path, str) and path.strip() for path in runs.values()),
            "Expected run paths or null",
        )
        _require(isinstance(subjects, dict) and subjects, "An evaluation cohort is required")
        for subject, row in subjects.items():
            _require(
                subject.strip() and isinstance(row, dict) and set(row) == {"sha256", "regions"},
                "Invalid subject record",
            )
            digest = row["sha256"]
            _require(
                isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest),
                "Invalid subject hash",
            )
            _require(
                digest not in digests and subject.casefold() not in names,
                "Duplicate subject or development/held-out overlap",
            )
            digests.add(digest)
            names.add(subject.casefold())
            _require(isinstance(row["regions"], dict), "Expected named regions")
            for name, region in row["regions"].items():
                _validate_region(name, region)


def _report(run):
    report = collect_run_report(run)
    failed = [check.label for check in report.checks if check.status != "pass"]
    _require(not failed, "Failed evidence checks: " + ", ".join(failed))
    _require(
        report.result.get("run_id") == report.manifest["run_id"], "Result belongs to another run"
    )
    if report.result["status"] == "completed":
        _require(
            report.result.get("return_code") == 0 and not report.result.get("execution_error"),
            "Successful termination is inconsistent with backend evidence",
        )
    _verify_protected_artifacts(run, report.manifest)
    return report


def _inputs(run, manifest):
    subjects, templates = {}, []
    for row in manifest["inputs"]:
        path = _safe_staged_input_path(run, row)
        if row["role"] == "subject":
            _require(path.name not in subjects, "Duplicate staged subject")
            subjects[path.name] = (path, row["geometry"]["sha256"])
        elif row["role"] == "template":
            templates.append(row["geometry"]["sha256"])
    _require(len(templates) == 1 and subjects, "Expected a template and subjects")
    return subjects, templates[0]


def draft(run):
    run = run.resolve()
    # Allow locking the cohort, marks and budgets before any outcomes are available.
    manifest = _read_manifest(run)
    _verify_protected_artifacts(run, manifest)
    subjects, _ = _inputs(run, manifest)
    return {
        "max_iterations": atlas_iteration_limit(manifest["effective_config"]),
        "subjects": {
            name: {"sha256": digest, "regions": {}} for name, (_, digest) in subjects.items()
        },
        "runs": {"defaults": str(run), "global": None, "marked": None},
    }


def _reconstructions(report, object_id):
    outputs = {}
    # Compare like paths even when Windows requires the extended-length prefix.
    output_root = run_io_path(report.run_directory.resolve() / "output")
    for entry in report.inventory:
        name = Path(entry["path"]).name
        if f"__Reconstruction__{object_id}__subject_" in name and name.lower().endswith(".vtk"):
            subject = _subject_from_reconstruction_name(name)
            _require(subject not in outputs, "Ambiguous reconstruction")
            path = _safe_output_path(report.run_directory, entry["path"])
            _require(path.is_relative_to(output_root), "Reconstruction outside run")
            outputs[subject] = (path, entry["sha256"])
    return outputs


def _single_hash(records, marker):
    hits = [e["sha256"] for e in records if marker in e["path"]]
    return hits[0] if len(hits) == 1 else None


def _describe(report, spec, development, held_out_subjects):
    cfg = report.manifest["effective_config"]
    project, runtime, opt = cfg["project"], cfg["runtime"], cfg["optimization"]
    model = cfg["model"]
    deformation = model["deformation"]
    _require(
        runtime["backend"] == "deformetrica_reference" and model["type"] == "deterministic_atlas",
        "Expected a reference atlas",
    )
    _require(
        not project.get("parameter_provenance", {}).get("regional_fit"),
        "Regional objectives must be evaluated via downstream full-surface runs",
    )
    _require(
        not report.result.get("resume")
        and not deformation.get("initial_momenta")
        and not initialization(cfg),
        "Resumes, individual initialization and warm momenta have different effort histories",
    )
    _require(report.max_iterations == spec["max_iterations"], "Iteration budget mismatch")
    if report.result["status"] == "completed":
        iterations = [row.iteration for row in report.convergence]
        _require(
            iterations
            and iterations == sorted(iterations)
            and iterations[-1] <= report.max_iterations,
            "Missing, reset or out-of-budget iteration history",
        )
    subjects, template = _inputs(report.run_directory, report.manifest)
    expected = {name: row["sha256"] for name, row in spec["subjects"].items()}
    _require(
        {name: row[1] for name, row in subjects.items()} == expected,
        "Staged cohort differs from the planned targets",
    )
    _require(template not in held_out_subjects, "A held-out subject was used as template")
    controls = _single_hash(report.manifest["protected_artifacts"], "input/control-points/")
    _require(
        bool(deformation.get("initial_control_points")) == bool(controls),
        "Staged controls differ from the model declaration",
    )
    settings = {
        **model,
        "deformation": {
            key: value for key, value in deformation.items() if key != "initial_control_points"
        },
        "units": cfg["input"]["units"],
    }
    if development is not None:
        _require(development.get("status") == "completed", "Missing development reference")
        _require(
            opt["freeze_template"] and opt["freeze_control_points"] and controls,
            "Held-out checks require frozen template and controls",
        )
        _require(
            settings == development["model"]
            and [template, controls] in development["eligible_bases"],
            "Held-out model or basis differs from development",
        )
    eligible = []
    if opt["freeze_template"] and opt["freeze_control_points"] and controls:
        eligible.append([template, controls])
    exported = [
        _single_hash(report.inventory, "__EstimatedParameters__" + marker)
        for marker in ("Template_" + model["object_id"], "ControlPoints.txt")
    ]
    if all(exported):
        _require(exported[0] not in held_out_subjects, "Held-out template leakage")
        eligible.append(exported)
    contract = {
        "units": cfg["input"]["units"],
        "optimization": opt,
        "atlas_stop": project.get("atlas_stop"),
        "runtime": {
            key: runtime.get(key)
            for key in (
                "backend",
                "device",
                "precision",
                "kernel_backend",
                "threads",
                "processes",
                "random_seed",
            )
        },
        "deformetrica": (
            (report.result.get("backend_environment") or {}).get("packages") or {}
        ).get("deformetrica"),
    }
    return subjects, dict(
        model=settings,
        contract=contract,
        eligible_bases=eligible,
        starting_template_sha256=template,
        starting_controls_sha256=controls,
    )


def _quality(mesh):
    quality = assess_normalized_triangle_mesh(mesh.vertices, mesh.triangles)
    flags = run_mesh_filter(
        "intersections",
        vertices=np.asarray(mesh.vertices, float),
        faces=np.asarray(mesh.triangles, np.int32),
    )["faces"]
    return {
        "intersecting_faces": len(flags),
        **{
            key: getattr(quality, key)
            for key in (
                "boundary_edges",
                "nonmanifold_edges",
                "face_connected_components",
                "euler_characteristic",
                "zero_area_faces",
                "duplicate_faces",
                "inconsistently_oriented_manifold_edges",
            )
        },
    }


def _direction(source, target, regions, scale):
    groups = [surface_samples(source.vertices, source.triangles, SAMPLES, seed=s) for s in SEEDS]
    distances = grouped_surface_distances(groups, target.vertices, target.triangles)
    result = {}
    for points, d in zip(groups, distances, strict=True):
        masks = {"whole": np.ones(len(points), bool)}
        if regions:
            masks.update({name: mask(points, [region]) for name, region in regions.items()})
            masks["outside"] = ~mask(points, regions.values())
        for area, selected in masks.items():
            subset = d[selected] * scale
            row = {"count": len(subset)}
            if len(subset) >= MIN_SAMPLES:
                row.update(mean=float(np.mean(subset)), p95=float(np.quantile(subset, 0.95)))
            result.setdefault(area, []).append(row)
    return result


def measure(original, fit, regions):
    diagonal = float(np.linalg.norm(np.ptp(np.asarray(original.vertices), axis=0)))
    _require(math.isfinite(diagonal) and diagonal > 0, "Invalid original extent")
    forward = _direction(original, fit, regions, 100 / diagonal)
    reverse = _direction(fit, original, regions, 100 / diagonal)
    areas = {}
    for area in forward:
        a, b = forward[area], reverse[area]
        enough = all("p95" in item for item in a + b)
        areas[area] = {
            "original_to_fit": a,
            "fit_to_original": b,
            "status": "measured" if enough else "insufficient_support",
            "worst_p95": max(item["p95"] for item in a + b) if enough else None,
        }
    return {"areas": areas, "original_diagonal": diagonal, "fit_qc": _quality(fit)}


def _summarize(before, after):
    changes = {}
    for name, row in before["subjects"].items():
        other = after["subjects"][name]
        for area, summary in row["areas"].items():
            first = summary["worst_p95"]
            second = other["areas"][area]["worst_p95"]
            changes.setdefault(area, {})[name] = (
                None if first is None or second is None else second - first
            )
    summary = {}
    for area, deltas in changes.items():
        valid = {name: value for name, value in deltas.items() if value is not None}
        values = list(valid.values())
        summary[area] = {
            "paired": len(valid),
            "planned": len(deltas),
            "delta_by_subject": deltas,
            "median_delta": median(values) if values else None,
            "max_delta": max(values, default=None),
            "lower": sum(v < 0 for v in values),
            "higher": sum(v > 0 for v in values),
            "equal": values.count(0),
        }
    return {
        "duration_delta_seconds": after["duration_seconds"] - before["duration_seconds"],
        "areas": summary,
    }


def _load_arm(run, spec, development, held_out_subjects, row):
    if not (run / "result.json").is_file():
        row["reason"] = "No terminal result"
        return None
    report = _report(run)
    row.update(
        terminal_status=report.result["status"],
        run_id=report.manifest["run_id"],
        manifest_sha256=sha256_file(run / "manifest.json"),
        result_sha256=sha256_file(run / "result.json"),
        inventory_sha256=sha256_file(run / "output-inventory.json"),
        final_iteration=report.final_iteration,
        duration_seconds=_run_duration(report),
        stop=report.stop_interpretation,
    )
    subjects, description = _describe(report, spec, development, held_out_subjects)
    row.update(description, status=report.result["status"])
    if row["status"] != "completed":
        return None
    outputs = _reconstructions(report, row["model"]["object_id"])
    _require(set(outputs) == set(subjects), "Missing or unexpected reconstructions")
    return subjects, outputs


def _read_bound(path, digest):
    mesh = read_vtk_polydata(path)
    _require(sha256_file(path) == digest, "Geometry changed during measurement")
    return mesh


def _split(spec, base, development, held_out_subjects):
    arms, loaded = {}, {}
    label = "Held-out" if development is not None else "Development"
    result = {
        "arms": arms,
        "comparisons": {},
        "paired": False,
        "planned_subjects": len(spec["subjects"]),
        "max_iterations": spec["max_iterations"],
    }
    for arm, path in spec["runs"].items():
        print(f"{label} / verifying {arm}", file=sys.stderr, flush=True)
        row = arms[arm] = {"status": "missing"}
        if path is None:
            continue
        try:
            run = (base / path).resolve()
            if not run.exists():
                continue
            reference = None if development is None else development["arms"][arm]
            loaded[arm] = _load_arm(run, spec, reference, held_out_subjects, row)
        except EVIDENCE_ERRORS as exc:
            row.update(status="incomparable", reason=str(exc))

    if any(row["status"] != "completed" for row in arms.values()):
        result["reason"] = "At least one arm lacks comparable completed evidence"
        return result
    if len({row["manifest_sha256"] for row in arms.values()}) != len(ARMS):
        result["reason"] = "A prepared run was reused across arms"
        return result
    if any(row["contract"] != arms["defaults"]["contract"] for row in arms.values()):
        result["reason"] = "Optimization, stopping, units or runtime settings differ"
        return result

    result["original_qc"] = {}
    for arm in ARMS:
        arms[arm]["subjects"] = {}
    for i, (name, target) in enumerate(spec["subjects"].items(), start=1):
        stage = "original"
        try:
            print(
                f"{label} / measuring specimen {i} of {len(spec['subjects'])}",
                file=sys.stderr,
                flush=True,
            )
            original = _read_bound(*loaded["defaults"][0][name])
            result["original_qc"][name] = _quality(original)
            for arm in ARMS:
                stage = arm
                path, digest = loaded[arm][1][name]
                fit = _read_bound(path, digest)
                arms[arm]["subjects"][name] = {
                    "reconstruction_sha256": digest,
                    **measure(original, fit, target["regions"]),
                }
        except EVIDENCE_ERRORS as exc:
            result["reason"] = f"Measurement failed for {name} ({stage}): {exc}"
            return result
    result.update(
        paired=True,
        comparisons={f"{a}_to_{b}": _summarize(arms[a], arms[b]) for a, b in combinations(ARMS, 2)},
    )
    return result


def compare(path):
    raw = path.read_bytes()
    plan = load_strict_json_object(raw.removeprefix(b"\xef\xbb\xbf"), path, label="Comparison plan")
    validate_plan(plan)
    holdout = plan.get("held_out", {}).get("subjects", {})
    held_out_subjects = {row["sha256"] for row in holdout.values()}
    try:
        meshlab = version("pymeshlab")
    except PackageNotFoundError:
        meshlab = None
    report = {
        "protocol": PROTOCOL,
        "measurement_environment": {
            "diffeoforge": __version__,
            "numpy": np.__version__,
            "pymeshlab": meshlab,
        },
        "plan_sha256": hashlib.sha256(raw).hexdigest(),
        "seeds": SEEDS,
        "area_samples_per_direction": SAMPLES,
        "minimum_per_repeat": MIN_SAMPLES,
        "distance_units": "percent of original bounding-box diagonal",
        "delta": "second minus first, lower worst P95 means closer sampled geometry",
        "scope": "Final evaluation only. Strategy labels are declared. No anatomical approval.",
        "development": _split(plan["development"], path.parent, None, held_out_subjects),
        "held_out": None,
    }
    if holdout:
        report["held_out"] = _split(
            plan["held_out"], path.parent, report["development"], held_out_subjects
        )
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="Plan JSON or default development run with --draft"
    )
    parser.add_argument("--draft", action="store_true", help="Print a plan using verified inputs")
    parser.add_argument("--held-out", type=Path, help="Default held-out run when drafting")
    args = parser.parse_args(argv)
    if args.held_out and not args.draft:
        parser.error("--held-out requires --draft")
    try:
        if args.draft:
            data = {"protocol": PROTOCOL, "development": draft(args.source)}
            if args.held_out:
                data["held_out"] = draft(args.held_out)
            validate_plan(data)
        else:
            data = compare(args.source)
        print(json.dumps(data, indent=2, allow_nan=False))
    except EVIDENCE_ERRORS as exc:
        parser.error(str(exc))
    return int(
        not args.draft
        and any(
            data.get(split) and not data[split]["paired"] for split in ("development", "held_out")
        )
    )


if __name__ == "__main__":
    sys.exit(main())
