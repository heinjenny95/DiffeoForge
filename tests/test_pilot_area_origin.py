"""Use the detector's original numbering only for a continuous verified lineage."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_pilot_detected_areas import info as info

from diffeoforge import reference_calibration_study as study
from diffeoforge.desktop.pilot_area_origin import automatic_area_origin
from diffeoforge.pilot_adaptive_fit import digest


def _chain(root, info, change=None):
    history, snapshots = [], []
    for i in range(3):
        directory = root / str(i)
        directory.mkdir()
        guided = deepcopy(info)
        guided.update(origin=str(root), history=list(history))
        record = dict(guided=guided, source_directory=str(root), source_manifest_sha256="d" * 64)
        subject = dict(filename=info["target"], sha256="a" * 64)
        strategy = guided["strategy"]
        if i:
            del strategy["automatic_regions"]
            strategy["previous"] = {k: history[-1][k] for k in ("directory", "manifest_sha256")}
        strategy["adaptive_fit"] = dict(contract=dict(marks_sha256=digest(
            guided["feedback"]["regions"])))
        if change:
            change(i, record, subject)
        snapshot = SimpleNamespace(
            study_directory=directory, attachment_comparison=record,
            plan=SimpleNamespace(selected_pilot_subjects=[SimpleNamespace(**subject)]))
        snapshots.append(snapshot)
        obj = dict(inputs=dict(subjects=[subject]), attachment_comparison=record)
        raw = json.dumps(obj).encode()
        sha = hashlib.sha256(raw).hexdigest()
        (directory / study.STUDY_MANIFEST).write_bytes(raw)
        (directory / study.STUDY_DIGEST).write_text(sha, encoding="utf-8")
        history.append(dict(directory=str(directory), manifest_sha256=sha, outcome="bounded_probe"))
    return snapshots


def test_original_selection_survives_new_actions_without_changing_strategy(tmp_path, info):
    first, _, current = _chain(tmp_path, info)
    original = first.attachment_comparison["guided"]
    before = deepcopy(current.attachment_comparison)
    assert automatic_area_origin(first) == original
    assert automatic_area_origin(current) == original
    assert current.attachment_comparison == before
    assert "automatic_regions" not in before["guided"]["strategy"]


@pytest.mark.parametrize("bad", [
    "manual", "order", "target", "source", "cohort", "clear", "material", "contract",
    "previous", "history", "absent", "stale", "mixed", "unknown",
])
def test_no_inheritance_across_changed_or_unproven_regions(tmp_path, info, bad):
    def change(index, record, subject):
        guided = record["guided"]
        strategy, feedback = guided["strategy"], guided["feedback"]
        if index == 0:
            declaration = strategy["automatic_regions"]
            if bad == "stale":
                declaration["reconstruction_sha256"] = "0" * 64
            elif bad == "mixed":
                declaration["trigger"] = "manual_areas"
            elif bad == "unknown":
                strategy.pop("automatic_regions")
        if index != 1:
            return
        if bad == "manual":
            strategy["matched_manual_regions"] = {"local_residual": True}
        elif bad == "order":
            feedback["regions"].reverse()
        elif bad == "target":
            feedback["target"] = "other.vtk"
        elif bad == "source":
            subject["sha256"] = "f" * 64
        elif bad == "cohort":
            record["source_manifest_sha256"] = "f" * 64
        elif bad == "clear":
            feedback["regions_cleared"] = True
        elif bad == "material":
            feedback["regions"][1]["reconstruction"]["face_ids"] = [42]
        elif bad == "contract":
            strategy["adaptive_fit"]["contract"]["marks_sha256"] = "e" * 64
        elif bad == "previous":
            strategy["previous"]["directory"] = str(tmp_path / "elsewhere")
        elif bad == "history":
            guided["history"] = []
        elif bad == "absent":
            del guided["feedback"]

    *_, current = _chain(tmp_path, info, change)
    assert automatic_area_origin(current) is None


def test_verified_action_reuses_loaded_snapshots_and_expires_on_change(tmp_path, info,
                                                                       monkeypatch):
    first, middle, current = _chain(tmp_path, info)
    original = first.attachment_comparison["guided"]
    manifest = middle.study_directory / study.STUDY_MANIFEST
    altered = manifest.read_bytes() + b" "
    with study.calibration_verification_scope():
        cache = study._LOAD_CONTEXT
        for saved in first, middle:
            root = saved.study_directory
            cache.snapshots[root, True] = saved
            cache.manifests[root] = (root / study.STUDY_DIGEST).read_text()
            for path in (root / study.STUDY_MANIFEST, root / study.STUDY_DIGEST):
                cache.manifest_witnesses[path] = study._manifest_file_identity(path)
        with monkeypatch.context() as patch:
            patch.setattr(Path, "read_bytes", lambda *_: pytest.fail("unnecessary manifest read"))
            assert automatic_area_origin(current, verified_batches=[first, middle]) == original
            assert automatic_area_origin(current) == original
            manifest.write_bytes(altered)
            assert automatic_area_origin(current) is None
    # Replacing both the file and its sidecar cannot change the sealed history.
    (middle.study_directory / study.STUDY_DIGEST).write_text(hashlib.sha256(altered).hexdigest())
    assert automatic_area_origin(current) is None
