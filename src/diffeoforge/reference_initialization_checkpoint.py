"""Atomic, bounded generations of fixed-basis initialization state and progress."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.strict_json import load_strict_json_object

GENERATIONS = "atlas-initializers"
STATE = "deformetrica-state.p"
PROGRESS = "atlas-initialization.json"
REVIEW_DUE = "early-atlas-pending.json"


@dataclass(frozen=True)
class InitializationGeneration:
    checkpoint: Path
    digest: str
    progress: Path
    progress_digest: str
    indices: tuple[int, ...]


def verify_metadata(record, plan, phase):
    """Match the receipt to this cohort and the adapter's deterministic row order."""
    labels = plan["subject_labels"]
    completed = set(plan["completed_initialization_indices"]) | set(plan.get("pilot_indices", ()))
    pending = [i for i in range(len(labels)) if i not in completed]
    generation = record.get("generation")
    indices = record.get("completed_indices")
    if (record.get("version") != "0.2" or record.get("phase") != phase
            or record.get("subject_labels") != labels
            or record.get("subject_sha256") != plan["subject_sha256"]
            or type(generation) is not int or not len(completed) <= generation <= len(labels)
            or not isinstance(indices, list) or not all(type(i) is int for i in indices)
            or indices != sorted(completed.union(pending[:generation - len(completed)]))
            or (phase == "joint" and generation != len(labels))):
        raise ConfigurationError("Invalid atlas initialization generation or cohort order.")


def _file_digest(output, path, records):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ConfigurationError(f"Missing or linked initialization artifact: {path.name}")
    digest = sha256_file(path)
    if records is not None:
        key = path.relative_to(output).as_posix()
        record = records.get(key)
        if (record is None or digest != record.get("sha256")
                or path.stat().st_size != record.get("bytes")):
            raise ConfigurationError(f"Initialization artifact differs from inventory: {key}")
    return digest


def select_generation(run, plan, inventory=None):
    """Never use a staging directory or rewind a joint fit or a sealed review."""
    from diffeoforge.reference_atlas_handoff import EARLY_CHECK, INITIAL_SCREEN

    output = Path(run) / "output"
    root = output / GENERATIONS
    records = None
    if inventory is not None:
        if any(not isinstance(row, dict) or not isinstance(row.get("path"), str)
               for row in inventory["files"]):
            raise ConfigurationError("Invalid atlas output inventory.")
        records = {row["path"]: row for row in inventory["files"]}
        if len(records) != len(inventory["files"]):
            raise ConfigurationError("Ambiguous atlas output inventory.")
        receipts = (PROGRESS, EARLY_CHECK, REVIEW_DUE, INITIAL_SCREEN, "atlas-initialized-state.p")
        for name in receipts:
            path = output / name
            if name in records or path.exists() or path.is_symlink():
                _file_digest(output, path, records)

    # Joint optimization and sealed reviews own the canonical checkpoint.
    if any((output / name).exists() for name in (PROGRESS, EARLY_CHECK, REVIEW_DUE)):
        return None
    if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
        raise ConfigurationError("Linked initialization generation directory.")
    if records is None:
        names = {p.name for p in root.iterdir()} if root.is_dir() else set()
    else:
        names = {name.split("/")[1] for name in records if name.startswith(GENERATIONS + "/")}
    generations = sorted((n for n in names if len(n) == 8 and n.isascii() and n.isdigit()),
                         reverse=True)
    if not generations:
        return None
    initialized = output / "atlas-initialized-state.p"
    if initialized.exists() and _file_digest(output, initialized, records) != _file_digest(
        output, output / STATE, records
    ):
        raise ConfigurationError("Joint atlas state differs from the unsealed initializer.")
    for name in generations:
        directory = root / name
        if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
            raise ConfigurationError("Linked initialization checkpoint directory.")
        progress = directory / PROGRESS
        state = directory / STATE
        try:
            progress_digest = _file_digest(output, progress, records)
            payload = progress.read_bytes()
            if hashlib.sha256(payload).hexdigest() != progress_digest:
                continue
            record = load_strict_json_object(payload, progress, label="Atlas initialization")
            verify_metadata(record, plan, "initialization")
            if record["generation"] != int(name):
                continue
            digest = _file_digest(output, state, records)
            if record.get("checkpoint_sha256") != digest:
                continue
        except (OSError, ValueError):
            continue
        return InitializationGeneration(state, digest, progress, progress_digest,
                                        tuple(record["completed_indices"]))
    raise ConfigurationError("No complete, verified atlas initialization generation remains.")


def verified_joint_seed(run, plan, inventory, checkpoint_hash):
    """Recognize a verified initializer interrupted before its first joint derivative."""
    from diffeoforge.reference_atlas_handoff import (
        EARLY_CHECK,
        _verify_initial_screen,
        direct_joint_start_enabled,
    )
    from diffeoforge.reference_final_export_recovery import checkpoint_iteration
    from diffeoforge.runs import _read_manifest

    if direct_joint_start_enabled(plan):
        return False
    output = Path(run) / "output"
    records = {row["path"]: row for row in inventory["files"]}
    if REVIEW_DUE in records or checkpoint_iteration(output / STATE) != 0:
        return False
    if PROGRESS in records or EARLY_CHECK in records:
        initialized = output / "atlas-initialized-state.p"
        if _file_digest(output, initialized, records) != checkpoint_hash:
            return False
        if EARLY_CHECK in records:
            # A starting-fit pause occurs before publication of joint progress.
            path = output / EARLY_CHECK
            _file_digest(output, path, records)
            review = load_strict_json_object(path.read_bytes(), path, label="Early atlas check")
            if review.get("phase") != "initialization" or not review.get("pilot_indices"):
                return False
            _verify_initial_screen(run, plan, review)
            return True
        path = output / PROGRESS
        digest = _file_digest(output, path, records)
    else:
        # A successor may itself be interrupted before its first local publication.
        protected = {r["path"]: r["sha256"] for r in _read_manifest(run)["protected_artifacts"]}
        if protected.get("resume/source-checkpoint.p") != checkpoint_hash:
            return False
        path = Path(run) / "resume" / PROGRESS
        digest = protected.get("resume/" + PROGRESS)
        if digest is None:
            approval = plan.get("initial_fit_screen_binding", {})
            return (approval.get("checkpoint_sha256") == checkpoint_hash
                    and approval.get("check_sha256") == protected.get("resume/" + EARLY_CHECK)
                    and "resume/" + EARLY_CHECK in protected)
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != digest:
        return False
    receipt = load_strict_json_object(payload, path, label="Atlas progress")
    phase = receipt.get("phase")
    if phase != "joint" and not (path.parent.name == "resume" and phase == "initialization"):
        return False
    verify_metadata(receipt, plan, phase)
    return receipt.get("checkpoint_sha256") == checkpoint_hash


def pending_review_meshes(run, progress, plan, inventory, protected):
    """Keep the original comparison baseline when the joint run stops before review."""
    from diffeoforge.reference_atlas_handoff import early_review_enabled

    if not early_review_enabled(plan) or plan.get("early_review_approved"):
        return []
    data = load_strict_json_object(progress.read_bytes(), progress, label="Atlas progress")
    if data.get("version") != "0.2" or data.get("phase") != "joint":
        return []
    verify_metadata(data, plan, "joint")
    rows = data.get("before")
    if (not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
            or [row.get("index") for row in rows] != plan["pilot_indices"]):
        raise ConfigurationError("Missing or invalid pre-joint pilot comparisons.")
    records = {row["path"]: row for row in inventory["files"]}
    copies = []
    for row in rows:
        relative = row.get("path")
        if (not isinstance(relative, str) or type(row["index"]) is not int
                or not relative.startswith(f"early-atlas-before/pilot-{row['index']:04d}.")
                or "/" in relative.split("/", 1)[1] or "\\" in relative or ":" in relative):
            raise ConfigurationError("Unsafe pre-joint pilot mesh path.")
        source = progress.parent / relative
        if source.parent.is_symlink() or source.is_symlink():
            raise ConfigurationError("Linked pre-joint pilot mesh.")
        if progress.parent == run / "output":
            digest = _file_digest(progress.parent, source, records)
        else:
            digest = protected.get("resume/" + relative)
        if not digest or digest != row.get("sha256"):
            raise ConfigurationError("Pre-joint pilot mesh binding changed.")
        copies.append((source, relative, digest))
    return copies


def verify_pending_review(path, plan, checkpoint_digest):
    value = load_strict_json_object(path.read_bytes(), path, label="Pending early atlas review")
    iteration = value.get("iteration")
    if (not plan.get("early_review_enabled", True) or "early_review_iteration" not in plan
            or value.get("version") != "0.1" or type(iteration) is not int
            or not 0 <= iteration <= plan["early_review_iteration"]
            or value.get("checkpoint_sha256") != checkpoint_digest):
        raise ConfigurationError("Pending early review differs from the joint checkpoint.")


# Compiled into sitecustomize.py for the isolated, pinned reference interpreter.
NATIVE_GENERATIONS = r"""
import shutil as _df_shutil

def _df_resume_receipt(estimator, name):
    expected = _DF_ATLAS_RESUME_HASHES.get(name)
    if expected is None:
        return {}
    with open(_df_os.path.join(estimator.output_dir, "..", "resume", name), "rb") as stream:
        payload = stream.read()
    if _df_hashlib.sha256(payload).hexdigest() != expected:
        raise RuntimeError("The protected atlas resume receipt changed")
    return _df_json.loads(payload.decode("utf-8"))

def _df_publish_initializer(estimator, labels, completed, recent):
    root = _df_os.path.join(estimator.output_dir, "atlas-initializers")
    _df_os.makedirs(root, exist_ok=True)
    stage = _df_tempfile.mkdtemp(prefix=".pending-", dir=root)
    final = _df_os.path.join(root, "%08d" % len(completed))
    state = _df_os.path.join(stage, "deformetrica-state.p")
    progress = _df_os.path.join(stage, "atlas-initialization.json")
    original = estimator.state_file
    try:
        estimator.state_file = state
        estimator._dump_state_file()
    finally:
        estimator.state_file = original
    if not _df_os.path.getsize(state):
        raise RuntimeError("Empty initializer checkpoint")
    receipt = dict(version="0.2", phase="initialization", generation=len(completed),
                   subject_labels=labels, subject_sha256=_DF_ATLAS_PLAN["subject_sha256"],
                   completed_indices=sorted(completed), checkpoint_sha256=_df_digest(state))
    _df_json_atomic(progress, receipt)
    with open(progress) as stream:
        if _df_json.load(stream) != receipt or _df_digest(state) != receipt["checkpoint_sha256"]:
            raise RuntimeError("Could not verify the new atlas initialization generation")
    # Same-volume rename is the only activation. An interrupted writer leaves
    # the previous pair untouched, even after both pending files exist.
    _df_os.rename(stage, final)
    recent.append(final)
    if len(recent) > 2:
        oldest = recent.pop(0)
        for filename in ("deformetrica-state.p", "atlas-initialization.json"):
            _df_os.unlink(_df_os.path.join(oldest, filename))
        _df_os.rmdir(oldest)
    return receipt, _df_os.path.join(final, "deformetrica-state.p")

def _df_copy_initial_file(source, destination, expected):
    folder = _df_os.path.dirname(destination)
    _df_os.makedirs(folder, exist_ok=True)
    fd, temporary = _df_tempfile.mkstemp(prefix=".df-initialization-", dir=folder)
    try:
        with _df_os.fdopen(fd, "wb") as target, open(source, "rb") as stream:
            _df_shutil.copyfileobj(stream, target)
            target.flush()
            _df_os.fsync(target.fileno())
        if _df_digest(temporary) != expected:
            raise RuntimeError("Atlas initialization source changed")
        _df_os.replace(temporary, destination)
    finally:
        if _df_os.path.exists(temporary):
            _df_os.unlink(temporary)
"""
