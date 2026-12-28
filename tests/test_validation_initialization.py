"""A user-supplied atlas grid cannot override frozen validation spacings."""

import json
import os
from pathlib import Path
from xml.etree import ElementTree

import pytest
import yaml
from test_reference_validation import _calibrated_project

from diffeoforge import reference_validation_study as lab
from diffeoforge.config import ConfigurationError, load_config, validate_input_paths
from diffeoforge.mesh import sha256_file
from diffeoforge.runs import prepare_run, verify_prepared_run


def _external_start(tmp_path, *, relative=False, momenta=False):
    source = _calibrated_project(tmp_path)
    config = load_config(source)
    subjects = validate_input_paths(config, source).subjects
    # Keep the calibrated decision and its original file byte-for-byte intact.
    source = source.with_name("atlas-with-external-start.yaml")
    directory = tmp_path / "Externe Startwerte ä"
    directory.mkdir()
    controls = directory / "points.txt"
    controls.write_text("0 0 0\n1 2 3\n", encoding="utf-8")

    def link(path):
        return Path(os.path.relpath(path, source.parent)).as_posix() if relative else str(path)

    deformation = config["model"]["deformation"]
    deformation["initial_control_points"] = link(controls)
    if momenta:
        impulses = directory / "rows.txt"
        impulses.write_text(
            f"{len(subjects)} 2 3\n" + "0 0 0\n1 1 1\n" * len(subjects), encoding="utf-8"
        )
        deformation.update(
            initial_momenta=link(impulses),
            initial_momenta_subjects=[p.name for p in subjects],
        )
    source.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return source, controls


@pytest.mark.parametrize("relative,momenta", [(False, False), (True, False), (True, True)])
def test_validation_grid_uses_each_spacing_even_after_external_edit(tmp_path, relative, momenta):
    source, controls = _external_start(tmp_path, relative=relative, momenta=momenta)
    original = (sha256_file(source), sha256_file(controls))
    root = tmp_path / "lab"
    snapshot = lab.create_reference_validation_study(source, root, resample_count=1)
    assert (sha256_file(source), sha256_file(controls)) == original
    controls.write_text("7 8 9\n3 4 5\n")
    restarted = lab.load_reference_validation_study(root)
    assert restarted == snapshot
    spacings = set()
    for index, state in enumerate(restarted.runs):
        if index == 1:
            controls.write_text("3 4 5\n7 8 9\n")
        run = prepare_run(state.config_path, run_id="check")
        verify_prepared_run(run)
        model = ElementTree.parse(run / "engine/model.xml")
        assert model.find("initial-control-points") is None
        assert model.find("initial-momenta") is None
        spacing = float(model.findtext("initial-cp-spacing"))
        finalist = next(f for f in snapshot.plan.finalists if f.finalist_id == state.finalist_id)
        assert spacing == finalist.values["initial_control_point_spacing"]
        spacings.add(spacing)
    assert len(spacings) > 1


@pytest.mark.parametrize("damage", ["missing", "nonfinite", "shape", "wrong-order"])
def test_invalid_explicit_start_fails_before_publication(tmp_path, damage):
    source, controls = _external_start(tmp_path, momenta=damage in {"shape", "wrong-order"})
    if damage == "missing":
        controls.unlink()
    elif damage == "nonfinite":
        controls.write_text("nan 0 0\n0 0 0\n")
    elif damage == "shape":
        controls.write_text("0 0 0\n")
    else:
        config = load_config(source)
        config["model"]["deformation"]["initial_momenta_subjects"].reverse()
        source.write_text(yaml.safe_dump(config), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        lab.create_reference_validation_study(source, tmp_path / "study", resample_count=1)
    assert not (tmp_path / "study").exists()


@pytest.mark.parametrize("key", ["initial_control_points", "initial_momenta"])
def test_frozen_explicit_start_is_bound_to_validation(tmp_path, key):
    source, _ = _external_start(tmp_path, momenta=True)
    root = tmp_path / "lab"
    snapshot = lab.create_reference_validation_study(source, root, resample_count=1)
    manifest = json.loads((root / lab.VALIDATION_MANIFEST).read_bytes())
    original = getattr(validate_input_paths(load_config(source), source), key)
    bound = manifest["inputs"]["initialization"][key]
    copy = root / bound["copy"]
    assert not copy.samefile(original)
    assert sha256_file(copy) == bound["sha256"] == sha256_file(original)
    copy.write_bytes(copy.read_bytes().replace(b"0", b"2", 1))
    with pytest.raises(ConfigurationError, match="bound file"):
        lab.load_reference_validation_study(root)
    assert sha256_file(original) == bound["sha256"]
    assert snapshot.event_count == 1


def test_legacy_validation_with_external_grid_stays_readable_but_cannot_resume(
    tmp_path, monkeypatch,
):
    source, controls = _external_start(tmp_path)
    root = tmp_path / "legacy"
    original = lab._validation_configuration

    def legacy_config(*args, **kwargs):
        config = original(*args, **kwargs)
        config["model"]["deformation"]["initial_control_points"] = str(controls)
        return config

    with monkeypatch.context() as legacy:
        legacy.setattr(lab, "_validation_configuration", legacy_config)
        snapshot = lab.create_reference_validation_study(source, root, resample_count=1)
    controls.write_text("4 5 6\n7 8 9\n")
    assert lab.load_reference_validation_study(root) == snapshot
    with pytest.raises(ConfigurationError, match="external starting field"):
        lab.ReferenceValidationStudyRunner(
            root, controller_factory=lambda _: pytest.fail("Unsafe legacy launch"),
        ).run_all()
    assert lab.load_reference_validation_study(root) == snapshot
