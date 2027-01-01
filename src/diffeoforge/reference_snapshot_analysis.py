"""Lazy, immutable scientific analysis of a verified joint atlas state."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import time
from html import escape
from pathlib import Path

from diffeoforge import __version__
from diffeoforge._snapshot_export import WRITER, export_state
from diffeoforge._snapshot_metrics import morphospace, surface_metrics
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_pca import _write_json_exclusive
from diffeoforge.reference_production import active, shooting_source
from diffeoforge.runs import publish_directory_exclusive, utc_now
from diffeoforge.strict_json import load_strict_json_object

VERSION = "snapshot-analysis-v1"


def _source(run, iteration, snapshot):
    config = snapshot["manifest"]["effective_config"]
    state = snapshot["state"]
    runtime = config["runtime"]
    if (not active(config) or state["iteration"] != iteration
            or not re.fullmatch("[0-9a-f]{64}", state["sha256"])):
        raise ConfigurationError("Incompatible atlas state or numerical profile")
    # Bind the original state independently of the containing continuation.
    # No later observations, terminal outputs, QC decisions or PCA are imported.
    return {
        "kind": "saved_joint_atlas_state",
        "containing_run_id": snapshot["manifest"]["run_id"],
        "containing_manifest_sha256": sha256_file(run / "manifest.json"),
        "original_run_id": state["run_id"],
        "iteration": iteration,
        "state_sha256": state["sha256"],
        "checkpoint_sha256": state["checkpoint_sha256"],
        "criteria": state["criteria"],
        "measurement": state["measurement"],
        "stopping_policy": state["policy"],
        "model": config["model"],
        "runtime": {k: runtime[k] for k in ("production_profile", "precision",
                                           "device", "kernel_backend")},
        "writer_sha256": hashlib.sha256((shooting_source(config) + WRITER).encode()).hexdigest(),
    }


def _inventory(root):
    inventory = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or path.resolve() != path:
            raise ConfigurationError("Linked snapshot analysis artifact")
        relative = path.relative_to(root).as_posix()
        if path.is_dir() or relative in ("manifest.json", "manifest.sha256"):
            continue
        if not path.is_file():
            raise ConfigurationError("Unexpected snapshot analysis artifact")
        inventory[relative] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    return inventory


def _verify(root, source):
    """Fail closed on stale, incomplete, unbound or externally modified bundles."""
    if not root.is_dir() or root.is_symlink() or root.resolve() != root:
        raise ConfigurationError("Invalid snapshot analysis directory")
    path = root / "manifest.json"
    checksum = root / "manifest.sha256"
    if (path.is_symlink() or checksum.is_symlink() or not path.is_file()
            or not checksum.is_file()
            or checksum.read_bytes() != (sha256_file(path) + "\n").encode()):
        raise ConfigurationError("Incomplete or corrupt snapshot analysis manifest")
    record = load_strict_json_object(path.read_bytes(), path, label="Snapshot analysis")
    inventory = _inventory(root)
    if (record.get("version") != VERSION or record.get("source") != source
            or record.get("visual_review") != "not_reviewed"
            or record.get("anatomical_approval") is not False
            or record.get("status") != "completed"
            or inventory.get("state.json", {}).get("sha256") != source["state_sha256"]
            or record.get("artifacts") != inventory):
        raise ConfigurationError("Snapshot analysis integrity or attribution mismatch")
    return root


def _report(root, source, pca, qc):
    origin = escape(source["original_run_id"])
    measurement = source["measurement"]
    method = escape(source["model"]["attachment"]["type"])
    criteria = escape(json.dumps(source["criteria"], ensure_ascii=False))
    rows = []
    for row in qc["subjects"]:
        priority = "Yes" if row["prioritize_inspection"] else "No"
        rows.append(f"<tr><td>{escape(row['subject'])}</td><td>{row['p95']:.8g}</td>"
                    f"<td>{row['p99']:.8g}</td><td>{row['p95_percent']:.6g}%</td>"
                    f"<td>{priority}</td></tr>")
    if pca["status"] == "computed":
        ratios = pca["explained_variance_ratio"]
        summary = (f"Rank {pca['numerical_rank']}. PC1 accounts for {100*ratios[0]:.6g}% "
                   'of variance. <a href="analysis/pca-summary.json">PCA results</a>')
    else:
        summary = "All pairwise distances are zero. No principal axis is identifiable."
    report = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>Saved atlas state at iteration {source['iteration']}</title>
<h1>Saved joint atlas state at iteration {source['iteration']}</h1>
<p>Source run <strong>{origin}</strong>. Attachment {method}.
This report was generated on demand from an immutable state. The parent optimization
may have continued beyond this point. No additional optimization was performed.</p>
<p>State SHA-256 <code>{source['state_sha256']}</code></p>
<p>Criteria recorded with this state <code>{criteria}</code></p>
<p>Objective {measurement['objective']:.17g}, attachment {measurement['attachment']:.17g},
regularity {measurement['regularity']:.17g}. The original stopping policy and measurements
are archived in <a href="state.json">the saved state record</a>.</p>
<h2>Registration screening</h2>
<p><strong>No visual review or anatomical approval has been granted.</strong>
Every specimen remains in the analysis. Priority marks direct inspection.
Distances are unsigned in mesh units. Relative P95 uses the target bounding-box
diagonal. Both percentiles use the larger of the two directions and two repeats.</p>
<table><thead><tr><th>Specimen</th><th>P95</th><th>P99</th><th>Relative P95</th>
<th>Priority</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>Absolute log area ratio P95 {qc['distortion_p95']:.8g}.
Invalid face count {qc['invalid_face_count']}.</p>
<h2>Deformation-kernel morphospace</h2><p>{summary}</p>
<p><a href="analysis/distances.csv">Distances</a> ·
<a href="analysis/nearest-neighbours.csv">Nearest neighbours</a> ·
<a href="analysis/surface-qc.csv">Surface QC</a> ·
<a href="manifest.json">Provenance and artifact checksums</a></p></html>
"""
    (root / "report.html").write_text(report, encoding="utf-8", newline="\n")


def _generate(root, work, run, snapshot, source, cancelled):
    from diffeoforge.reference_calibration_metrics import _bound_subjects
    from diffeoforge.reference_stopping import _revision

    started = time.monotonic()
    template, subjects, atlas, meshes, residuals, receipt = export_state(
        work, run, snapshot, cancelled,
    )
    exported = time.monotonic()
    if cancelled():
        raise InterruptedError("Snapshot analysis cancelled")
    labels = tuple(p.name for p in subjects)
    width = source["model"]["deformation"]["kernel_width"]
    pca = morphospace(root, snapshot["parameters"], width, labels)
    projected = time.monotonic()
    manifest = snapshot["manifest"]
    targets = _bound_subjects(
        dict(zip(labels, subjects, strict=True)), manifest["inputs"],
        atlas_config=manifest["effective_config"],
    )
    qc = surface_metrics(
        root, template, [targets[label] for label in labels], atlas, meshes, residuals, cancelled,
    )
    measured = time.monotonic()
    (work / "output").rename(root / "output")
    _report(root, source, pca, qc)
    state = snapshot["checkpoint"].with_name("state.json")
    (root / "state.json").write_bytes(state.read_bytes())
    if sha256_file(root / "state.json") != source["state_sha256"]:
        raise ConfigurationError("Snapshot metadata changed during analysis")
    terminal = snapshot["report"].get("terminal") or {}
    record = {
        "version": VERSION, "status": "completed", "source": source, "created_at": utc_now(),
        "diffeoforge_version": __version__, "source_revision": _revision(),
        "native_receipt": receipt,
        "containing_run_termination": {
            key: terminal.get(key) for key in ("iteration", "criterion", "reason")
        },
        "cohort": labels, "visual_review": "not_reviewed", "anatomical_approval": False,
        "pca": pca, "surface_qc": qc["protocol"], "artifacts": _inventory(root),
        "seconds": {"export": exported - started, "morphospace": projected - exported,
                    "surface_qc": measured - projected},
    }
    manifest = root / "manifest.json"
    _write_json_exclusive(manifest, record)
    (root / "manifest.sha256").write_bytes((sha256_file(manifest) + "\n").encode())


def _not_cancelled():
    return False


def analyse_snapshot(run: Path | str, iteration: int, *, cancelled=None) -> Path:
    """Return one verified snapshot-analysis bundle, publishing only a complete result."""
    from diffeoforge.reference_stopping import verified_snapshot

    if type(iteration) is not int or iteration < 0:
        raise ConfigurationError("Snapshot iteration must be a nonnegative integer")
    if cancelled is None:
        cancelled = _not_cancelled
    run = Path(run).expanduser().resolve(strict=True)
    snapshot = verified_snapshot(run, iteration)
    source = _source(run, iteration, snapshot)
    parent = run / "snapshot-analysis"
    if parent.is_symlink() or parent.resolve() != parent:
        raise ConfigurationError("Linked snapshot analysis directory")
    parent.mkdir(exist_ok=True)
    target = parent / source["state_sha256"]
    if target.exists() or target.is_symlink():
        return _verify(target, source)
    with tempfile.TemporaryDirectory(prefix=".pending-", dir=parent) as tmp:
        work = Path(tmp)
        stage = work / "bundle"
        stage.mkdir()
        if cancelled():
            raise InterruptedError("Snapshot analysis cancelled")
        _generate(stage, work, run, snapshot, source, cancelled)
        del snapshot  # Release the checkpoint arrays before the final source check.
        _verify(stage, source)
        if cancelled():
            raise InterruptedError("Snapshot analysis cancelled")
        # A concurrent continuation or damaged input must not silently change attribution.
        if _source(run, iteration, verified_snapshot(run, iteration)) != source:
            raise ConfigurationError("Snapshot source changed while analyzing")
        try:
            publish_directory_exclusive(stage, target)
        except ConfigurationError:
            if not target.exists():
                raise
            return _verify(target, source)
    return target
