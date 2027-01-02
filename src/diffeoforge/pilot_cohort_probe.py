"""One short, sealed comparison against an original specimen on a fixed shared grid."""

import math
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from uuid import uuid4

import numpy as np
import yaml

from diffeoforge import pilot_common_projection as projection
from diffeoforge import reference_calibration_study as study
from diffeoforge.guided_density import controls_for
from diffeoforge.guided_feedback import verify_reference
from diffeoforge.mesh import sha256_file
from diffeoforge.pilot_common_basis import direct_field_physics
from diffeoforge.pilot_projection_worker import _native_run, previous_projection, stage_lock
from diffeoforge.reference_calibration import _canonical_hash
from diffeoforge.reference_production import matching_controls

BUDGET = 12
VERSION = "shared-original-probe-v1"
_PAIR = ContextVar("shared_model_pair", default=None)


@contextmanager
def paired_measurements():
    """Keep immutable source verification and reference distances local to one pair."""
    token = _PAIR.set(dict(sources={}, distances={}))
    try:
        with study.calibration_verification_scope():
            yield
    finally:
        _PAIR.reset(token)


def _stop(cancel):
    if cancel.is_set():
        raise InterruptedError("Shared comparison cancelled")


def _source(approved, cancel):
    from diffeoforge.anatomy_retention_sources import approved_source
    from diffeoforge.reconstruction_material_lineage import _checked_file

    _stop(cancel)
    if _PAIR.get() is None:
        return approved_source(approved, cancel.is_set)
    sources = _PAIR.get()["sources"]
    key = _canonical_hash(approved), cancel
    root = Path(approved["directory"])

    def journals():
        review = root / "visual-reviews.json"
        return (sha256_file(root / study.STUDY_EVENTS),
                sha256_file(review) if review.is_file() else None)

    if key not in sources:
        sources[key] = journals(), approved_source(approved, cancel.is_set)
    witness, source = sources[key]
    parent = verify_reference(approved)
    if (witness != journals()
            or parent.visual_reviews.get(approved["candidate_id"]) is not True):
        raise ValueError("The anatomical approval changed during comparison")
    lineage = source[-1]
    if lineage is not None:
        for row in lineage._files:
            _stop(cancel)
            _checked_file(row, grid="topology_sha256" in row)
    return source


def _momenta(seed, approved, config, assets):
    from diffeoforge.guided_refinement import load_field
    from diffeoforge.reference_surface_blocks import reconcile_prepared_surface

    if seed["target"] != approved["target"] or not projection._eligible_basis(seed, approved):
        raise ValueError("A diagnostic must start from this specimen's own direct field")
    parent = verify_reference(seed)
    candidate = projection._candidate(parent, seed)
    run = study.calibration_candidate_run_directory(candidate)
    field = load_field(run)
    manifest = field.run_report.manifest
    effective = manifest["effective_config"]
    expected = reconcile_prepared_surface(run, config, effective)
    inputs = {r["role"]: r["geometry"]["sha256"] for r in manifest["inputs"]
              if r["role"] in {"template", "subject"}}
    controls = controls_for(parent.attachment_comparison, seed["candidate_id"])
    grid = np.loadtxt(assets["controls"][0], ndmin=2)
    if (inputs != dict(template=assets["template"][1], subject=assets["original"][1])
            or controls["sha256"] != assets["controls"][1]
            or direct_field_physics(effective) != direct_field_physics(expected)
            or field.subject_labels != (approved["target"],)
            or field.control_points.shape != grid.shape
            or not matching_controls(field, grid)
            or field.momenta.shape != (1, len(grid), 3)
            or not np.isfinite(field.momenta).all()):
        raise ValueError("The diagnostic starting field changed grid, specimen or physics")
    return field.momenta_path, sha256_file(field.momenta_path)


def _choice(approved, basis, seed, values):
    return dict(target=approved["target"], approved_reference=approved, basis_reference=basis,
                seed=seed, values=values, budget=BUDGET)


def _files(name, seed):
    result = dict(template="inputs/template.vtk", original="original/" + name,
                  approved="approved/" + name, controls="controls.txt")
    if seed is not None:
        result["initial"] = "momenta.txt"
    return result


@study.calibration_verification_scope()
def _inputs(root, approved, basis, seed, values, cancel):
    _stop(cancel)
    name = approved["target"]
    if (not name or Path(name).name != name or not name.endswith(".vtk")
            or not projection._eligible_basis(basis, approved)):
        raise ValueError("The shared basis does not belong to this approved specimen")
    parent = verify_reference(basis)
    manifest = study._verify_manifest(parent.study_directory)
    original, accepted, regions, _ = _source(approved, cancel)
    template = accepted.material_template
    if not template or template.sha256 != manifest["inputs"]["template"]["sha256"]:
        raise ValueError("The approved fit and shared model need the same template")
    controls = controls_for(parent.attachment_comparison, basis["candidate_id"])
    paths = dict(
        template=(template.path, template.sha256),
        original=(original.path, original.sha256),
        approved=(accepted.surface.path, accepted.surface.sha256),
        controls=(study._safe_study_path(parent.study_directory, controls["copy"]),
                  controls["sha256"]),
    )
    files = _files(name, seed)
    cfg = projection.basis_configuration(parent, basis)
    if (set(values) != set(basis["values"])
            or any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0
                   for v in values.values())
            or any(values[k] != basis["values"][k] for k in (
                "initial_control_point_spacing", "deformation_kernel_width"))):
        raise ValueError("A comparison may vary only attachment width and noise")
    cfg["input"].update(directory=str(root / "original"), template=str(root / files["template"]),
                        subject_pattern="*.vtk")
    cfg["output"]["directory"] = str(root / "projection-runs")
    cfg["project"]["name"] = "Shared model diagnostic"
    prov = cfg["project"]["parameter_provenance"]
    prov.pop("pilot_live_preview", None)
    prov.pop("pilot_review", None)
    for k in ("attachment_kernel_width", "noise_std"):
        prov["ratios"][k] = values[k] / manifest["template_diagonal"]
        prov["sources"][k] = "absolute_override"
    cfg["model"]["attachment"]["kernel_width"] = values["attachment_kernel_width"]
    cfg["model"]["noise_std"] = values["noise_std"]
    cfg["optimization"].update(max_iterations=BUDGET, freeze_template=True,
                               freeze_control_points=True)
    deform = cfg["model"]["deformation"]
    deform["initial_control_points"] = str(root / files["controls"])
    deform.pop("initial_momenta", None)
    deform.pop("initial_momenta_subjects", None)
    if seed is not None:
        paths["initial"] = _momenta(seed, approved, cfg, paths)
        deform.update(initial_momenta=str(root / files["initial"]), initial_momenta_subjects=[name])
    choice = _choice(approved, basis, seed, values)
    data = dict(version=VERSION, choice=choice, regions=regions, launcher=manifest["launcher"],
                assets={k: dict(copy=files[k], sha256=v[1]) for k, v in paths.items()})
    return paths, cfg, data


def _prepare(root, paths, cfg, data):
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root.parent, prefix="probe-") as work:
            stage = Path(work) / "new"
            stage.mkdir()
            for k, (src, digest) in paths.items():
                study._copy_bound(src, stage / data["assets"][k]["copy"], digest)
            study._write_yaml(stage / "projection.yaml", cfg, overwrite=False)
            contract = dict(data, config_sha256=sha256_file(stage / "projection.yaml"))
            saved = dict(contract, sha256=_canonical_hash(contract))
            study._write_json(stage / "probe.json", saved, overwrite=False)
            stage.rename(root)
    return _verify(root, paths, cfg, data)


def _verify(root, paths, cfg, data):
    config = study._safe_study_path(root, "projection.yaml")
    contract = dict(data, config_sha256=sha256_file(config))
    saved = study._read_json(root / "probe.json", "diagnostic contract")
    if (saved != dict(contract, sha256=_canonical_hash(contract))
            or yaml.safe_load(config.read_text(encoding="utf-8")) != cfg):
        raise ValueError("Diagnostic settings, references or marks changed")
    for k, (src, digest) in paths.items():
        path = study._safe_study_path(root, data["assets"][k]["copy"])
        if sha256_file(src) != digest or sha256_file(path) != digest:
            raise ValueError("A diagnostic input changed")
    if list((root / "original").glob("*.vtk")) != [root / "original" / data["choice"]["target"]]:
        raise ValueError("The diagnostic requires exactly one original")
    return saved


def _dispatch(root, contract, factory, cancel, progress):
    runner = projection.ProjectionRunner(root, controller_factory=factory)
    done = Event()

    def watch():
        while not done.wait(.1):
            if cancel.is_set():
                runner.request_cancel()
                return

    def emit(event):
        worker = event.get("worker_event", {})
        payload = worker.get("payload", {})
        iteration = payload.get("iteration")
        if iteration is not None:
            progress(f"Iteration {iteration} of {BUDGET}")
        elif event.get("message"):
            progress(event["message"])

    _stop(cancel)
    if not (root / "last-projection-attempt.json").exists() and (root / "projection-runs").exists():
        raise ValueError("The recorded native diagnostic attempt is missing")
    previous, state = previous_projection(root)
    marker = root / "projection-last-error.json"
    if state == "missing" and (
        not marker.is_file() or study._read_json(marker, "diagnostic cancellation")
        != dict(cancelled_before_start=previous.name, contract_sha256=contract["sha256"])
    ):
        raise ValueError("The previous native diagnostic has no terminal result")
    watcher = Thread(target=watch, daemon=True)
    watcher.start()
    try:
        return _native_run(root, runner, contract, emit)
    except InterruptedError:
        # Only an acknowledged cancellation of this exact attempt before the native
        # directory was created may be retried without a terminal run record.
        attempted, state = previous_projection(root)
        if state == "missing" and attempted != previous and cancel.is_set():
            study._write_json(marker, dict(cancelled_before_start=attempted.name,
                                           contract_sha256=contract["sha256"]), overwrite=True)
        raise
    finally:
        done.set()
        watcher.join()


def _assess(root, run, cfg, data, cancel, progress):
    from diffeoforge.anatomy_retention import _compare_approved_source
    from diffeoforge.reference_ordinary_guard import DECLARATION
    from diffeoforge.result_report import _load_convergence

    progress("Checking the shared field")
    endpoint = projection._evidence(root, run, "original", data, budget=BUDGET)
    history = _load_convergence(run / "logs/convergence.csv")
    if not history or not 0 <= history[-1].iteration <= BUDGET:
        raise ValueError("No matching diagnostic iteration history")
    seconds = float(study._read_json(run / "result.json", "diagnostic result")["duration_seconds"])
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Invalid diagnostic duration")
    field = {}
    if cfg["project"]["parameter_provenance"].get("finite_accepted_guard") == DECLARATION:
        from diffeoforge.ordinary_field_quality import qualify

        quality = qualify(run, root / ("field-" + uuid4().hex[:12]), cancelled=cancel.is_set,
                          event_callback=lambda e: progress(e.get("message", "Checking the field")))
        field = dict(passed=quality["numerical_selection_suitable"])
        for key in ("spatial_resolution_sufficient", "temporal_grid_stable",
                    "optimizer_grid_accuracy", "native_export_reproduction"):
            if key in quality:
                field[key] = quality[key]
    _stop(cancel)
    checks = projection._check_numerics(root / data["assets"]["template"]["copy"], endpoint,
                                        field, cancel.is_set)
    progress("Comparing the original and the approved areas")
    with study.calibration_verification_scope():
        retention = _compare_approved_source(
            endpoint["approved_reference"], endpoint["path"], endpoint["sha256"],
            source=_source(endpoint["approved_reference"], cancel),
            approved_distances=_PAIR.get()["distances"] if _PAIR.get() is not None else None,
            regions=data["regions"], stage="original",
            material_template_sha256=endpoint["template_sha256"], cancelled=cancel.is_set,
        )
    return dict(endpoint, retention=retention, numerical_checks=checks,
                iterations=history[-1].iteration, seconds=seconds, diagnostic_only=True)


def _identity(run, result, contract):
    return dict(
        contract_sha256=contract["sha256"],
        run_directory=str(run),
        manifest_sha256=sha256_file(run / "manifest.json"),
        result_sha256=sha256_file(run / "result.json"),
        inventory_sha256=sha256_file(run / "output-inventory.json"),
        convergence_sha256=sha256_file(run / "logs/convergence.csv"),
        result=result,
    )


def _read(root, contract):
    receipt = study._read_json(root / "probe-result.json", "shared diagnostic")
    digest = receipt.pop("sha256")
    run, state = previous_projection(root)
    if (digest != _canonical_hash(receipt) or state != "completed"
            or run.parent != root / "projection-runs"
            or receipt != _identity(run, receipt["result"], contract)):
        raise ValueError("The completed diagnostic or its evidence changed")
    result = receipt["result"]
    choice, assets = contract["choice"], contract["assets"]
    if (result["run_directory"] != str(run) or result["target"] != choice["target"]
            or result["approved_reference"] != choice["approved_reference"]
            or result["basis_reference"] != choice["basis_reference"]
            or result["manifest_sha256"] != receipt["manifest_sha256"]
            or result["original_sha256"] != assets["original"]["sha256"]
            or result["template_sha256"] != assets["template"]["sha256"]
            or result["control_points_sha256"] != assets["controls"]["sha256"]
            or result["stage"] != "original" or result["diagnostic_only"] is not True
            or not 0 <= result["iterations"] <= BUDGET):
        raise ValueError("Diagnostic evidence does not belong to this specimen")
    for path_key, hash_key in (("path", "sha256"), ("momenta_path", "momenta_sha256")):
        path = Path(result[path_key]).resolve()
        if not path.is_relative_to(run / "output") or sha256_file(path) != result[hash_key]:
            raise ValueError("The diagnostic reconstruction or field changed")
    return result


def ready(root):
    """Presence only. Verification is required before displaying results."""
    return (Path(root) / "probe-result.json").is_file()


def cached_summary(root, *, approved, basis, seed, values, region_hash):
    """Display only, for an already verified pilot view. Never authorize work from this read."""
    root = Path(root).resolve()
    contract = study._read_json(root / "probe.json", "diagnostic contract")
    digest = contract.pop("sha256")
    name = approved["target"]
    if (not name or Path(name).name != name or not name.endswith(".vtk")
            or digest != _canonical_hash(contract) or contract["version"] != VERSION
            or contract["choice"] != _choice(approved, basis, seed, values)
            or _canonical_hash(contract["regions"]) != region_hash):
        raise ValueError("The diagnostic references, settings or areas changed")
    config = study._safe_study_path(root, "projection.yaml")
    if sha256_file(config) != contract["config_sha256"]:
        raise ValueError("The diagnostic configuration changed")
    assets = contract["assets"]
    if ({key: row["copy"] for key, row in assets.items()} != _files(name, seed)
            or list((root / "original").glob("*.vtk")) != [root / "original" / name]):
        raise ValueError("The diagnostic input inventory changed")
    for row in assets.values():
        if sha256_file(study._safe_study_path(root, row["copy"])) != row["sha256"]:
            raise ValueError("A diagnostic input changed")
    for ref in (approved, basis, seed):
        if ref and sha256_file(Path(ref["directory"]) / study.STUDY_MANIFEST) != ref[
                "manifest_sha256"]:
            raise ValueError("A diagnostic source changed")
    source = study._read_json(Path(approved["directory"]) / study.STUDY_MANIFEST, "approval")
    base = study._read_json(Path(basis["directory"]) / study.STUDY_MANIFEST, "shared model")
    originals = [r for r in source["inputs"]["subjects"] if r["filename"] == name]
    controls = controls_for(base["attachment_comparison"], basis["candidate_id"])
    if (len(originals) != 1 or originals[0]["sha256"] != assets["original"]["sha256"]
            or source["inputs"]["template"]["sha256"] != assets["template"]["sha256"]
            or base["inputs"]["template"]["sha256"] != assets["template"]["sha256"]
            or base["launcher"] != contract["launcher"]
            or controls["sha256"] != assets["controls"]["sha256"]):
        raise ValueError("The diagnostic original, template, grid or launcher changed")
    return _read(root, dict(contract, sha256=digest))


def run_probe(root, *, approved, basis, seed, values, cancel, progress=None, factory=None,
              cached_only=False):
    """Run or reverify one diagnostic. It never writes a pilot review or adopts settings."""
    from diffeoforge.mesh_filter_worker import mesh_filter_cancellation

    root = Path(root).resolve()
    progress = progress or (lambda _: None)
    if cached_only and not ready(root):
        raise ValueError("This shared diagnostic has no completed evidence")
    scope = paired_measurements() if _PAIR.get() is None else nullcontext()
    with scope, mesh_filter_cancellation(cancel.is_set):
        paths, cfg, data = _inputs(root, approved, basis, seed, values, cancel)
        _stop(cancel)
        if cached_only:
            return _read(root, _verify(root, paths, cfg, data))
        contract = _prepare(root, paths, cfg, data)
        with stage_lock(root, "probe", busy_message="This diagnostic is already running"):
            _stop(cancel)
            if (root / "probe-result.json").exists():
                return _read(root, contract)
            run = _dispatch(root, contract, factory, cancel, progress)
            _stop(cancel)
            result = _assess(root, run, cfg, data, cancel, progress)
            _stop(cancel)
            _verify(root, paths, cfg, data)
            receipt = _identity(run, result, contract)
            study._write_json(root / "probe-result.json",
                              dict(receipt, sha256=_canonical_hash(receipt)), overwrite=False)
            return _read(root, contract)
