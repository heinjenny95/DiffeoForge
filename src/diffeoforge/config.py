"""Load and validate the draft atlas configuration contract."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from numbers import Real
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator


class ConfigurationError(ValueError):
    """Raised when configuration or referenced inputs fail preflight checks."""


@dataclass(frozen=True)
class InputSummary:
    """Resolved input paths returned by the lightweight preflight check."""

    input_directory: Path
    template: Path
    subject_count: int
    subjects: tuple[Path, ...]
    initial_control_points: Path | None = None
    initial_momenta: Path | None = None
    cohort_template: Path | None = None


def _schema() -> Mapping[str, Any]:
    schema_file = files("diffeoforge.schema").joinpath("atlas-config-v0.1.json")
    return json.loads(schema_file.read_text(encoding="utf-8"))


def _format_schema_error(error: Any) -> str:
    location = ".".join(str(part) for part in error.absolute_path) or "<root>"
    return f"{location}: {error.message}"


def validate_finite_numbers(value: object, path: str = "") -> None:
    """Reject YAML special floats and overflow before schema comparisons or export."""
    active: set[int] = set()
    checked: set[int] = set()

    def visit(item: object, location: str) -> None:
        if isinstance(item, (Mapping, list, tuple)):
            identity = id(item)
            if identity in active:
                raise ConfigurationError(f"{location}: recursive data is not supported.")
            if identity in checked:
                return
            active.add(identity)
            if isinstance(item, Mapping):
                for key, child in item.items():
                    visit(child, f"{location}.{key}" if location else str(key))
            else:
                for index, child in enumerate(item):
                    visit(child, f"{location}[{index}]")
            active.remove(identity)
            checked.add(identity)
        elif isinstance(item, Real):
            try:
                if math.isfinite(item):
                    return
            except OverflowError:
                pass
            raise ConfigurationError(f"{location or '<root>'}: expected a finite number.")

    visit(value, path)


def _validate_mapping(config: Mapping[str, Any], schema: Mapping[str, Any]) -> None:
    validate_finite_numbers(config)
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(config), key=lambda error: list(error.absolute_path))
    if errors:
        details = "\n  - ".join(_format_schema_error(error) for error in errors)
        raise ConfigurationError(f"Configuration schema validation failed:\n  - {details}")


def validate_schema(config: Mapping[str, Any]) -> None:
    """Validate a configuration mapping against the bundled JSON Schema."""
    _validate_mapping(config, _schema())


def validate_engine_parameters(config: Mapping[str, Any]) -> None:
    """Recheck the fields used for XML, including programmatic overrides on resume."""
    sections = _schema()["properties"]
    keys = ("model", "optimization", "runtime")
    _validate_mapping(config, {"properties": {key: sections[key] for key in keys}})


def load_config(path: Path | str) -> Mapping[str, Any]:
    """Load YAML from *path* and validate its structure."""

    config_path = Path(path).expanduser()
    if not config_path.is_file():
        raise ConfigurationError(f"Configuration file does not exist: {config_path}")

    try:
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise ConfigurationError(f"Could not read YAML configuration: {error}") from error

    if not isinstance(loaded, dict):
        raise ConfigurationError("Configuration root must be a YAML mapping.")

    validate_schema(loaded)
    return loaded


def _resolve_from_config(value: str, config_path: Path) -> Path:
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = config_path.resolve().parent / candidate
    return candidate.resolve()


def resolve_output_directory(config: Mapping[str, Any], config_path: Path | str) -> Path:
    """Resolve the configured run root relative to the configuration file."""

    return _resolve_from_config(config["output"]["directory"], Path(config_path))


def _pilot_cohort_template(
    config: Mapping[str, Any], directory: Path,
) -> Path | None:
    """Identify the original template only for cohort exclusion and alignment."""

    recommendation = config.get("project", {}).get("parameter_provenance", {}).get(
        "recommendation", {}
    )
    plan = recommendation.get("calibration_plan", {})
    name = plan.get("template_filename")
    if (
        not isinstance(name, str) or not name or name in {".", ".."}
        or "/" in name or "\\" in name or Path(name).name != name
    ):
        raise ConfigurationError("Calibrated cohort template filename is unsafe or absent.")
    original = directory / name
    # A separately staged probe/holdout does not contain the original full cohort.
    # Its explicit cohort remains authoritative; do not apply full-cohort exclusions.
    if not original.exists() and not original.is_symlink():
        return None
    if original.is_symlink() or not original.is_file():
        raise ConfigurationError("Calibrated cohort template is not a regular file.")

    try:
        with original.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != plan.get("template_sha256"):
            raise ConfigurationError("Original cohort template no longer matches pilot evidence.")
    except OSError as error:
        raise ConfigurationError(
            f"Could not verify pilot cohort initialization: {error}"
        ) from error
    return original.resolve()


def select_subject_files(
    directory: Path,
    pattern: str,
    *,
    template: Path | None,
    extensions: tuple[str, ...],
    cohort_template: Path | None = None,
) -> tuple[Path, ...]:
    """Keep the native path order used by existing input and momenta rows.

    Cohort membership checks must compare names independently of this order.
    """
    try:
        candidates = sorted(path.resolve() for path in directory.glob(pattern) if path.is_file())
    except (OSError, ValueError, NotImplementedError) as error:
        raise ConfigurationError(f"Invalid subject pattern {pattern!r}: {error}") from error
    if any(not path.is_relative_to(directory) for path in candidates):
        raise ConfigurationError(
            "Subject pattern must not select files outside the input directory."
        )
    excluded = {template, cohort_template}
    return tuple(
        path for path in candidates
        if path not in excluded and path.suffix.casefold() in extensions
    )


def validate_input_paths(
    config: Mapping[str, Any],
    config_path: Path | str,
    *,
    minimum_subject_count: int = 2,
) -> InputSummary:
    """Resolve the template and subject glob without parsing mesh geometry yet."""

    source_path = Path(config_path)
    input_config = config["input"]
    input_directory = _resolve_from_config(input_config["directory"], source_path)
    template = _resolve_from_config(input_config["template"], source_path)
    control_points_value = config["model"]["deformation"].get("initial_control_points")
    initial_control_points = (
        None
        if control_points_value is None
        else _resolve_from_config(str(control_points_value), source_path)
    )
    momenta_value = config["model"]["deformation"].get("initial_momenta")
    initial_momenta = (
        None if momenta_value is None else _resolve_from_config(str(momenta_value), source_path)
    )

    if not input_directory.is_dir():
        raise ConfigurationError(f"Input directory does not exist: {input_directory}")
    if not template.is_file():
        raise ConfigurationError(f"Template mesh does not exist: {template}")
    if template.suffix.lower() != ".vtk":
        raise ConfigurationError(f"Template must be a VTK file: {template}")
    if initial_control_points is not None:
        if not initial_control_points.is_file():
            raise ConfigurationError(
                f"Initial control-points file does not exist: {initial_control_points}"
            )
        if initial_control_points.suffix.lower() != ".txt":
            raise ConfigurationError(
                f"Initial control points must be a Deformetrica TXT file: {initial_control_points}"
            )
        if initial_control_points.stat().st_size < 1:
            raise ConfigurationError(
                f"Initial control-points file is empty: {initial_control_points}"
            )

    from diffeoforge.reference_atlas_handoff import (
        cold_individual_start_enabled,
        direct_joint_start_enabled,
        initialization,
        learned_seed,
        verify_cold_individual_start,
        verify_direct_joint_start,
        verify_individual_pilot_start,
        verify_learned_seed,
        verify_preserved_subjects,
    )

    pattern = input_config["subject_pattern"]
    seed = learned_seed(config)
    handoff = initialization(config)
    cohort_template = None
    if seed:
        verify_learned_seed(seed, template, initial_control_points, initial_momenta)
        cohort_template = _pilot_cohort_template(config, input_directory)
    subjects = select_subject_files(
        input_directory, pattern, template=template, extensions=(".vtk",),
        cohort_template=cohort_template,
    )
    if cohort_template is not None or (seed and handoff):
        plan = config["project"]["parameter_provenance"]["recommendation"]["calibration_plan"]
        if len(subjects) != plan.get("subject_count"):
            raise ConfigurationError("Full-cohort subject count differs from the saved pilot plan.")
    if not subjects:
        raise ConfigurationError(f"No subject VTK files match {pattern!r} in {input_directory}.")
    probe = (
        config.get("project", {})
        .get("parameter_provenance", {})
        .get("recommendation", {})
        .get("calibration_plan", {})
        .get("execution_scope")
        == "single_specimen_probe"
    )
    probe = probe or bool(config.get("project", {}).get("parameter_provenance", {}).get(
        "regional_fit"))
    fixed_probe = (
        probe
        and config["optimization"]["freeze_template"]
        and config["optimization"]["freeze_control_points"]
    )
    if len(subjects) < minimum_subject_count and not fixed_probe:
        minimum = "two" if minimum_subject_count == 2 else str(minimum_subject_count)
        raise ConfigurationError(f"Atlas estimation requires at least {minimum} subject meshes.")
    if len(set(subjects)) != len(subjects):
        raise ConfigurationError("Subject file selection contains duplicate paths.")
    names = [path.name.casefold() for path in subjects]
    if len(set(names)) != len(names):
        raise ConfigurationError(
            "Subject mesh filenames must be unique when compared case-insensitively."
        )

    if initial_momenta is not None:
        deformation = config["model"]["deformation"]
        if initial_control_points is None:
            raise ConfigurationError("Initial momenta require explicit matching control points.")
        if deformation.get("initial_momenta_subjects") != [p.name for p in subjects]:
            raise ConfigurationError("Initial momenta subject order must match the input cohort.")
        try:
            controls = [
                line.split()
                for line in initial_control_points.read_text().splitlines()
                if line.strip()
            ]
            lines = initial_momenta.read_text(encoding="utf-8").splitlines()
            shape = tuple(int(value) for value in lines[0].split())
            values = [float(value) for line in lines[1:] for value in line.split()]
            if (
                not controls
                or any(len(row) != 3 for row in controls)
                or any(not math.isfinite(float(value)) for row in controls for value in row)
                or shape != (len(subjects), len(controls), 3)
                or len(values) != math.prod(shape)
                or not all(math.isfinite(value) for value in values)
            ):
                raise ValueError("dimensions or finite values do not match the cohort and controls")
        except (OSError, UnicodeError, ValueError, IndexError) as error:
            raise ConfigurationError(f"Invalid initial momenta: {error}") from error

    cold = cold_individual_start_enabled(handoff)
    if handoff and not cold:
        verify_preserved_subjects(config, handoff, [p.name for p in subjects])

    result = InputSummary(
        input_directory=input_directory,
        template=template,
        subject_count=len(subjects),
        subjects=subjects,
        initial_control_points=initial_control_points,
        initial_momenta=initial_momenta,
        cohort_template=cohort_template,
    )
    if cold:
        verify_cold_individual_start(config, result, handoff)
    elif direct_joint_start_enabled(handoff):
        verify_direct_joint_start(config, source_path, result, handoff)
    elif handoff:
        verify_individual_pilot_start(config, source_path, handoff)

    from diffeoforge.reference_atlas_stop import validate_atlas_stop
    from diffeoforge.regional_fit import validate_scope

    validate_scope(config, result)
    validate_atlas_stop(config, subject_count=result.subject_count)
    return result
