"""Identity, immutability and review gates for the pilot-to-atlas handoff."""

import hashlib
import json
import logging
import os
import pickle
import sys
import tempfile
from pathlib import Path
from types import ModuleType, SimpleNamespace
from xml.etree import ElementTree

import numpy as np
import pytest
import yaml
from test_pilot_cohort_handoff import handoff  # noqa: F401
from test_reference_checkpoint_schedule import _adapter
from test_runs import (
    _execute_cap_fixture,
    abandon_prepared_run,
    write_run_config,
    write_tetrahedron,
)

from diffeoforge.config import ConfigurationError, load_config, validate_input_paths
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_handoff import (
    ADAPTER,
    COLD_INDIVIDUAL_METHOD,
    EARLY_CHECK,
    INITIAL_SCREEN_VERSION,
    METHOD,
    PROGRESS,
    REFINEMENT_METHOD,
    REVIEW,
    REVIEW_CHOICE,
    adapter_source,
    choose_direct_joint_start,
    choose_early_review,
    choose_initial_fit_screen,
    configure_preserved_pilot,
    configure_resume,
    direct_joint_start_enabled,
    early_review_enabled,
    initialization,
    is_initial_fit_review,
    record_early_review,
    record_early_review_choice,
    verify_early_check_files,
)
from diffeoforge.reference_checkpoint_schedule import new_run_config, render_adapter
from diffeoforge.reference_pca import read_deformetrica_momenta
from diffeoforge.reference_pca_deformations import _write_momenta
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.runs import (
    prepare_resume_run,
    prepare_run,
    prepare_run_against_plan,
    recover_run,
    verify_prepared_run,
)


def _unbound_pilot(cohort, tmp_path):
    path, inputs, template, controls = cohort
    config = load_config(path)
    root = tmp_path / "bound-seed"
    root.mkdir()
    files = {}
    for role, source in (("template", template), ("control_points", controls)):
        target = root / source.name
        target.write_bytes(source.read_bytes())
        files[role] = {"copy": target.name, "sha256": sha256_file(target)}
    plan = config["project"]["parameter_provenance"]["recommendation"]["calibration_plan"]
    names = [record["filename"] for record in plan["selected_pilot_subjects"]]
    fields = np.arange(len(names) * 6, dtype=float).reshape(len(names), 2, 3) / 128
    _write_momenta(root / "momenta.txt", fields)
    files["momenta"] = {"copy": "momenta.txt", "sha256": sha256_file(root / "momenta.txt")}
    seed = {
        "files": files,
        "subject_labels": names,
        "source_run_directory": "synthetic-source",
        "source_manifest_sha256": "c" * 64,
    }
    return config, path, root, seed, inputs


@pytest.fixture
def preserved(handoff, tmp_path):  # noqa: F811
    config, path, root, seed, inputs = _unbound_pilot(handoff, tmp_path)
    configure_preserved_pilot(config, root=root, seed=seed, config_directory=path.parent)
    return config, path, root, seed, inputs


@pytest.mark.parametrize("change", ["replace", "swap", "coordinate", "row"])
def test_handoff_verifies_original_pilot_before_writing_momenta(handoff, tmp_path, change):  # noqa: F811
    config, path, root, seed, inputs = _unbound_pilot(handoff, tmp_path)
    labels = seed["subject_labels"]
    a, b = [inputs.input_directory / name for name in labels[:2]]
    other = next(p for p in inputs.subjects if p.name not in labels)
    if change == "replace":
        a.write_bytes(other.read_bytes())
    elif change == "swap":
        original = a.read_bytes()
        a.write_bytes(b.read_bytes())
        b.write_bytes(original)
    elif change == "coordinate":
        lines = a.read_text(encoding="utf-8").splitlines()
        point = lines[5].split()
        point[0] = str(float(point[0]) + 1e-8)
        lines[5] = " ".join(point)
        a.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    else:
        labels[0] = other.name
    before = {p: sha256_file(p) for p in (*inputs.subjects, path, *root.iterdir())}
    with pytest.raises(ConfigurationError, match="pilot subject"):
        configure_preserved_pilot(config, root=root, seed=seed, config_directory=path.parent)
    assert not (root / "full-cohort-momenta.txt").exists()
    assert all(sha256_file(p) == digest for p, digest in before.items())


def test_existing_handoff_with_rebound_pilot_hash_cannot_start(preserved, tmp_path, monkeypatch):
    config, path, _, _, inputs = preserved
    plan = initialization(config)
    subject = inputs.subjects[plan["pilot_indices"][0]]
    subject.write_bytes(subject.read_bytes() + b"\n")
    # Older handoffs could record the replacement hash, leaving only the
    # frozen calibration plan as evidence of the original specimen.
    plan["subject_sha256"][subject.name] = sha256_file(subject)
    target = path.with_name("rebound.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="pilot subject"):
        prepare_run(target, run_id="rebound", output_directory=tmp_path / "runs")
    assert not (tmp_path / "runs/rebound").exists()

    # Simulate the old preparation, which bound all copies to the replacement.
    # The independent check at execution still has the protected original plan.
    with monkeypatch.context() as legacy:
        legacy.setattr(
            "diffeoforge.reference_atlas_handoff._verify_pilot_geometry", lambda *_: None
        )
        # A current preparation still rejects the replacement via its GPA receipt.
        with pytest.raises(ConfigurationError, match="aligned mesh no longer matches"):
            prepare_run(target, run_id="gpa", output_directory=tmp_path / "runs")
        # Only the historical fixture predates both independent checks.
        legacy.setattr("diffeoforge.report.validate_preprocessing_inputs", lambda *_: None)
        run = prepare_run(target, run_id="legacy", output_directory=tmp_path / "runs")
    target.unlink()
    with pytest.raises(ConfigurationError, match="pilot subject"):
        verify_prepared_run(run)


def test_pilot_mesh_change_after_preparation_is_rejected(preserved, tmp_path):
    config, path, _, _, _ = preserved
    target = path.with_name("approved.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    run = prepare_run(target, run_id="approved", output_directory=tmp_path / "runs")
    subject = run / "input/subjects" / initialization(config)["pilot_subject_labels"][0]
    subject.write_bytes(subject.read_bytes() + b"\n")
    with pytest.raises(ConfigurationError, match="hash|checksum"):
        verify_prepared_run(run)


def test_exact_pilot_identity_order_preserved_other_rows_zero_and_no_old_bytes_changed(preserved):
    config, path, root, seed, inputs = preserved
    old = {p: p.read_bytes() for p in (path, inputs.template, *inputs.subjects)}
    plan = initialization(config)
    rows = read_deformetrica_momenta(root / "full-cohort-momenta.txt")
    pilot = read_deformetrica_momenta(root / "momenta.txt")
    np.testing.assert_array_equal(rows[plan["pilot_indices"]], pilot)
    assert plan["subject_labels"] == [p.name for p in inputs.subjects]
    other = sorted(set(range(len(rows))) - set(plan["pilot_indices"]))
    np.testing.assert_array_equal(rows[other], 0)
    content = (root / "full-cohort-momenta.txt").read_bytes()
    configure_preserved_pilot(config, root=root, seed=seed, config_directory=path.parent)
    assert (root / "full-cohort-momenta.txt").read_bytes() == content
    target = path.with_name("preserved.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    assert validate_input_paths(load_config(target), target).subjects == inputs.subjects
    run = prepare_run(target, run_id="preserved")
    assert (run / "input/control/initial-momenta.txt").is_file() or (
        list((run / "input").rglob("*momenta*"))
    )
    assert all(p.read_bytes() == data for p, data in old.items())
    compile(
        render_adapter(atlas_source="\n_DF_ATLAS_PLAN = " + repr(plan) + "\n" + ADAPTER),
        "sitecustomize.py",
        "exec",
    )


def test_changed_seed_and_full_cohort_refused_before_run_publication(preserved):
    config, path, root, seed, inputs = preserved
    (root / "momenta.txt").write_bytes(b"broken")
    with pytest.raises(ConfigurationError, match="seed changed"):
        configure_preserved_pilot(config, root=root, seed=seed, config_directory=path.parent)
    inputs.subjects[0].write_bytes(inputs.subjects[0].read_bytes() + b"\n")
    target = path.with_name("preserved.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="geometry changed"):
        prepare_run(target, run_id="changed")
    assert not (target.parent / "runs/changed").exists()


def _saved_preserved_config(preserved):
    config, path, _, _, inputs = preserved
    target = path.with_name("preserved.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    inputs.template.unlink()
    return target, validate_input_paths(config, target)


def test_missing_original_template_still_requires_matching_gpa_record(preserved):
    target, _ = _saved_preserved_config(preserved)
    config = load_config(target)
    declaration = config["preprocessing"]["procrustes"]
    path = target.parent / declaration["evidence_file"]
    evidence = json.loads(path.read_bytes())
    evidence["meshes"][0]["aligned_sha256"] = "0" * 64
    path.write_text(json.dumps(evidence), encoding="utf-8")
    declaration["evidence_sha256"] = sha256_file(path)
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="original aligned template differs"):
        plan_reference_preparation(target, run_id="mismatched")
    with pytest.raises(ConfigurationError, match="original aligned template differs"):
        prepare_run(target, run_id="mismatched")


@pytest.mark.parametrize("role", ("controls", "reordered", "momenta", "template"))
def test_missing_original_preserved_pilot_rejects_replaced_basis(preserved, role, tmp_path):
    target, inputs = _saved_preserved_config(preserved)
    if role == "momenta":
        rows = read_deformetrica_momenta(inputs.initial_momenta)
        rows[0, 0, 0] += 1
        inputs.initial_momenta.unlink()
        _write_momenta(inputs.initial_momenta, rows)
    elif role == "template":
        inputs.template.write_bytes(inputs.template.read_bytes() + b"\n")
    else:
        controls = "1 1 1\n0 0 0\n" if role == "reordered" else "0 0 0\n2 1 1\n"
        inputs.initial_control_points.write_text(controls, encoding="utf-8")
    with pytest.raises(ConfigurationError, match="seed no longer matches|momenta"):
        prepare_run(target, run_id="changed", output_directory=tmp_path / "runs")
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("role", ("initial_control_points", "initial_momenta"))
@pytest.mark.parametrize("when", ("before", "after", "staged"))
def test_preserved_seed_changes_during_copy_leave_no_publication(
    preserved, role, when, monkeypatch, tmp_path,
):
    from diffeoforge import runs

    target, inputs = _saved_preserved_config(preserved)
    source_to_change = getattr(inputs, role)
    copy = runs._copy_and_verify

    def copy_and_change(source, destination, expected_hash):
        if when == "before" and source == inputs.template:
            source_to_change.write_bytes(source_to_change.read_bytes() + b"\n")
        copy(source, destination, expected_hash)
        if when != "before" and source == source_to_change:
            changed = destination if when == "staged" else source
            changed.write_bytes(changed.read_bytes() + b"\n")

    monkeypatch.setattr(runs, "_copy_and_verify", copy_and_change)
    output = tmp_path / "runs"
    with pytest.raises(ConfigurationError, match="hash mismatch|seed|momenta"):
        prepare_run(target, run_id="changed", output_directory=output)
    assert not list(output.iterdir())


def test_missing_original_preserved_pilot_rejects_reordered_pilot_indices(preserved):
    target, _ = _saved_preserved_config(preserved)
    config = load_config(target)
    initialization(config)["pilot_indices"].reverse()
    with pytest.raises(ConfigurationError, match="subject identities changed"):
        validate_input_paths(config, target)


def test_preserved_model_change_after_copy_blocks_publication(preserved, tmp_path, monkeypatch):
    from diffeoforge import runs

    target, _ = _saved_preserved_config(preserved)
    copy = runs.shutil.copy2

    def copy_and_change(source, destination):
        copy(source, destination)
        if source == target:
            config = load_config(target)
            config["model"]["deformation"]["kernel_width"] *= 2
            target.write_text(yaml.safe_dump(config), encoding="utf-8")

    monkeypatch.setattr(runs.shutil, "copy2", copy_and_change)
    output = tmp_path / "runs"
    with pytest.raises(ConfigurationError, match="configuration changed"):
        prepare_run(target, run_id="changed", output_directory=output)
    assert not list(output.iterdir())


@pytest.mark.parametrize("defect", ("controls", "model", "subjects"))
def test_preserved_handoff_verifies_staged_evidence_without_source(preserved, tmp_path, defect):
    target, inputs = _saved_preserved_config(preserved)
    run = prepare_run(target, run_id="prepared", output_directory=tmp_path / "runs")
    for path in (target, inputs.template, inputs.initial_control_points, inputs.initial_momenta):
        path.unlink()
    manifest = verify_prepared_run(run)
    if defect == "controls":
        # Reproduce an older preparation which inventoried the replacement controls.
        record = next(item for item in manifest["protected_artifacts"]
                      if item["path"].startswith("input/control-points/"))
        controls = run / record["path"]
        controls.write_bytes(controls.read_bytes().replace(b"1 1 1", b"2 1 1"))
        record["sha256"] = sha256_file(controls)
    elif defect == "model":
        manifest["effective_config"]["model"]["deformation"]["kernel_width"] *= 2
    else:
        manifest["inputs"][1:] = reversed(manifest["inputs"][1:])
    path = run / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (run / "manifest.sha256").write_text(f"{sha256_file(path)}  manifest.json\n")
    reason = "production numerical adapter" if defect == "model" else "seed|subject identities"
    with pytest.raises(ConfigurationError, match=reason):
        verify_prepared_run(run)


@pytest.fixture
def early(preserved, tmp_path, monkeypatch):
    config, _, _, _, inputs = preserved
    run = tmp_path / "early-run"
    output = run / "output"
    output.mkdir(parents=True)
    (output / "deformetrica-state.p").write_bytes(b"opaque native checkpoint; never unpickled")
    rows = []
    for index in initialization(config)["pilot_indices"]:
        record = {"index": index}
        for phase in ("before", "after"):
            path = output / f"{phase}-{index}.vtk"
            path.write_bytes(inputs.template.read_bytes())
            record[phase] = {"path": path.name, "sha256": sha256_file(path), "index": index}
        rows.append(record)
    receipt = {
        "version": "0.1",
        "pilot_indices": initialization(config)["pilot_indices"],
        "subject_labels": initialization(config)["subject_labels"],
        "iteration": 10,
        "checkpoint_sha256": sha256_file(output / "deformetrica-state.p"),
        "meshes": rows,
        "pilot_momenta_preserved_exactly": True,
    }
    (output / EARLY_CHECK).write_text(json.dumps(receipt), encoding="utf-8")
    monkeypatch.setattr(
        "diffeoforge.result_report.collect_run_report",
        lambda _: SimpleNamespace(
            checks=(SimpleNamespace(status="pass"),),
            manifest={"effective_config": config},
        ),
    )
    return config, run, receipt


def test_missing_incomplete_rejected_or_stale_review_never_resumes(early):
    config, run, receipt = early
    with pytest.raises(ConfigurationError, match="Review.*before resuming"):
        configure_resume(config, run)
    names = initialization(config)["pilot_subject_labels"]
    with pytest.raises(ConfigurationError, match="Inspect all"):
        record_early_review(run, approved=True, inspected_subjects=names[:1])
    record_early_review(run, approved=False, inspected_subjects=names[:1])
    with pytest.raises(ConfigurationError, match="rejected, incomplete or stale"):
        configure_resume(config, run)
    record_early_review(run, approved=True, inspected_subjects=names)
    configure_resume(config, run)
    assert initialization(config)["early_review_approved"] is True
    assert initialization(config)["early_review_binding"]["review_sha256"] == sha256_file(
        run / "analysis" / REVIEW
    )
    (run / "output/deformetrica-state.p").write_bytes(b"other checkpoint")
    with pytest.raises(ConfigurationError, match="checkpoint or subject binding"):
        configure_resume(config, run)


def test_new_handoff_defaults_off_and_linked_opt_in_preserves_source(preserved):
    config, path, _, _, _ = preserved
    assert early_review_enabled(initialization(config)) is False
    assert "initial_fit_screen" not in initialization(config)
    assert "_DF_INITIAL_SCREEN_VERSION =" not in adapter_source(new_run_config(config))
    target = path.with_name("optional.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    original = target.read_bytes()
    chosen = choose_early_review(target, enabled=True)
    assert early_review_enabled(initialization(load_config(chosen))) is True
    assert target.read_bytes() == original
    assert choose_early_review(target, enabled=True) == chosen
    legacy = dict(initialization(config))
    legacy.pop("early_review_enabled")
    assert early_review_enabled(legacy) is True
    with pytest.raises(ConfigurationError, match="boolean"):
        choose_early_review(target, enabled=0)


def test_starting_fit_review_opt_in_and_legacy_opt_out_are_linked(preserved):
    config, path, _, _, _ = preserved
    target = path.with_name("saved-pilot.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    original = target.read_bytes()
    assert choose_initial_fit_screen(target, enabled=False) == target
    linked = choose_initial_fit_screen(target, enabled=True)
    assert linked != target and target.read_bytes() == original
    opted_in = load_config(linked)
    assert initialization(opted_in)["initial_fit_screen"] == INITIAL_SCREEN_VERSION
    assert "_DF_INITIAL_SCREEN_VERSION =" in adapter_source(new_run_config(opted_in))
    assert choose_initial_fit_screen(linked, enabled=True) == linked
    screened = linked.read_bytes()
    off = choose_initial_fit_screen(linked, enabled=False)
    assert off != linked and linked.read_bytes() == screened
    assert load_config(off) == config
    assert choose_initial_fit_screen(linked, enabled=False) == off
    with pytest.raises(ConfigurationError, match="boolean"):
        choose_initial_fit_screen(target, enabled=1)


def test_fresh_handoff_cannot_skip_a_planned_check_via_old_review_bindings(preserved):
    config, path, _, _, _ = preserved
    plan = initialization(config)
    plan["initial_fit_screen"] = INITIAL_SCREEN_VERSION
    hashes = {"check_sha256": "0" * 64, "checkpoint_sha256": "0" * 64}
    for key, extra in (
        ("initial_fit_screen_binding", {}),
        ("early_review_binding", {"review_sha256": "0" * 64}),
        ("early_review_choice_binding", {"choice_sha256": "0" * 64}),
    ):
        plan[key] = {**hashes, **extra}
        edited = path.with_name(f"{key}.yaml")
        edited.write_text(yaml.safe_dump(config), encoding="utf-8")
        with pytest.raises(ConfigurationError, match="resume-only phase or review state"):
            prepare_run(edited, run_id="stale-reviews")
        del plan[key]


def test_linked_choice_uses_short_path_and_can_retry_a_failed_write(preserved, monkeypatch):
    from diffeoforge import atomic_io

    config, path, _, _, _ = preserved
    # Legal source name after several review changes, no room for one more suffix.
    source = path.with_name("a" * 244 + ".yaml")
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    before = {p.name for p in source.parent.iterdir()}

    def interrupted(destination, *_args, **_kwargs):
        destination.write_text("partial", encoding="utf-8")
        raise OSError("Full disk")

    with monkeypatch.context() as patch:
        patch.setattr(atomic_io, "write_text_safely", interrupted)
        with pytest.raises(OSError, match="Full disk"):
            choose_early_review(source, enabled=True)
    assert before == {p.name for p in source.parent.iterdir()}
    linked = choose_early_review(source, enabled=True)
    assert len(linked.name) < 100 and linked.parent == source.parent
    assert choose_early_review(source, enabled=True) == linked
    assert early_review_enabled(initialization(load_config(linked)))
    assert not early_review_enabled(initialization(load_config(source)))
    linked.write_text("Other file", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="Existing linked atlas"):
        choose_early_review(source, enabled=True)
    assert linked.read_text(encoding="utf-8") == "Other file"


def _historical_runtime(config):
    """Recreate a pre-profile project for the opaque checkpoint fixtures."""
    config["runtime"].pop("production_profile", None)
    config["runtime"]["precision"] = "float32"


@pytest.fixture
def completed_joint_pilot(tmp_path, monkeypatch, request):
    from test_pilot_completion import _approve_preview, _checked

    from diffeoforge import reference_adaptive_calibration as adaptive
    from diffeoforge.reference_pilot_completion import finish

    if getattr(request, "param", None) == "historical":
        # Older handoffs used an opaque checkpoint without the GA extension
        # and without a mandatory atlas stop report. Build one from its origin.
        import test_reference_calibration_study as harness

        fresh = harness._project

        def historical_project(root):
            path = fresh(root)
            config = load_config(path)
            _historical_runtime(config)
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
            return path

        monkeypatch.setattr(harness, "_project", historical_project)

    _, checked, _, identifier = _checked(tmp_path, monkeypatch, capped=True)
    _approve_preview(checked, identifier)
    bind = adaptive.bind_learned_seed
    source = {}

    def bind_fields(snapshot, center_id, destination):
        seed = bind(snapshot, center_id, destination)
        record = seed["files"]["momenta"]
        path = destination / record["copy"]
        fields = read_deformetrica_momenta(path)
        fields[:] = np.arange(fields.size).reshape(fields.shape) / 128
        path.unlink()
        _write_momenta(path, fields)
        record["sha256"] = sha256_file(path)
        source[seed["source_run_directory"]] = SimpleNamespace(
            source_hashes={"manifest.json": seed["source_manifest_sha256"]},
            momenta_record={"sha256": record["sha256"]},
            control_points_record={"sha256": seed["files"]["control_points"]["sha256"]},
            subject_labels=tuple(seed["subject_labels"]),
            momenta=fields,
            run_report=SimpleNamespace(inventory=({
                "path": "DeterministicAtlas__EstimatedParameters__Template_surface.vtk",
                "sha256": seed["files"]["template"]["sha256"],
            },)),
        )
        return seed

    # Only the synthetic pilot runner lacks a native inventory. Preserve the real
    # review ledger and exercise ordinary atlas preparation and sealed execution below.
    monkeypatch.setattr(adaptive, "bind_learned_seed", bind_fields)
    monkeypatch.setattr("diffeoforge.reference_pca.load_reference_momenta", source.__getitem__)
    completed, _ = finish(checked.study_directory, identifier)
    return completed


def test_direct_handoff_reads_earlier_implicit_gradient_without_reinterpreting_it(
    completed_joint_pilot, monkeypatch,
):
    from diffeoforge import reference_atlas_stop as rules
    from diffeoforge.reference_atlas_handoff import (
        _write_linked_atlas_config,
        verify_prepared_direct_joint_start,
    )

    source = completed_joint_pilot.final_config_path
    config = load_config(source)
    del config["project"]["atlas_stop"]
    old = _write_linked_atlas_config(config, source.with_name("implicit.yaml"))
    direct = choose_direct_joint_start(old, enabled=True)
    with monkeypatch.context() as patch:
        patch.setattr(rules, "DEFAULT_JOINT_MODE", rules.GRADIENT_CONVERGENCE)
        run = prepare_run(direct, run_id="implicit-gradient")
    saved = verify_prepared_run(run)
    assert saved["effective_config"]["project"]["atlas_stop"] == rules.independent_policy(
        rules.GRADIENT_CONVERGENCE
    )
    saved["effective_config"]["project"]["atlas_stop"]["tolerance"] = 1e-3
    with pytest.raises(ConfigurationError, match="saved handoff"):
        verify_prepared_direct_joint_start(run, saved)


def test_large_joint_handoff_seals_blocks_without_mutating_the_pilot(
    completed_joint_pilot, monkeypatch,
):
    from diffeoforge import reference_surface_blocks as blocks

    source = completed_joint_pilot.final_config_path
    before = source.read_bytes()
    direct = choose_direct_joint_start(source, enabled=True)
    monkeypatch.setattr(blocks, "TORCH_TILE", 2)
    monkeypatch.setattr(blocks, "KEOPS_TILE", 2)
    plan = plan_reference_preparation(direct, run_id="blocked")
    run = prepare_run_against_plan(direct, plan)
    active = verify_prepared_run(run)["effective_config"]
    assert active["runtime"]["surface_reduction"] == blocks.PROFILE
    assert initialization(active) == initialization(load_config(direct))
    assert source.read_bytes() == before


@pytest.mark.parametrize("completed_joint_pilot", ["historical", "production"], indirect=True)
def test_direct_joint_handoff_preserves_pilot_and_prepares_native_run(
    completed_joint_pilot, monkeypatch
):
    source = completed_joint_pilot.final_config_path
    before = {p: p.read_bytes() for p in completed_joint_pilot.study_directory.rglob("*")
              if p.is_file()}
    assert choose_direct_joint_start(source, enabled=False) == source
    direct = choose_direct_joint_start(source, enabled=True)
    assert direct != source
    assert all(p.read_bytes() == data for p, data in before.items())
    assert choose_direct_joint_start(source, enabled=True) == direct
    assert choose_direct_joint_start(direct, enabled=True) == direct
    assert choose_direct_joint_start(direct, enabled=False) == source

    config = load_config(direct)
    plan = initialization(config)
    assert direct_joint_start_enabled(plan) and not early_review_enabled(plan)
    assert not direct_joint_start_enabled(initialization(load_config(source)))
    assert adapter_source(new_run_config(config)) == ""
    for choice in (choose_early_review, choose_initial_fit_screen):
        assert choice(direct, enabled=False) == direct
        with pytest.raises(ConfigurationError, match="unavailable"):
            choice(direct, enabled=True)

    serial = prepare_run(source, run_id="serial-pilot-handoff")
    preparation = plan_reference_preparation(direct, run_id="direct-pilot-handoff")
    run = prepare_run_against_plan(direct, preparation)
    manifest = verify_prepared_run(run)
    assert initialization(manifest["effective_config"]) == plan
    for name in ("model.xml", "data_set.xml", "optimization_parameters.xml"):
        assert (run / "engine" / name).read_bytes() == (serial / "engine" / name).read_bytes()
    for directory in ("template", "control-points", "momenta"):
        assert [p.read_bytes() for p in (run / "input" / directory).iterdir()] == [
            p.read_bytes() for p in (serial / "input" / directory).iterdir()
        ]
    native = (run / "engine/sitecustomize.py").read_text(encoding="utf-8")
    assert "_df_atlas_update" not in native
    assert "_df_flow" in native  # Compact native checkpoint/final export remains present.
    compile(native, "sitecustomize.py", "exec")
    # Also restore an interrupted direct-joint run via normal stopped-worker recovery.
    interrupted = prepare_run(direct, run_id="direct-interrupted")
    abandon_prepared_run(interrupted, checkpoint=b"opaque interrupted state")
    recover_run(interrupted, reason="Synthetic interruption", confirm_process_stopped=True)
    if "production_profile" in config["runtime"]:
        from diffeoforge.reference_atlas_stop import MORPHOSPACE_STABILITY, independent_policy

        automatic = independent_policy(MORPHOSPACE_STABILITY)
        assert automatic["unlimited_iterations"] is True
        assert load_config(source)["project"]["atlas_stop"] == automatic
        assert config["project"]["atlas_stop"] == automatic
        assert manifest["effective_config"]["project"]["atlas_stop"] == automatic
        assert verify_prepared_run(serial)["effective_config"]["project"]["atlas_stop"] == automatic
        with pytest.raises(ConfigurationError, match="Missing production gradient"):
            prepare_resume_run(interrupted, run_id="direct-resume")
        assert all(p.read_bytes() == data for p, data in before.items())
        return
    resumed = prepare_resume_run(interrupted, run_id="direct-resume")
    assert initialization(verify_prepared_run(resumed)["effective_config"]) == plan
    assert "_df_atlas_update" not in (resumed / "engine/sitecustomize.py").read_text()

    # A prepared run and its capped successor are self-contained even after archiving the
    # project-level source. Check the copied binding through ordinary prepare/execute/resume.
    original = before[source]
    source.unlink()
    try:
        assert verify_prepared_run(run) == manifest
        _execute_cap_fixture(run, monkeypatch)
        successor = prepare_resume_run(run, run_id="direct-plus-300", additional_iterations=300)
        extended = verify_prepared_run(successor)
        assert initialization(extended["effective_config"]) == plan
        assert extended["effective_config"]["optimization"]["max_iterations"] == (
            config["optimization"]["max_iterations"] + 300
        )
        assert "_df_atlas_update" not in (successor / "engine/sitecustomize.py").read_text()
    finally:
        source.write_bytes(original)
    assert all(p.read_bytes() == data for p, data in before.items())


def test_serial_pilot_rejects_rebound_fields_and_model_drift(completed_joint_pilot):
    """Local model/field hashes alone cannot establish the selected joint basis."""
    source = completed_joint_pilot.final_config_path
    before = source.read_bytes()
    approved = load_config(source)
    original = validate_input_paths(approved, source)
    pilot = initialization(approved)["pilot_indices"]
    fields = read_deformetrica_momenta(original.initial_momenta)
    other = sorted(set(range(len(fields))) - set(pilot))
    assert len(pilot) >= 2 and other and not fields[other].any()

    # Both legitimate starting-fit options stay available.
    linked = choose_early_review(choose_initial_fit_screen(source, enabled=True), enabled=True)
    assert validate_input_paths(load_config(linked), linked) == original
    for mode in ("width", "method", "noise", "resolution", "freeze", "swapped", "nonpilot"):
        changed = load_config(linked)
        model = changed["model"]
        if mode == "width":
            model["deformation"]["kernel_width"] *= 2
        elif mode == "method":
            model["attachment"]["type"] = (
                "current" if model["attachment"]["type"] == "varifold" else "varifold"
            )
        elif mode == "noise":
            model["noise_std"] *= 2
        elif mode == "resolution":
            model["deformation"]["timepoints"] += 1
        elif mode == "freeze":
            changed["optimization"]["freeze_template"] = True
        else:
            values = fields.copy()
            if mode == "swapped":
                values[pilot] = values[pilot[::-1]]
            else:
                values[other] = 1
            alternative = source.with_name(f"{mode}.txt")
            _write_momenta(alternative, values)
            model["deformation"]["initial_momenta"] = alternative.name
            initialization(changed)["initial_momenta_sha256"] = sha256_file(alternative)
        path = source.with_name(f"edited-{mode}.yaml")
        path.write_text(yaml.safe_dump(changed), encoding="utf-8")
        with pytest.raises(ConfigurationError, match="differ from the saved pilot handoff"):
            prepare_run(path, run_id=f"changed-{mode}")
    assert before == source.read_bytes()


def test_direct_joint_rejects_edited_link_or_missing_recorded_review(completed_joint_pilot):
    from diffeoforge import reference_calibration_study as study

    source = completed_joint_pilot.final_config_path
    direct = choose_direct_joint_start(source, enabled=True)
    edited = load_config(direct)
    edited["optimization"]["max_iterations"] += 1
    edited_path = direct.with_name("direct-with-edited-budget.yaml")
    edited_path.write_text(yaml.safe_dump(edited), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="differs from its saved pilot"):
        prepare_run(edited_path, run_id="changed-direct")

    root, _ = study._search_extension_series(completed_joint_pilot.study_directory)
    journal = root / "visual-reviews.json"
    saved = journal.read_bytes()
    journal.unlink()
    try:
        with pytest.raises(ConfigurationError, match="Review"):
            validate_input_paths(load_config(direct), direct)
    finally:
        journal.write_bytes(saved)


@pytest.mark.parametrize("direct", [False, True])
@pytest.mark.parametrize(("completed_joint_pilot", "mode", "unlimited"), [
    ("historical", "diffeoforge_tolerance", False),
    ("historical", "deformetrica_tolerance", False),
    ("historical", "optimizer_convergence", False),
    ("production", "deformetrica_convergence", False),
    ("production", "deformetrica_convergence", True),
    ("production", "gradient_convergence", False),
    ("production", "gradient_convergence", True),
    ("production", "morphospace_stability", False),
    ("production", "morphospace_stability", True),
    ("production", "iteration_target", False),
], indirect=["completed_joint_pilot"])
def test_atlas_stop_is_independent_of_approved_pilot_initialization(
    completed_joint_pilot, direct, mode, unlimited,
):
    from diffeoforge.reference_atlas_stop import (
        NATIVE_PRESETS,
        atlas_iteration_limit,
        choose_atlas_stop,
        independent_policy,
        stop_policy,
    )

    source = completed_joint_pilot.final_config_path
    initializer = choose_direct_joint_start(source, enabled=direct)
    previous = initializer.read_bytes()
    selected = choose_atlas_stop(initializer, mode, unlimited_iterations=unlimited)
    assert initializer.read_bytes() == previous
    assert choose_atlas_stop(selected, mode, unlimited_iterations=unlimited) == selected
    run = prepare_run(selected, run_id=f"stop-{mode}")
    reopened = verify_prepared_run(run)["effective_config"]
    original = load_config(initializer)["optimization"]["convergence_tolerance"]
    chosen = NATIVE_PRESETS.get(mode, original)
    rule = "optimizer_convergence" if mode in NATIVE_PRESETS else mode
    factory = independent_policy if "production_profile" in reopened["runtime"] else stop_policy
    expected = factory(rule, unlimited_iterations=unlimited)
    if chosen != original:
        expected["project_convergence_tolerance"] = original
    assert reopened["project"]["atlas_stop"] == expected
    assert reopened["optimization"]["convergence_tolerance"] == chosen
    xml = ElementTree.parse(run / "engine/optimization_parameters.xml")
    assert float(xml.findtext("convergence-tolerance")) == chosen
    stored_budget = load_config(initializer)["optimization"]["max_iterations"]
    assert reopened["optimization"]["max_iterations"] == stored_budget
    assert atlas_iteration_limit(reopened) == (None if unlimited else stored_budget)
    assert direct_joint_start_enabled(initialization(reopened)) is direct
    assert initialization(reopened) == initialization(load_config(initializer))
    native = (run / "engine/sitecustomize.py").read_text(encoding="utf-8")
    assert "_df_ms_install_update(" in native
    assert ("def _df_atlas_update(" in native) is not direct
    if not direct and chosen != original:
        assert f"convergence_tolerance={original!r}," in native
    compile(native, "sitecustomize.py", "exec")


def test_joint_tolerance_presets_round_trip_to_custom_project_value(tmp_path):
    from diffeoforge.reference_atlas_stop import (
        DEFORMETRICA_TOLERANCE,
        DIFFEOFORGE_TOLERANCE,
        MORPHOSPACE_STABILITY,
        OPTIMIZER_CONVERGENCE,
        atlas_stop_choice,
        choose_atlas_stop,
    )

    source = write_run_config(tmp_path)
    config = load_config(source)
    config["optimization"]["convergence_tolerance"] = 3e-5
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    before = source.read_bytes()
    custom = choose_atlas_stop(source, OPTIMIZER_CONVERGENCE)
    strict = choose_atlas_stop(custom, DIFFEOFORGE_TOLERANCE)
    standard = choose_atlas_stop(strict, DEFORMETRICA_TOLERANCE)
    quality = choose_atlas_stop(standard, MORPHOSPACE_STABILITY, unlimited_iterations=False)
    for path, choice, tolerance in (
        (custom, OPTIMIZER_CONVERGENCE, 3e-5), (strict, DIFFEOFORGE_TOLERANCE, 1e-6),
        (standard, DEFORMETRICA_TOLERANCE, 1e-4), (quality, MORPHOSPACE_STABILITY, 3e-5),
    ):
        saved = load_config(path)
        assert atlas_stop_choice(saved) == choice
        assert saved["optimization"]["convergence_tolerance"] == tolerance
        assert choose_atlas_stop(path, choice) == path
    assert choose_atlas_stop(quality, OPTIMIZER_CONVERGENCE) == custom
    assert choose_atlas_stop(standard, DIFFEOFORGE_TOLERANCE) == strict
    assert source.read_bytes() == before


def test_new_stability_selection_defaults_to_unlimited_and_preserves_a_saved_cap(tmp_path):
    from diffeoforge.config import validate_schema
    from diffeoforge.reference_atlas_stop import choose_atlas_stop, stop_policy

    source = write_run_config(tmp_path)
    original = source.read_bytes()
    automatic = choose_atlas_stop(source, "morphospace_stability")
    capped = choose_atlas_stop(automatic, "morphospace_stability", unlimited_iterations=False)
    unlimited = choose_atlas_stop(capped, "morphospace_stability", unlimited_iterations=True)
    assert unlimited != capped and source.read_bytes() == original
    assert unlimited == automatic
    assert choose_atlas_stop(unlimited, "morphospace_stability") == unlimited
    assert choose_atlas_stop(capped, "morphospace_stability") == capped
    with pytest.raises(ConfigurationError, match="Only automatic"):
        stop_policy("optimizer_convergence", unlimited_iterations=True)
    config = load_config(unlimited)
    config["project"]["atlas_stop"]["mode"] = "optimizer_convergence"
    with pytest.raises(ConfigurationError, match="project.atlas_stop.mode"):
        validate_schema(config)


def _flagged_starting_fit(output, plan, mesh_bytes):
    indices = sorted(set(range(len(plan["subject_labels"]))) - set(plan["pilot_indices"]))
    flagged = indices[0]
    fit = output / "initial-fit-review" / f"fit-{flagged:04d}.vtk"
    fit.parent.mkdir()
    fit.write_bytes(mesh_bytes)
    value = {
        "version": INITIAL_SCREEN_VERSION,
        "phase": "initialization",
        "pilot_indices": [flagged],
        "subject_labels": plan["subject_labels"],
        "iteration": 0,
        "checkpoint_sha256": sha256_file(output / "deformetrica-state.p"),
        "screened": [{"index": index, "distance_threshold": .1,
                      "priority": 2 * .05**.5 if index == flagged else 0.,
                      "patches": [{"direction": "missing_surface", "peak_point": [1, 2, 3],
                                   "peak_distance": .2, "area_fraction": .05}]
                      if index == flagged else []} for index in indices],
        "meshes": [{"index": flagged, "after": {"index": flagged,
                    "path": fit.relative_to(output).as_posix(), "sha256": sha256_file(fit)}}],
    }
    (output / EARLY_CHECK).write_text(json.dumps(value), encoding="utf-8")
    return flagged, fit


def test_flagged_initial_fit_requires_its_own_review_and_keeps_pilot_gate(early):
    config, run, old = early
    output = run / "output"
    plan = initialization(config)
    plan["initial_fit_screen"] = INITIAL_SCREEN_VERSION
    plan["early_review_enabled"] = True
    (output / "atlas-initialized-state.p").write_bytes(
        (output / "deformetrica-state.p").read_bytes()
    )
    flagged, fit = _flagged_starting_fit(
        output, plan, (output / old["meshes"][0]["after"]["path"]).read_bytes(),
    )
    assert is_initial_fit_review(run)
    with pytest.raises(ConfigurationError, match="Review the flagged"):
        configure_resume(config, run)
    with pytest.raises(ConfigurationError, match="require a recorded visual review"):
        record_early_review_choice(run, enabled=False)
    label = plan["subject_labels"][flagged]
    record_early_review(run, approved=True, inspected_subjects=[label])
    configure_resume(config, run)
    assert plan["initial_fit_screen_binding"]["review_sha256"] == sha256_file(
        run / "analysis" / REVIEW
    )
    assert not plan["early_review_approved"] and plan["early_review_enabled"]
    fit.write_bytes(fit.read_bytes() + b"\n")
    with pytest.raises(ConfigurationError, match="mesh changed"):
        configure_resume(config, run)


def test_optional_review_choice_is_bound_and_never_anatomical_approval(early):
    config, run, _ = early
    original = {p: p.read_bytes() for p in (run / "output").iterdir()}
    record_early_review_choice(run, enabled=False)
    configure_resume(config, run)
    plan = initialization(config)
    assert plan["early_review_enabled"] is False
    assert plan["early_review_approved"] is False
    assert plan["completed_initialization_indices"] == list(range(len(plan["subject_labels"])))
    assert not (run / "analysis" / REVIEW).exists()
    assert all(p.read_bytes() == data for p, data in original.items())
    choice_path = run / "analysis" / REVIEW_CHOICE
    choice = json.loads(choice_path.read_text())
    choice["checkpoint_sha256"] = "a" * 64
    choice_path.write_text(json.dumps(choice), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="invalid or stale"):
        configure_resume(config, run)


def test_explicit_anatomical_rejection_cannot_be_bypassed_by_optional_choice(early):
    config, run, _ = early
    record_early_review(run, approved=False, inspected_subjects=[])
    before = (run / "analysis" / REVIEW).read_bytes()
    with pytest.raises(ConfigurationError, match="rejected"):
        record_early_review_choice(run, enabled=False)
    assert (run / "analysis" / REVIEW).read_bytes() == before
    with pytest.raises(ConfigurationError, match="rejected, incomplete or stale"):
        configure_resume(config, run)


def test_initializer_resume_restores_completed_indices_only_on_exact_checkpoint(
    preserved, tmp_path
):
    config, _, _, _, _ = preserved
    run = tmp_path / "interrupted-initializer"
    (run / "output").mkdir(parents=True)
    checkpoint = run / "output/deformetrica-state.p"
    checkpoint.write_bytes(b"checkpoint")
    progress = {
        "version": "0.1",
        "subject_labels": initialization(config)["subject_labels"],
        "completed_indices": [0, 1],
        "checkpoint_sha256": sha256_file(checkpoint),
    }
    (run / "output" / PROGRESS).write_text(json.dumps(progress), encoding="utf-8")
    configure_resume(config, run)
    assert initialization(config)["completed_initialization_indices"] == [0, 1]
    assert not initialization(config)["early_review_approved"]
    checkpoint.write_bytes(b"changed")
    with pytest.raises(ConfigurationError, match="not bound"):
        configure_resume(config, run)


def test_changed_early_mesh_blocks_review_and_legacy_configs_keep_their_meaning(early):
    config, run, receipt = early
    path = run / "output" / receipt["meshes"][0]["after"]["path"]
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ConfigurationError, match="mesh changed"):
        verify_early_check_files(run, config)
    legacy = {"output": {}}
    assert initialization(new_run_config(legacy)) is None
    configure_resume(legacy, Path("unused"))
    assert legacy == {"output": {}}


@pytest.mark.parametrize("mode", ["compact_final_export", "compact_convergence_export"])
def test_saved_atlas_refinement_rejects_moving_basis_before_preparation(preserved, mode):
    config, path, _, _, _ = preserved
    initialization(config)["method"] = REFINEMENT_METHOD
    initialization(config)["source_momenta_sha256"] = "d" * 64
    config["optimization"].update(freeze_template=True, freeze_control_points=True)
    config["output"]["checkpoint_mode"] = mode
    target = path.with_name("refinement.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    run = prepare_run(target, run_id="fixed-refinement")
    assert REFINEMENT_METHOD in (run / "engine/sitecustomize.py").read_text()
    for setting in ("freeze_template", "freeze_control_points"):
        config["optimization"][setting] = False
        with pytest.raises(ConfigurationError, match="frozen template and controls"):
            adapter_source(new_run_config(config))
        config["optimization"][setting] = True


@pytest.mark.parametrize("mode", ["compact_final_export", "compact_convergence_export"])
def test_saved_atlas_refinement_keeps_checkpoint_bound_review_gate(early, mode):
    config, run, _ = early
    config["output"]["checkpoint_mode"] = mode
    initialization(config)["method"] = REFINEMENT_METHOD
    with pytest.raises(ConfigurationError, match="Review.*before resuming"):
        configure_resume(config, run)
    record_early_review(
        run, approved=True, inspected_subjects=initialization(config)["pilot_subject_labels"]
    )
    configure_resume(config, run)
    assert initialization(config)["early_review_approved"] is True


@pytest.mark.parametrize("method", [METHOD, REFINEMENT_METHOD])
@pytest.mark.parametrize("decision", ["approve", "skip_optional"])
def test_preserved_atlas_capped_resume_accepts_convergence_export_mode(
    preserved, monkeypatch, method, decision
):
    config, path, _, _, _ = preserved
    # Historical v0.1 review evidence and an opaque pre-extension checkpoint.
    _historical_runtime(config)
    plan = initialization(config)
    plan["method"] = method
    if method == REFINEMENT_METHOD:
        plan["source_momenta_sha256"] = "d" * 64
    config["optimization"].update(
        max_iterations=10, freeze_template=True, freeze_control_points=True
    )
    target = path.with_name("reviewed-atlas.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    early_run = prepare_run(target, run_id="early-atlas")
    output_files = {}
    rows = []
    mesh_bytes = write_tetrahedron(path.with_name("early-shape.vtk")).read_bytes()
    for index in plan["pilot_indices"]:
        row = {"index": index}
        for phase in ("before", "after"):
            name = f"{phase}-{index}.vtk"
            output_files[f"output/{name}"] = mesh_bytes
            row[phase] = {
                "index": index, "path": name, "sha256": hashlib.sha256(mesh_bytes).hexdigest(),
            }
        rows.append(row)
    output_files[f"output/{EARLY_CHECK}"] = json.dumps({
        "version": "0.1", "iteration": 10, "pilot_indices": plan["pilot_indices"],
        "subject_labels": plan["subject_labels"], "pilot_momenta_preserved_exactly": True,
        "checkpoint_sha256": hashlib.sha256(b"opaque-native-state").hexdigest(), "meshes": rows,
    }).encode("utf-8")
    _execute_cap_fixture(early_run, monkeypatch, output_files=output_files)
    if decision == "approve":
        record_early_review(
            early_run, approved=True, inspected_subjects=plan["pilot_subject_labels"]
        )
    else:
        record_early_review_choice(early_run, enabled=False)
    source = prepare_resume_run(
        early_run, run_id="capped-reviewed-atlas", additional_iterations=300
    )
    _execute_cap_fixture(source, monkeypatch)
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    successor = prepare_resume_run(
        source, run_id="convergence-reviewed-atlas", additional_iterations=300,
        checkpoint_mode="compact_convergence_export",
    )
    effective = verify_prepared_run(successor)["effective_config"]
    assert initialization(effective)["method"] == method
    assert initialization(effective)["early_review_approved"] is (decision == "approve")
    if decision == "skip_optional":
        assert initialization(effective)["early_review_enabled"] is False
        assert (successor / "resume" / REVIEW_CHOICE).is_file()
    assert effective["optimization"]["max_iterations"] == 610
    adapter = (successor / "engine/sitecustomize.py").read_text()
    assert "_df_export_on_convergence = True" in adapter
    assert "_df_ga.update = _df_atlas_update" in adapter
    compile(adapter, "sitecustomize.py", "exec")
    _execute_cap_fixture(successor, monkeypatch)
    following = prepare_resume_run(successor, run_id="following-atlas", additional_iterations=300)
    assert verify_prepared_run(following)["effective_config"]["output"]["checkpoint_mode"] == (
        "compact_convergence_export"
    )
    retained = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    assert retained == before


def test_preserved_pilot_policy_guard_accepts_only_compact_schedules(preserved):
    config, path, root, seed, _ = preserved
    config["output"]["checkpoint_mode"] = "compact_convergence_export"
    configure_preserved_pilot(config, root=root, seed=seed, config_directory=path.parent)
    assert adapter_source(config)
    config["output"]["checkpoint_mode"] = "native_full_outputs"
    with pytest.raises(ConfigurationError, match="compact checkpoints"):
        configure_preserved_pilot(config, root=root, seed=seed, config_directory=path.parent)
    with pytest.raises(ConfigurationError, match="compact checkpoints"):
        adapter_source(config)


@pytest.mark.parametrize("stop,flows", [
    (None, 0),
    ("Tolerance threshold met. Stopping the optimization process.", 2),
])
def test_reviewed_atlas_adapter_composition_keeps_convergence_export_gate(
    preserved, monkeypatch, tmp_path, stop, flows
):
    config, _, _, _, _ = preserved
    initialization(config).update(method=REFINEMENT_METHOD, early_review_approved=True)
    config["optimization"].update(freeze_template=True, freeze_control_points=True)
    config["output"]["checkpoint_mode"] = "compact_convergence_export"
    support = ModuleType("deformetrica.support")
    support.utilities = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "deformetrica.support", support)
    estimator = _adapter(
        monkeypatch, tmp_path, convergence_only=True, stop=stop,
        atlas_source=adapter_source(config),
    )[0]()
    estimator.update()
    assert estimator.statistical_model.exponential.flows == 0
    estimator.write()
    assert estimator.statistical_model.exponential.flows == flows
    assert pickle.loads(Path(estimator.state_file).read_bytes())[0] == 3


@pytest.mark.parametrize("already_initialized", [False, True])
def test_disabled_early_check_runs_native_optimizer_without_review_exports(
    preserved, monkeypatch, tmp_path, already_initialized
):
    config, _, _, _, _ = preserved
    plan = initialization(config)
    plan.update(subject_labels=["a", "b"], pilot_indices=[0, 1],
                completed_initialization_indices=[0, 1] if already_initialized else [],
                early_review_enabled=False, early_review_approved=False)
    support = ModuleType("deformetrica.support")
    support.utilities = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "deformetrica.support", support)
    gradient = _adapter(
        monkeypatch, tmp_path, atlas_source=adapter_source(new_run_config(config))
    )[0]
    estimator = gradient()
    estimator.output_dir = str(tmp_path)
    estimator.callback = None
    estimator._get_parameters = lambda: estimator.current_parameters
    momenta = np.arange(12, dtype=float).reshape(2, 2, 3)
    estimator.statistical_model.get_momenta = lambda: momenta
    estimator.update()
    assert estimator.current_iteration == 3
    assert not (tmp_path / EARLY_CHECK).exists()
    assert not (tmp_path / "early-atlas-before").exists()
    assert not (tmp_path / "early-atlas-after").exists()
    np.testing.assert_array_equal(momenta, np.arange(12).reshape(2, 2, 3))
    assert estimator.statistical_model.exponential.flows == 0
    estimator.write()
    assert estimator.statistical_model.exponential.flows == 2


def test_default_off_joint_checkpoint_resumes_after_completed_initialization(
    preserved, monkeypatch
):
    config, path, _, _, _ = preserved
    # This exercises the old v0.1 initializer receipt without optimizer state.
    _historical_runtime(config)
    config["optimization"]["max_iterations"] = 10
    plan = initialization(config)
    target = path.with_name("no-early-check.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    source = prepare_run(target, run_id="joint-no-early-check")
    initialized = b"verified initialized state before later joint iterations"
    _execute_cap_fixture(source, monkeypatch, output_files={
        "output/atlas-initialized-state.p": initialized,
        f"output/{PROGRESS}": json.dumps({
            "version": "0.1", "subject_labels": plan["subject_labels"],
            "completed_indices": list(range(len(plan["subject_labels"]))),
            "checkpoint_sha256": hashlib.sha256(initialized).hexdigest(),
        }).encode(),
    })
    successor = prepare_resume_run(source, run_id="joint-resumed", additional_iterations=300)
    resumed = initialization(verify_prepared_run(successor)["effective_config"])
    assert resumed["early_review_enabled"] is False
    assert resumed["early_review_approved"] is False
    assert resumed["completed_initialization_indices"] == list(range(len(plan["subject_labels"])))
    assert not (source / "analysis" / REVIEW).exists()
    _execute_cap_fixture(successor, monkeypatch)
    following = prepare_resume_run(successor, run_id="joint-following", additional_iterations=300)
    assert initialization(verify_prepared_run(following)["effective_config"]) == resumed


@pytest.fixture
def cold_individual(tmp_path):
    original = write_run_config(tmp_path)
    config = load_config(original)
    controls = tmp_path / "controls.txt"
    controls.write_text("0 0 0\n1 1 1\n", encoding="ascii")
    config["model"]["deformation"]["initial_control_points"] = controls.name
    original.write_text(yaml.safe_dump(config), encoding="utf-8")
    inputs = validate_input_paths(config, original)
    config["project"]["cold_individual_initialization"] = {
        "method": COLD_INDIVIDUAL_METHOD,
        "template_sha256": sha256_file(inputs.template),
        "control_points_sha256": sha256_file(controls),
        "subject_labels": [path.name for path in inputs.subjects],
        "subject_sha256": {path.name: sha256_file(path) for path in inputs.subjects},
        "individual_max_iterations": config["optimization"]["max_iterations"],
        "completed_initialization_indices": [],
    }
    source = tmp_path / "cold.yaml"
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    return source, original, inputs


def test_cold_individual_prepares_same_native_xml_and_resumes(cold_individual, monkeypatch):
    source, original, _ = cold_individual
    direct = prepare_run(original, run_id="cold-direct")
    prep = plan_reference_preparation(source, run_id="cold-individual")
    run = prepare_run_against_plan(source, prep)
    start = initialization(verify_prepared_run(run)["effective_config"])
    assert start == initialization(load_config(source))
    assert not early_review_enabled(start)
    assert not (run / "input/momenta").exists()
    assert not (run / "config/pilot-handoff").exists()
    for name in ("model.xml", "data_set.xml", "optimization_parameters.xml"):
        assert (direct / "engine" / name).read_bytes() == (run / "engine" / name).read_bytes()
    adapter = (run / "engine/sitecustomize.py").read_text(encoding="utf-8")
    assert "_df_atlas_update" in adapter
    assert "_df_screen_initial_fits" not in adapter.split("def _df_atlas_update")[0]
    compile(adapter, "sitecustomize.py", "exec")

    initialized = b"verified fixture: before shared optimization"
    _execute_cap_fixture(run, monkeypatch, output_files={
        "output/atlas-initialized-state.p": initialized,
        f"output/{PROGRESS}": json.dumps({
            "version": "0.1", "subject_labels": start["subject_labels"],
            "completed_indices": [0, 1],
            "checkpoint_sha256": hashlib.sha256(initialized).hexdigest(),
        }).encode(),
    })
    source.unlink()  # The prepared run keeps its own source copy.
    first = prepare_resume_run(run, run_id="cold-resume", additional_iterations=300)
    first_config = verify_prepared_run(first)["effective_config"]
    assert first_config["optimization"]["max_iterations"] == 302
    assert initialization(first_config) == {**start, "completed_initialization_indices": [0, 1]}
    _execute_cap_fixture(first, monkeypatch)
    second = prepare_resume_run(first, run_id="cold-second-resume", additional_iterations=300)
    second_config = verify_prepared_run(second)["effective_config"]
    assert second_config["optimization"]["max_iterations"] == 602
    assert initialization(second_config) == initialization(first_config)


@pytest.mark.parametrize("defect", [
    "cap", "warm", "progress", "template", "controls", "order", "mesh",
])
def test_cold_individual_rejects_changed_inputs_before_preparation(cold_individual, defect):
    source, _, inputs = cold_individual
    config = load_config(source)
    start = initialization(config)
    if defect == "cap":
        start["individual_max_iterations"] += 1
    elif defect == "warm":
        momenta = source.with_name("momenta.txt")
        _write_momenta(momenta, np.ones((2, 2, 3)))
        config["model"]["deformation"]["initial_momenta"] = momenta.name
        config["model"]["deformation"]["initial_momenta_subjects"] = start["subject_labels"]
    elif defect == "progress":
        start["completed_initialization_indices"] = [0]
    elif defect == "order":
        start["subject_labels"].reverse()
    else:
        changed = {"template": inputs.template, "controls": inputs.initial_control_points,
                   "mesh": inputs.subjects[0]}[defect]
        changed.write_bytes(changed.read_bytes() + b"\n")
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="Cold individual"):
        prepare_run(source, run_id="cold-invalid")
    assert not (source.parent / "runs").exists()


@pytest.mark.parametrize("completed, unexpected_warm", [([], False), ([0], False), ([0], True)])
def test_cold_native_individual_loop_uses_only_zero_unfinished_rows(
    cold_individual, monkeypatch, tmp_path, completed, unexpected_warm,
):
    source, _, _ = cold_individual
    config = new_run_config(load_config(source))
    start = initialization(config)
    start["completed_initialization_indices"] = completed
    call_shapes = []

    class Model:
        freeze_control_points = False
        freeze_template = False

        def get_momenta(self):
            return self.fixed_effects["momenta"]

    class Gradient:
        def __init__(self, **settings):
            self.__dict__.update(settings)
            self.current_iteration = 0

        def _get_parameters(self):
            return self.statistical_model.get_momenta().copy()

        def _dump_state_file(self):
            Path(self.state_file).write_bytes(self.current_parameters.tobytes())

        def update(self):
            model = self.statistical_model
            call_shapes.append((self.dataset.subject_ids, model.freeze_template,
                                model.freeze_control_points, model.get_momenta().copy()))
            if len(self.dataset.subject_ids) == 1:
                model.get_momenta()[:] = 1.0

    support = ModuleType("deformetrica.support")
    support.utilities = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "deformetrica.support", support)
    exec(adapter_source(config), {
        "_df_ga": Gradient, "_df_os": os, "_df_tempfile": tempfile, "_df_logging": logging,
        "_df_log": logging.getLogger("diffeoforge.test-initialization"),
    })
    model = Model()
    momenta = np.zeros((2, 2, 3))
    momenta[completed] = 2.0
    if unexpected_warm:
        momenta[1] = 3.0
    model.fixed_effects = {"momenta": momenta}
    labels = start["subject_labels"]
    estimator = Gradient(
        statistical_model=model,
        dataset=SimpleNamespace(
            subject_ids=labels, deformable_objects=[None] * 2, times=[None] * 2,
        ),
        max_iterations=2, convergence_tolerance=1e-4, initial_step_size=0.01,
        scale_initial_step_size=True, max_line_search_iterations=10, line_search_shrink=0.5,
        line_search_expand=1.2, print_every_n_iters=1, save_every_n_iters=5,
        output_dir=str(tmp_path), state_file=str(tmp_path / "state.p"),
    )
    if unexpected_warm:
        with pytest.raises(RuntimeError, match="zero momenta"):
            estimator.update()
        assert not call_shapes
        return
    estimator.update()
    assert len(call_shapes) == 3 - len(completed)
    for index, call in zip(sorted(set(range(2)) - set(completed)), call_shapes[:-1], strict=True):
        assert call[:3] == ([labels[index]], True, True)
        np.testing.assert_array_equal(call[3], 0)
    assert call_shapes[-1][:3] == (labels, False, False)
    np.testing.assert_array_equal(call_shapes[-1][3], momenta)
    np.testing.assert_array_equal(momenta[completed], 2)
    np.testing.assert_array_equal(momenta[sorted(set(range(2)) - set(completed))], 1)
    assert not (tmp_path / EARLY_CHECK).exists()
