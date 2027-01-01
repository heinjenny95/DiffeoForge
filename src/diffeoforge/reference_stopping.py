"""Bind joint monitoring to the prepared native engine, inputs and accepted history."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

from diffeoforge import __version__
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_stop import atlas_iteration_limit, independent
from diffeoforge.reference_morphospace_native import manifest_subject_labels
from diffeoforge.reference_optimizer_state import optimizer_model_signature
from diffeoforge.reference_production import PROFILE, fingerprint
from diffeoforge.strict_json import load_strict_json_object
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

REPORT = "stopping-criteria.json"
SUMMARY = "Stopping criteria summary.csv"
STATES = "stopping-states"
SEED = "stopping-seed.json"
CHECKPOINT = "deformetrica-state.p"
# The preceding observer used the same field files, snapshots, thresholds
# and first-hit decisions. Its only missing behavior was the liveness guard.
_PRE_GUARD_OBSERVER = "1feaa7ad42e1d38bf1ce2a3b5e9d09dbd71795d5b0aa6d243d9f9d61d3213dad"
_PRE_STRICT_OBSERVER = "1752a8177044e09c8b4fa997613d2da3a02fcd94bc40f1511fb1cfb5ff3cbe18"


def _revision():
    # Keep packaged applications independent of Git. The exact deployed code
    # remains bound by the protected adapter and implementation hashes.
    root = Path(__file__).resolve().parents[2]
    if not (root / ".git").exists():
        return "unavailable"
    # A linked Windows worktree has an absolute drive-letter gitdir that
    # Linux Git cannot resolve. Use the owning Git client when run in WSL.
    clients = ["git"]
    if os.name == "posix" and re.match(r"^/mnt/[a-z]/", str(root)):
        clients.append("git.exe")
    for client in clients:
        try:
            revision = subprocess.check_output(
                [client, "rev-parse", "--verify", "HEAD"], cwd=root, text=True,
                stderr=subprocess.DEVNULL, timeout=5,
                **hidden_windows_process_kwargs(),
            ).strip()
            if re.fullmatch(r"[a-f0-9]{40,64}", revision):
                return revision
        except (OSError, subprocess.SubprocessError):
            pass
    return "unavailable"


def _implementation():
    from diffeoforge.reference_morphospace_stopping import metric_source
    from diffeoforge.reference_stopping_native import SOURCE

    return hashlib.sha256((SOURCE + metric_source()).encode()).hexdigest()


def stopping_context(config, labels, run_id, *, parent=None, seed_sha256=None):
    if not independent(config.get("project", {}).get("atlas_stop")):
        return None
    return {
        "version": 1, "software_version": __version__, "source_revision": _revision(),
        "atlas_id": config["project"]["name"], "run_id": run_id or "preview",
        "model_signature": optimizer_model_signature(config, tuple(labels)),
        "iteration_limit": atlas_iteration_limit(config), "numerical_profile": PROFILE,
        "settings_sha256": fingerprint(config), "implementation_sha256": _implementation(),
        "parent": parent, "seed_sha256": seed_sha256,
        "history_unknown": bool(parent and not independent(parent["policy"])),
    }


def _require(condition, detail):
    if not condition:
        raise ConfigurationError("Invalid joint stopping evidence. " + detail)


def _file(root, relative, records, expected=None):
    path = root / relative
    _require(path.is_file() and path.resolve() == path and not path.is_symlink(),
             f"Missing or redirected file {relative}.")
    digest = sha256_file(path)
    if records is not None:
        _require(records.get(relative) == digest, f"Inventory mismatch for {relative}.")
    if expected is not None:
        _require(expected == digest, f"Checksum mismatch for {relative}.")
    return path, digest


def _json(root, relative, records, expected=None):
    path, digest = _file(root, relative, records, expected)
    data = path.read_bytes()
    _require(hashlib.sha256(data).hexdigest() == digest, "Changed during inspection.")
    return load_strict_json_object(data, path, label="Stopping evidence"), digest


def _index(run, manifest, records, *, complete):
    cfg = manifest["effective_config"]
    policy = cfg["project"].get("atlas_stop")
    if not independent(policy):
        return None
    out = run / "output"
    if not complete and not (out / REPORT).exists() and REPORT not in (records or {}):
        return None
    report, _ = _json(out, REPORT, records)
    ctx = report.get("context")
    labels = manifest_subject_labels(manifest)
    _require(isinstance(ctx, dict) and report.get("version") == 1
             and ctx.get("version") == 1 and ctx.get("run_id") == manifest["run_id"]
             and ctx.get("atlas_id") == cfg["project"]["name"]
             and ctx.get("numerical_profile") == PROFILE and report.get("policy") == policy
             and ctx.get("settings_sha256") == fingerprint(cfg)
             and ctx.get("model_signature") == optimizer_model_signature(cfg, labels)
             and ctx.get("iteration_limit") == atlas_iteration_limit(cfg)
             and isinstance(report.get("states"), dict) and isinstance(report.get("hits"), dict)
             and isinstance(report.get("criteria"), dict)
             and report.get("primary") in report["criteria"],
             "Report does not belong to this prepared atlas.")
    adapter = (run / "engine/sitecustomize.py").read_text(encoding="utf-8")
    _require(isinstance(ctx.get("implementation_sha256"), str)
             and re.fullmatch("[0-9a-f]{64}", ctx["implementation_sha256"])
             and ctx["implementation_sha256"] in adapter and ctx["settings_sha256"] in adapter,
             "Unbound stopping implementation.")
    if complete:
        _file(out, SUMMARY, records)
        terminal = report.get("terminal")
        _require(not report.get("failed") and isinstance(terminal, dict)
                 and terminal.get("export") == "complete"
                 and terminal["iteration"] == report["latest"]["iteration"],
                 "Missing terminal measurements or incomplete export.")
        _file(out, CHECKPOINT, records, terminal["checkpoint_sha256"])
        if policy["monitor"]:
            for k in (report["tracking_start_iteration"], terminal["iteration"]):
                _require(str(k) in report["states"], f"Missing required snapshot at {k}.")
            _require(all(str(k) in report["states"] for k in report["hits"].values()),
                     "Missing first-hit snapshot.")
    return report


def verify_terminal(run, manifest):
    """Require both the scientific ledger and terminal export before reporting success."""
    from diffeoforge.reference_morphospace_stopping import read_morphospace_stability
    from diffeoforge.reference_stopping_native import criteria

    report = _index(run, manifest, None, complete=True)
    if report is None:
        return
    terminal = report["terminal"]
    policy = report["policy"]
    primary, rules = criteria(policy, atlas_iteration_limit(manifest["effective_config"]))
    history = read_morphospace_stability(run)
    _require(history and history["terminal"] and all(
        terminal.get(k) == v for k, v in history["terminal"].items()
    ), "Terminal records disagree.")
    _check_joint_checkpoint(
        manifest, run / "output" / CHECKPOINT, terminal["checkpoint_sha256"],
        terminal["iteration"], history, run / "output",
    )
    _require(report["primary"] == primary
             and all(report["criteria"].get(k) == v for k, v in rules.items()),
             "Primary rule or thresholds changed.")
    if terminal["criterion"] is not None:
        _require(terminal["criterion"] == primary and primary in report["hits"],
                 "Unsubstantiated primary stop.")
    for key, info in report["states"].items():
        state, _ = _snapshot(run / "output", info, None, int(key), manifest)
        _require(history["observations"][:len(state["observations"])] == state["observations"],
                 "Snapshot observation prefix mismatch.")


def _evidence(run, *, snapshot=False):
    from diffeoforge.runs import (
        _read_json_object,
        _read_manifest,
        _read_output_inventory,
        _verify_protected_artifacts,
    )

    manifest = _read_manifest(run)
    _verify_protected_artifacts(run, manifest, verify_surfaces=True)
    result = _read_json_object(run / "result.json", "Run result")
    _require(result["run_id"] == manifest["run_id"], "Foreign run result.")
    _, inventory = _read_output_inventory(run, result)
    records = {row["path"]: row["sha256"] for row in inventory["files"]}
    completed = result["status"] == "completed"
    # A historical state's own scientific evidence is independent of later
    # exports and of the final checkpoint. Require its bound ledger and inputs.
    report = _index(run, manifest, records, complete=completed and not snapshot)
    if report and not completed and report.get("terminal") is None:
        from diffeoforge.reference_final_export_recovery import checkpoint_iteration

        if CHECKPOINT in records:
            path, digest = _file(run / "output", CHECKPOINT, records)
            report = _recover_publication(
                run, manifest, records, report, checkpoint_iteration(path), digest,
            )
        report["failed"] = True
        report["host_status"] = result["status"]
    return manifest, report, records


def read_stopping_report(run):
    """Read an inventoried report. Historical sources have no first-hit register."""
    return _evidence(Path(run).resolve())[1]


def _snapshot(out, info, records, iteration, manifest):
    name = f"{STATES}/iteration-{iteration}"
    state, digest = _json(out, name + "/state.json", records, info["state_sha256"])
    path, cp_hash = _file(out, name + "/" + CHECKPOINT, records, info["checkpoint_sha256"])
    labels = manifest_subject_labels(manifest)
    cfg = manifest["effective_config"]
    _require(state["version"] == 1 and state["iteration"] == info["iteration"] == iteration
             and state["run_id"] == info["run_id"] == state["context"]["run_id"]
             and state["checkpoint_sha256"] == cp_hash
             and tuple(state["subject_labels"]) == labels
             and state["context"]["model_signature"] == optimizer_model_signature(cfg, labels)
             and state["measurement"]["iteration"] == iteration,
             "Snapshot identity, cohort or model mismatch.")
    return dict(state, sha256=digest), path


def verified_snapshot(run, iteration):
    """Verify one retained state, including its inputs and preceding observation fields."""
    from diffeoforge.reference_joint_curvature import PROFILE
    from diffeoforge.reference_snapshot_checkpoint import read_blocks

    run = Path(run).resolve()
    manifest, report, records = _evidence(run, snapshot=True)
    _require(type(iteration) is int and iteration >= 0 and report
             and str(iteration) in report["states"], "No verified snapshot at this iteration.")
    state, checkpoint = _snapshot(
        run / "output", report["states"][str(iteration)], records, iteration, manifest,
    )
    for row in state["observations"]:
        k, field = row["iteration"], row["checkpoint"]
        _require(type(k) is int and 0 <= k <= iteration, "Future snapshot observation.")
        if field is not None:
            relative = f"morphospace-checkpoints/iteration-{k}.npz"
            _require(field["path"] == relative, "Invalid field reference.")
            _file(run / "output", relative, records, field["sha256"])
    profile = manifest["effective_config"]["optimization"].get("line_search_profile")
    blocks = read_blocks(checkpoint, state["checkpoint_sha256"], iteration,
                         state["context"]["model_signature"], len(state["subject_labels"]),
                         curvature=profile == PROFILE)
    row = state["measurement"]
    _require(all(row[k] == blocks[k] for k in ("initial_objective", "attachment", "regularity"))
             and row["objective"] == blocks["attachment"] + blocks["regularity"]
             and isinstance(blocks["stopping"], dict)
             and blocks["stopping"]["previous_objective"] == row["previous_objective"]
             and blocks["stopping"]["iteration"] == iteration
             and blocks["stopping"]["run_id"] == state["run_id"],
             "Checkpoint and snapshot objectives differ.")
    return dict(manifest=manifest, report=report, state=state, checkpoint=checkpoint, **blocks)


def _recover_publication(run, manifest, records, report, k, checkpoint_hash):
    """Reconcile a committed directory after a kill between rename and journal update."""
    from diffeoforge.reference_stopping_native import criteria

    out = run / "output"
    relative = f"{STATES}/iteration-{k}"
    if not (out / relative).exists() or report and str(k) in report["states"]:
        return report
    state, digest = _json(out, relative + "/state.json", records)
    info = dict(iteration=k, run_id=manifest["run_id"], state_sha256=digest,
                checkpoint_sha256=checkpoint_hash)
    _snapshot(out, info, records, k, manifest)
    cfg = manifest["effective_config"]
    policy = cfg["project"]["atlas_stop"]
    primary, rules = criteria(policy, atlas_iteration_limit(cfg))
    _require(state["context"]["settings_sha256"] == fingerprint(cfg)
             and state["policy"] == policy and set(state["criteria"]) <= rules.keys(),
             "Stray snapshot at the interrupted checkpoint.")
    if report is None:
        report = dict(version=1, context=state["context"], policy=policy,
                      primary=primary, criteria=rules, evaluated=[],
                      tracking=dict.fromkeys(rules, k),
                      joint_origin_iteration=state["joint_origin_iteration"],
                      tracking_start_iteration=k, hits={}, states={})
    report["states"][str(k)] = info
    for key in state["criteria"]:
        _require(report["hits"].setdefault(key, k) == k, "Would overwrite an earlier hit.")
    return report


def stage_stopping(source, destination, evidence, config, run_id, artifacts):
    """Carry immutable first hits into a distinct, independently verifiable successor."""
    from diffeoforge.reference_final_export_recovery import checkpoint_iteration

    if not independent(config["project"].get("atlas_stop")):
        return None
    manifest = evidence.manifest
    origin = manifest["effective_config"]
    previous = origin["project"].get("atlas_stop")
    labels = manifest_subject_labels(manifest)
    parent = dict(run_id=manifest["run_id"], policy=previous,
                  manifest_sha256=sha256_file(source / "manifest.json"),
                  checkpoint_sha256=evidence.checkpoint_sha256)
    seed_hash = None
    if evidence.optimizer_state:
        _require(optimizer_model_signature(config, labels) ==
                 optimizer_model_signature(origin, labels), "Incompatible optimizer signature.")
        _require(evidence.morphospace_history is not None, "Missing joint measurement history.")
        k = checkpoint_iteration(evidence.checkpoint_path)
        parent["iteration"] = k
        if independent(previous):
            _require(previous["monitor"] == config["project"]["atlas_stop"]["monitor"],
                     "Monitoring cannot be changed within a continuation chain.")
            _check_joint_checkpoint(
                manifest, evidence.checkpoint_path, evidence.checkpoint_sha256, k,
                evidence.morphospace_history.report, destination / "resume",
            )
            seed_hash = _stage_seed(source, destination, manifest, evidence, k, artifacts)
    return stopping_context(config, labels, run_id, parent=parent, seed_sha256=seed_hash)


def _check_joint_checkpoint(manifest, checkpoint, digest, iteration, history, fields):
    """Verify optimizer identity before launching any joint continuation.

    An interruption before the first new write may retain the exact protected
    parent checkpoint. Otherwise the stopping block must name this run.
    """
    from diffeoforge.reference_joint_curvature import PROFILE as curvature
    from diffeoforge.reference_morphospace_history import verify_distance_decisions
    from diffeoforge.reference_snapshot_checkpoint import read_blocks

    cfg = manifest["effective_config"]
    labels = manifest_subject_labels(manifest)
    state = read_blocks(
        checkpoint, digest, iteration, optimizer_model_signature(cfg, labels), len(labels),
        curvature=cfg["optimization"].get("line_search_profile") == curvature,
    )
    meta = state["stopping"]
    inherited = any(
        entry["path"] == "resume/source-checkpoint.p" and entry["sha256"] == digest
        for entry in manifest["protected_artifacts"]
    )
    if not inherited:
        _require(isinstance(meta, dict) and type(meta.get("version")) is int
                 and meta["version"] == 1
                 and type(meta.get("iteration")) is int and meta["iteration"] == iteration
                 and meta.get("run_id") == manifest["run_id"],
                 "Joint checkpoint belongs to a different run or iteration.")
    verify_distance_decisions(fields, history, labels, iteration, state)


def _stage_seed(source, destination, manifest, evidence, k, artifacts):
    from diffeoforge.runs import _copy_and_verify, _write_json_exclusive

    out = source / "output"
    engine = destination / "engine"
    records = {row["path"]: row["sha256"] for row in evidence.inventory["files"]}
    completed = evidence.terminal_status == "completed"
    report = _index(source, manifest, records, complete=completed)
    inherited = {}
    inherited_keys = set()
    if not completed:
        if report is None and (source / "engine" / SEED).is_file():
            # A second interruption can precede even the first journal update.
            inherited = {item["path"][7:]: item["sha256"]
                         for item in manifest["protected_artifacts"]
                         if item["path"].startswith("engine/")}
            report, _ = _json(source / "engine", SEED, inherited)
            inherited_keys = set(report["states"])
        report = _recover_publication(source, manifest, records, report, k,
                                      evidence.checkpoint_sha256)
    if report is None:
        _require(k == evidence.morphospace_history.origin_iteration,
                 "Missing first-hit evidence after the joint origin.")
        return None
    _require(report["context"]["implementation_sha256"] in (
        _implementation(), _PRE_GUARD_OBSERVER, _PRE_STRICT_OBSERVER),
             "Incompatible stopping implementation. Preserve the original version.")
    if not report["policy"]["monitor"]:
        return None
    for key, info in report["states"].items():
        index = info["iteration"]
        _require(type(index) is int and str(index) == key and 0 <= index <= k,
                 "Snapshot outside the retained accepted history.")
        root = source / "engine" if key in inherited_keys else out
        _snapshot(root, info, inherited if key in inherited_keys else records, index, manifest)
        relative = f"{STATES}/iteration-{index}"
        folder = engine / relative
        folder.mkdir(parents=True)
        for name, field in (("state.json", "state_sha256"), (CHECKPOINT, "checkpoint_sha256")):
            _copy_and_verify(root / relative / name, folder / name, info[field])
            artifacts.append(folder / name)
    # A kill before publication must retry the decision at the exact recovered
    # accepted state. Never turn a later checkpoint into an earlier first hit.
    for key, iteration in list(report["hits"].items()):
        if str(iteration) not in report["states"]:
            _require(not completed and iteration == k, "A retained first hit has no snapshot.")
            del report["hits"][key]
    seed = engine / SEED
    _write_json_exclusive(seed, report)
    artifacts.append(seed)
    return sha256_file(seed)
