"""Persist an explicit input inspection separately from fit feedback and approval."""

from pathlib import Path

from diffeoforge import guided_feedback
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.mesh import sha256_file

_EVENT = "guided_input_review"
_DECISIONS = ("aligned", "needs_correction")
_SCOPES = ("preview", "original")


def _binding(snapshot, identifier, reference):
    """Only the verified original and template shown together can be acknowledged."""
    from diffeoforge.pilot_common_diagnosis import comparison_regions

    info = guided.record(snapshot)
    root = snapshot.study_directory
    owner = next((c for c in snapshot.candidates if c.candidate_id == identifier), None)
    if not info or not owner or owner.status != "completed":
        raise ValueError("Reopen the completed candidate before checking alignment.")
    if not isinstance(reference, dict) or not any(
            row.get("directory") == reference.get("directory")
            and row.get("manifest_sha256") == reference.get("manifest_sha256")
            for row in [*info["history"], dict(
                directory=str(root), manifest_sha256=sha256_file(root / study.STUDY_MANIFEST))]):
        raise ValueError("The inspected fit is outside this pilot's history.")
    parent = guided_feedback.verify_reference(reference)
    if Path(guided.record(parent)["origin"]).resolve() != Path(info["origin"]).resolve():
        raise ValueError("The inspected fit belongs to another pilot.")
    target = reference["target"]
    manifest = study._verify_manifest(parent.study_directory)
    template = manifest["inputs"]["template"]
    subject = next(r for r in manifest["inputs"]["subjects"] if r["filename"] == target)
    marks = comparison_regions(snapshot, parent, reference)
    working = (guided_feedback.region_state(snapshot, identifier, target)
               if info.get("target") == target else None)
    binding = dict(candidate_id=identifier, target=target,
                study_sha256=sha256_file(root / study.STUDY_MANIFEST),
                candidate_binding=study._candidate_review_binding(owner),
                reference_sha256=study._canonical_hash(reference),
                marks_sha256=study._canonical_hash([marks, working]),
                original_sha256=subject["sha256"], template_sha256=template["sha256"])
    if identifier in snapshot.review_journal_hashes:
        binding["review_journal_hash"] = snapshot.review_journal_hashes[identifier]
    return binding


def offer(snapshot, identifier, reference):
    """Capture on the preparation worker, before the inspection is shown."""
    events = study._load_events(snapshot.study_directory)
    if snapshot.event_count != len(events):
        raise ValueError("The pilot changed. Reopen the input check.")
    return dict(reference=reference, binding=_binding(snapshot, identifier, reference),
                previous_head=events[-1]["event_hash"])


def status(snapshot, identifier, reference):
    """Later fit feedback or edits supersede input advice, unlike other input reviews."""
    if not identifier or not isinstance(reference, dict):
        return None
    events = study._load_events(snapshot.study_directory)
    if snapshot.event_count != len(events):
        return None
    for event in reversed(events):
        if event["event"] != _EVENT:
            break
        binding = event.get("binding") or {}
        if (binding.get("candidate_id") != identifier
                or binding.get("reference_sha256") != study._canonical_hash(reference)):
            continue
        if (event.get("decision") in _DECISIONS and event.get("display_scope") in _SCOPES
                and event.get("anatomical_approval_created") is False
                and event.get("optimizer_started") is False
                and binding == _binding(snapshot, identifier, reference)):
            return event["decision"]
        break
    return None


def save(snapshot, identifier, goal):
    """Called under the guided transition lock. Recheck the journal before appending."""
    if (not isinstance(goal, dict) or goal.get("decision") not in _DECISIONS
            or goal.get("display_scope") not in _SCOPES):
        raise ValueError("Inspect the original and template and choose an input decision.")
    root = snapshot.study_directory
    with study.calibration_verification_scope():
        current = study.load_reference_calibration_study(root)
        expected = offer(current, identifier, goal.get("reference"))
    if goal != dict(expected, decision=goal["decision"], display_scope=goal["display_scope"]):
        raise ValueError("The inspected inputs or pilot changed. Reopen the input check.")
    with study._review_writer(root) as series_root:
        records = study._read_review_journal(series_root)
        journal = study._review_heads(records, current.current_stage.stage_id)
        if (study._load_events(root)[-1]["event_hash"] != expected["previous_head"]
                or journal.get(identifier, {}).get("event_hash")
                != expected["binding"].get("review_journal_hash")):
            raise ValueError("The pilot changed. Reopen the input check.")
        study._append_event_unlocked(root, _EVENT, dict(
            binding=expected["binding"], decision=goal["decision"],
            display_scope=goal["display_scope"], anatomical_approval_created=False,
            optimizer_started=False))
    return study.load_reference_calibration_study(root)
