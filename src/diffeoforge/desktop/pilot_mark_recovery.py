"""Recover original-space brush locations for explicit inspection in a successor pilot."""

import json
import re
from pathlib import Path

from diffeoforge.pilot_adaptive_fit import digest
from diffeoforge.pilot_regions import EDIT_VERSION, validate


def saved_locations(study_directory, candidate, subject, source_sha256):
    """Offer only a checked draft. No old reconstruction binding or decision is portable."""
    study = Path(study_directory)
    if (study.parent.name != "calibration" or not study.name.startswith("guided-pilot-")
            or candidate != "guided-varifold" or not re.fullmatch("[0-9a-f]{64}", source_sha256)):
        return []
    project = study.parent.parent
    path = project / ".diffeoforge" / "mark-recovery" / (source_sha256 + ".json")
    try:
        if (not path.is_file() or path.is_symlink() or path.resolve() != path.absolute()
                or path.stat().st_size > 16384):
            return []
        with path.open("rb") as stream:
            raw = stream.read(16385)
        if len(raw) > 16384:
            return []
        draft = json.loads(raw)
        if (not isinstance(draft, dict) or set(draft) != {
                "version", "subject", "source_review_sha256", "regions", "sha256"}
                or draft["version"] != "original-brush-draft-v1" or draft["subject"] != subject
                or not re.fullmatch("[0-9a-f]{64}", draft["source_review_sha256"])):
            return []
        checksum = draft.pop("sha256")
        if checksum != digest(draft):
            return []
        rows = validate({subject: draft["regions"]}, {subject: source_sha256})[subject]
        if any(row["version"] != EDIT_VERSION or row.get("purpose") != "problem"
               or "reconstruction" in row or row["symptom"] in {
                   "position", "gap", "alignment", "topology", "view"} for row in rows):
            return []
        return rows
    except (OSError, ValueError, TypeError, RecursionError, OverflowError, RuntimeError):
        # Recovery is optional. A damaged draft must not disable normal manual editing.
        return []
