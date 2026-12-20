"""Recover a display-only source for unchanged, automatically located pilot areas."""

import hashlib
import json
from pathlib import Path

from diffeoforge import reference_calibration_study as study
from diffeoforge.desktop.pilot_detected_areas import detected_areas
from diffeoforge.pilot_adaptive_fit import digest


def _subject(snapshot):
    subject, = snapshot.plan.selected_pilot_subjects
    return subject.filename, subject.sha256


def _parent(root, expected, batches):
    """Reuse the read action's verified snapshots. Never cache across user actions."""
    cache = study._LOAD_CONTEXT
    path = root / study.STUDY_MANIFEST
    checksum = root / study.STUDY_DIGEST
    saved = cache.snapshots.get((root, True))
    if saved is not None and cache.manifests.get(root) == expected:
        if (batches.get(root, saved) is not saved or any(
                study._manifest_file_identity(p) != cache.manifest_witnesses.get(p)
                for p in (path, checksum))):
            raise ValueError("The verified area history changed")
        return saved.attachment_comparison, _subject(saved)

    # A standalone review may have loaded only the current study. Read each
    # preceding declaration once, without reloading any fits or geometry.
    raw = path.read_bytes()
    if (hashlib.sha256(raw).hexdigest() != expected
            or checksum.read_text(encoding="utf-8").strip() != expected):
        raise ValueError("The area history manifest changed")
    manifest = json.loads(raw)
    subject, = manifest["inputs"]["subjects"]
    return manifest["attachment_comparison"], (subject["filename"], subject["sha256"])


def automatic_area_origin(snapshot, *, verified_batches=()):
    """Return the originating guided record for presentation on a background worker.

    A new action can retain automatic brushes while changing the search profile.
    Never attach that old strategy to the new trial or infer the origin from the
    brush geometry. Stop at the first unverified or changed link.
    """
    try:
        record = snapshot.attachment_comparison
        info = record["guided"]
        rows = (info.get("feedback") or {}).get("regions")
        if not rows or len(rows) > 3:
            return None
        subject = _subject(snapshot)
        target, source = subject
        marks = digest(rows)
        origin = info["origin"]
        cohort = record["source_manifest_sha256"]
        history = info["history"]
        seen = {snapshot.study_directory}
        batches = {s.study_directory: s for s in verified_batches}
        with study.calibration_verification_scope():
            for index in range(len(history), -1, -1):
                strategy = info["strategy"]
                feedback = info["feedback"]
                contract = (strategy.get("adaptive_fit") or {}).get("contract")
                if (record["source_directory"] != origin
                        or record["source_manifest_sha256"] != cohort
                        or info["origin"] != origin or info["target"] != target
                        or feedback["target"] != target or feedback.get("regions_cleared")
                        or "matched_manual_regions" in strategy
                        or (index < len(history) and digest(feedback["regions"]) != marks)
                        or (contract is not None and contract["marks_sha256"] != marks)):
                    return None
                if "automatic_regions" in strategy:
                    declaration = strategy["automatic_regions"]
                    if ("manual_marks_sha256" not in declaration
                            and declaration.get("trigger") != "manual_areas"
                            and detected_areas(info, target=target, source_sha256=source)):
                        return info
                    return None
                if not index:
                    break
                row = history[index - 1]
                previous = strategy["previous"]
                if (previous["directory"] != row["directory"]
                        or previous["manifest_sha256"] != row["manifest_sha256"]):
                    return None
                root = Path(row["directory"])
                if not root.is_absolute() or root in seen:
                    return None
                seen.add(root)
                record, parent_subject = _parent(root, row["manifest_sha256"], batches)
                info = record["guided"]
                if parent_subject != subject or info["history"] != history[:index - 1]:
                    return None
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError):
        # Optional provenance must not prevent the saved fit from being reviewed.
        return None
    return None
