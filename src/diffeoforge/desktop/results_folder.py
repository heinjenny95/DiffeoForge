"""Independent, human-readable copies of a released desktop atlas.

Run in the review worker only. These copies are never inputs to scientific
computations, QC, resume, or report verification.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import stat
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from diffeoforge.atlas_crossings import check_cancelled
from diffeoforge.desktop.atlas_stop_text import incomplete_atlas_warning
from diffeoforge.desktop.registration_release import (
    load_visual_review_draft,
    require_registration_release,
    verify_registration_surfaces,
)
from diffeoforge.desktop.result_review import ModernResultArtifact, ModernResultReview
from diffeoforge.desktop.results_files import result_files
from diffeoforge.desktop.results_gallery import (
    GalleryArtifact,
    default_gallery_directory,
    gallery_files,
)
from diffeoforge.desktop.run_layout import DESKTOP_ATLAS_PREFIXES
from diffeoforge.desktop.worker_protocol import sha256_file
from diffeoforge.reference_atlas_handoff import (
    REFINEMENT_METHOD,
    direct_joint_start_enabled,
    initialization,
)
from diffeoforge.reference_atlas_stop import independent
from diffeoforge.runs import publish_directory_exclusive

_Source = bytes | ModernResultArtifact | GalleryArtifact


@dataclass(frozen=True)
class ResultsFolder:
    directory: Path | None = None
    warning: str = ""


def _plain(path: Path, *, directory: bool = False) -> bool:
    info = path.lstat()
    return (
        not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
    )


def project_for_atlas(run: Path) -> Path | None:
    """Only recognize actual project layouts. Never walk up to an unrelated project."""
    # Calibration candidates and validation attempts also carry an atlas.yaml.
    # Their run IDs are not issued by the desktop atlas or export-recovery route.
    if run.parent.name != "runs" or not run.name.startswith(DESKTOP_ATLAS_PREFIXES):
        return None
    root = run.parent.parent
    if (root.name == "selected" and root.parent.parent.name == "calibration"
            and root.parent.name.startswith("guided-pilot-")):
        root = root.parent.parent.parent
    if not (root / "atlas.yaml").is_file() or not _plain(root / "atlas.yaml"):
        return None
    if not _plain(root, directory=True) or root.resolve(strict=True) != root:
        raise ValueError("The project folder is linked.")
    return root


def _source(path: Path, root: Path) -> Path:
    if not path.is_relative_to(root) or not _plain(path) or path.resolve(strict=True) != path:
        raise ValueError("A result source is outside the verified folder or linked.")
    return path


def _check_release(review: ModernResultReview) -> dict[str, str]:
    verify_registration_surfaces(review)
    decisions, inspections = load_visual_review_draft(review)
    require_registration_release(review, decisions, inspections)
    # require_registration_release rechecks all manifest hashes and the QC draft.
    _source(review.workflow_manifest_path, review.run_directory)
    return decisions


def _folder_label(review: ModernResultReview, manifest: dict) -> str:
    # Date of the atlas, not of its PCA or the most recent viewing session.
    when = datetime.fromisoformat(manifest["created_at"].replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise ValueError("Missing time zone in atlas date.")
    label = when.astimezone(UTC).strftime("%Y-%m-%d %H-%M-%S UTC")
    config = manifest.get("effective_config", {})
    plan = initialization(config)
    if plan:
        if plan["method"] == REFINEMENT_METHOD:
            label += " - Refinement"
        elif direct_joint_start_enabled(plan):
            label += " - Direct start"
        else:
            label += " - Individual fits"
    reason = review.optimizer_termination_reason
    stop = {
        "morphospace_stable": "Morphospace stable",
        "iteration_limit": "Iteration limit",
        "maximum_iterations": "Iteration limit",
        "line_search_exhausted": "Line search stopped",
        "numerical_stagnation": "Numerical stagnation",
        "exact_stationarity": "Zero gradient before primary criterion",
    }.get(reason, "Atlas")
    policy = config.get("project", {}).get("atlas_stop")
    if reason == "native_tolerance" and independent(policy):
        name = policy["mode"].removesuffix("_convergence").capitalize()
        stop = f"{name} {policy['tolerance']}"
    elif reason in ("native_tolerance", "tolerance_threshold"):
        tolerance = config.get("optimization", {}).get("convergence_tolerance")
        stop = f"Tolerance {tolerance:g}" if isinstance(tolerance, (float, int)) else "Tolerance"
    if review.optimizer_last_logged_iteration is not None:
        stop += f" - iteration {review.optimizer_cycles_completed}"
    if incomplete_atlas_warning(review):
        stop = f"Incomplete - {stop}"
    return f"{label} - {stop}"


def _size_and_digest(item: _Source) -> tuple[int, str]:
    if isinstance(item, bytes):
        return len(item), hashlib.sha256(item).hexdigest()
    return item.bytes, item.sha256


def _matches(folder: Path, files: dict[str, _Source]) -> bool:
    """Never adopt different content or follow a replaced directory or file."""
    for name, item in files.items():
        check_cancelled()
        path = folder / name
        size, digest = _size_and_digest(item)
        try:
            if (not _plain(path) or path.resolve(strict=True) != path
                    or path.stat().st_size != size or sha256_file(path) != digest):
                return False
        except (FileNotFoundError, NotADirectoryError):
            return False
    return True


def _publish(
    review: ModernResultReview, parent: Path, label: str, root: Path,
    files: dict[str, _Source],
) -> Path:
    # Bind the friendly names to the exact release, including QC and exclusions.
    lines = [
        f"Original run: {review.run_directory.name}",
        f"Atlas SHA-256: {review.workflow_manifest_sha256}",
        f"PCA SHA-256: {review.bundle_manifest_sha256}",
        f"Review SHA-256: {review.pca_review_sha256}",
        "", "SHA-256 of each copy", "",
    ]
    if "Atlas/Stopping criteria summary.csv" in files:
        lines[4:4] = [
            "The atlas, reconstructions, QC and PCA describe the final accepted state.",
            "Snapshot paths in the stopping summary refer to the original run output.",
            "Saved intermediate states require separate review.",
        ]
    warning = incomplete_atlas_warning(review)
    if warning:
        lines[:0] = [warning, ""]
    for name, item in sorted(files.items()):
        if (not name or "\\" in name or ":" in name or Path(name).is_absolute()
                or any(part in {"", ".", ".."} for part in name.split("/"))):
            raise ValueError("Invalid result file name.")
        if not isinstance(item, bytes):
            _source(item.path, root)
        lines.append(f"{_size_and_digest(item)[1]}  {name}")
    files = {"Sources.txt": ("\n".join(lines) + "\n").encode(), **files}
    if not _plain(parent, directory=True) or parent.resolve(strict=True) != parent:
        raise ValueError("The Results destination is linked.")
    # Search all matching revisions even if an earlier one was removed.
    occupied = set()
    key = label.casefold()
    for folder in parent.iterdir():
        name = folder.name.casefold()
        if name == key or (
            name.startswith(key + " (") and name.endswith(")")
            and name[len(key) + 2:-1].isdigit()
        ):
            occupied.add(name)
            if _plain(folder, directory=True) and _matches(folder, files):
                return folder
    dest = parent / label
    index = 1
    while dest.name.casefold() in occupied:
        index += 1
        dest = parent / f"{label} ({index})"
    needed = sum(_size_and_digest(item)[0] for item in files.values())
    if shutil.disk_usage(parent).free < needed:
        raise OSError(f"Free up space for {needed / 1e9:.2f} GB of result copies.")
    with tempfile.TemporaryDirectory(prefix=".saving-", dir=parent) as tmp:
        stage = Path(tmp) / "copy"
        for name, item in files.items():
            check_cancelled()
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as target:
                if isinstance(item, bytes):
                    target.write(item)
                else:
                    with _source(item.path, root).open("rb") as source:
                        shutil.copyfileobj(source, target, 1024 * 1024)
        if not _matches(stage, files):
            raise ValueError("A copy differs from its verified source.")
        _check_release(review)
        if parent.resolve(strict=True) != parent or not _plain(parent, directory=True):
            raise ValueError("The Results destination changed.")
        publish_directory_exclusive(stage, dest)
    return dest


def prepare_results_folder(review: ModernResultReview) -> ResultsFolder:
    """A missing or unwritable convenience copy must never block access to the atlas."""
    if (review.engine_route != "deformetrica_reference"
            or review.pca_pending or not review.pca_review_sha256):
        return ResultsFolder()
    try:
        project = project_for_atlas(review.run_directory)
        if project is None:
            return ResultsFolder()
        decisions = _check_release(review)
        manifest = json.loads(review.workflow_manifest_path.read_bytes())
        label = _folder_label(review, manifest)
        files = result_files(review, decisions)
        results = project / "Results"
        results.mkdir(exist_ok=True)
        directory = _publish(review, results, label, review.run_directory, files)
    except Exception as error:
        return ResultsFolder(warning=f"Could not save result copies. {error}")
    try:
        media = default_gallery_directory(review)
        if media is not None:
            gallery = gallery_files(review, media)
            if gallery:
                _publish(review, directory, "Visualizations", media, gallery)
    except Exception as error:
        return ResultsFolder(directory, f"Could not copy the PCA gallery. {error}")
    return ResultsFolder(directory)
