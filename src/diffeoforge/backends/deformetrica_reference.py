"""Frozen Deformetrica 4.3 reference-backend adapter."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO, TextIOWrapper
from pathlib import Path, PureWindowsPath
from typing import Any

from diffeoforge.config import ConfigurationError, validate_engine_parameters
from diffeoforge.reference_runtime import probe_wsl_launcher
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

BACKEND_ID = "deformetrica_reference"
BACKEND_CONTRACT_VERSION = "0.5"
REFERENCE_CPU_MKL_MODE = "COMPATIBLE"
CONTAINER_WORKING_DIRECTORY = "/work"
ENGINE_CONSTANTS = {
    "line_search_shrink": 0.5,
    "line_search_expand": 1.5,
    "state_file": "output/deformetrica-state.p",
}


@dataclass(frozen=True)
class CommandSpec:
    """A fully resolved backend command and its controlled environment."""

    argv: tuple[str, ...]
    working_directory: str
    environment: Mapping[str, str]

    def as_manifest(self) -> dict[str, object]:
        return {
            "argv": list(self.argv),
            "working_directory": self.working_directory,
            "environment": dict(self.environment),
        }


def validate_reference_config(config: Mapping[str, Any]) -> None:
    """Reject unsupported reference-backend modes before run preparation."""

    runtime = config["runtime"]
    from diffeoforge.reference_production import validate

    validate(config)
    if "numerical_profile" in runtime:
        from diffeoforge.reference_numerical_profile import validate

        validate(config)
    if runtime["backend"] != BACKEND_ID:
        raise ConfigurationError(f"Unsupported backend: {runtime['backend']}")
    if runtime["device"] not in {"cpu", "cuda"}:
        raise ConfigurationError("The Deformetrica 4.3 reference device must be 'cpu' or 'cuda'.")
    if runtime["device"] == "cuda" and runtime["launcher"]["type"] != "wsl":
        raise ConfigurationError(
            "Deformetrica KeOps GPU kernels currently require the verified WSL launcher."
        )
    if config["output"]["retain_flow_meshes"] is not True:
        raise ConfigurationError(
            "Reference runs must retain flow meshes in contract 0.1 so evidence is not deleted."
        )
    if (
        config["output"].get("checkpoint_mode") == "compact_convergence_export"
        and config["optimization"]["method"] != "gradient_ascent"
    ):
        raise ConfigurationError("Convergence-only export requires native gradient ascent.")
    from diffeoforge.reference_atlas_handoff import adapter_source, initialization
    from diffeoforge.reference_checkpoint_schedule import new_run_config

    if initialization(config):
        adapter_source(new_run_config(config))


def _indent_xml(element: ET.Element, level: int = 0) -> None:
    indentation = "\n" + level * "    "
    if len(element):
        if not element.text or not element.text.strip():
            element.text = indentation + "    "
        for child in element:
            _indent_xml(child, level + 1)
        if not child.tail or not child.tail.strip():
            child.tail = indentation
    if level and (not element.tail or not element.tail.strip()):
        element.tail = indentation


def _add_text(parent: ET.Element, tag: str, value: object) -> ET.Element:
    child = ET.SubElement(parent, tag)
    child.text = str(value)
    return child


def _render_xml(root: ET.Element) -> bytes:
    _indent_xml(root)
    buffer = BytesIO()
    stream = TextIOWrapper(buffer, encoding="utf-8", newline=None)
    ET.ElementTree(root).write(stream, encoding="unicode", xml_declaration=True)
    stream.flush()
    payload = buffer.getvalue()
    stream.detach()
    return payload


def _model_xml(
    config: Mapping[str, Any],
    staged_template: Path,
    staged_control_points: Path | None = None,
    staged_momenta: Path | None = None,
) -> bytes:
    model = config["model"]
    runtime = config["runtime"]

    root = ET.Element("model")
    _add_text(root, "model-type", "DeterministicAtlas")
    _add_text(root, "dimension", model["dimension"])
    _add_text(root, "dtype", runtime["precision"])
    _add_text(root, "random-seed", runtime["random_seed"])
    _add_text(
        root,
        "initial-cp-spacing",
        model["deformation"]["initial_control_point_spacing"],
    )
    if staged_control_points is not None:
        _add_text(root, "initial-control-points", staged_control_points.as_posix())
    if staged_momenta is not None:
        _add_text(root, "initial-momenta", staged_momenta.as_posix())
    template = ET.SubElement(root, "template")
    obj = ET.SubElement(template, "object", {"id": model["object_id"]})
    _add_text(obj, "deformable-object-type", "SurfaceMesh")
    _add_text(obj, "attachment-type", model["attachment"]["type"])
    _add_text(obj, "noise-std", model["noise_std"])
    _add_text(obj, "kernel-type", runtime["kernel_backend"])
    # Deformetrica 4.3's legacy GpuMode.KERNEL keeps model tensors on CPU and
    # dispatches KeOps reductions to CUDA.  Preserve the historical model XML
    # while the optimization-level gpu-mode below selects that acceleration.
    _add_text(obj, "kernel-device", "cpu")
    _add_text(obj, "kernel-width", model["attachment"]["kernel_width"])
    _add_text(obj, "filename", staged_template.as_posix())

    deformation = ET.SubElement(root, "deformation-parameters")
    _add_text(deformation, "kernel-width", model["deformation"]["kernel_width"])
    _add_text(deformation, "kernel-type", runtime["kernel_backend"])
    _add_text(deformation, "kernel-device", "cpu")
    _add_text(deformation, "number-of-timepoints", model["deformation"]["timepoints"])
    return _render_xml(root)


def _dataset_xml(
    config: Mapping[str, Any],
    staged_subjects: Sequence[Path],
) -> bytes:
    root = ET.Element("data_set")
    for subject_path in staged_subjects:
        subject = ET.SubElement(root, "subject", {"id": subject_path.name})
        visit = ET.SubElement(subject, "visit", {"id": "experiment"})
        filename = ET.SubElement(
            visit,
            "filename",
            {"object_id": config["model"]["object_id"]},
        )
        filename.text = subject_path.as_posix()
    return _render_xml(root)


def _optimization_xml(
    config: Mapping[str, Any],
    *,
    state_file: str | None = None,
) -> bytes:
    optimization = config["optimization"]
    method = {
        "gradient_ascent": "GradientAscent",
        "lbfgs": "ScipyLBFGS",
    }[optimization["method"]]

    root = ET.Element("optimization-parameters")
    _add_text(root, "optimization-method-type", method)
    _add_text(root, "optimized-log-likelihood", "complete")
    _add_text(root, "number-of-processes", config["runtime"]["processes"])
    _add_text(
        root,
        "gpu-mode",
        "kernel" if config["runtime"]["device"] == "cuda" else "none",
    )
    _add_text(root, "initial-step-size", optimization["initial_step_size"])
    _add_text(root, "max-iterations", optimization["max_iterations"])
    _add_text(root, "convergence-tolerance", optimization["convergence_tolerance"])
    _add_text(root, "downsampling-factor", optimization["downsampling_factor"])
    _add_text(
        root,
        "max-line-search-iterations",
        optimization["max_line_search_iterations"],
    )
    _add_text(root, "save-every-n-iters", optimization["save_every_n_iterations"])
    _add_text(root, "print-every-n-iters", optimization["print_every_n_iterations"])
    _add_text(
        root,
        "scale-initial-step-size",
        "On" if optimization["scale_initial_step_size"] else "Off",
    )
    _add_text(
        root,
        "use-sobolev-gradient",
        "On" if optimization["use_sobolev_gradient"] else "Off",
    )
    _add_text(
        root,
        "sobolev-kernel-width-ratio",
        optimization["sobolev_kernel_width_ratio"],
    )
    _add_text(
        root,
        "use-rk2",
        "On" if config["model"]["deformation"]["use_rk2"] else "Off",
    )
    _add_text(root, "freeze-template", "On" if optimization["freeze_template"] else "Off")
    _add_text(
        root,
        "freeze-control-points",
        "On" if optimization["freeze_control_points"] else "Off",
    )
    if state_file is not None:
        _add_text(root, "state-file", state_file)
    return _render_xml(root)


def render_engine_file_bytes(
    config: Mapping[str, Any],
    staged_template: Path,
    staged_subjects: Sequence[Path],
    staged_control_points: Path | None = None,
    staged_momenta: Path | None = None,
    *,
    run_id: str | None = None,
) -> dict[str, bytes]:
    """Render the exact three Deformetrica XML inputs without writing files."""

    method_policy = config["project"].get("parameter_provenance", {}).get(
        "attachment_selection", {}
    )
    if method_policy.get("mode") == "auto" and method_policy.get("state") == "pending":
        raise ConfigurationError("Complete the automatic pilot method comparison before execution")
    validate_reference_config(config)
    validate_engine_parameters(config)
    from diffeoforge.pilot_transport import selected as pilot_transport

    if pilot_transport(config) and len(staged_subjects) != 1:
        raise ConfigurationError("Pilot transport requires a single specimen")
    rendered = {
        "model.xml": _model_xml(config, staged_template, staged_control_points, staged_momenta),
        "data_set.xml": _dataset_xml(config, staged_subjects),
        "optimization_parameters.xml": _optimization_xml(config),
    }
    from diffeoforge.regional_fit import apply_xml, declaration

    if declaration(config):
        model = ET.fromstring(rendered["model.xml"])
        dataset = ET.fromstring(rendered["data_set.xml"])
        apply_xml(config, model, dataset)
        rendered["model.xml"] = _render_xml(model)
        rendered["data_set.xml"] = _render_xml(dataset)
    from diffeoforge.reference_scipy_compat import estimator_adapter_source
    from diffeoforge.reference_singleton_compat import needs_adapter

    if needs_adapter(config) and (len(staged_subjects) != 1 or staged_momenta is None):
        raise ConfigurationError("Singleton warm fitting needs exactly one bound field/subject")
    estimator_source = estimator_adapter_source(
        config, labels=tuple(path.name for path in staged_subjects)
    )
    from diffeoforge.reference_checkpoint_schedule import needs_adapter as compact
    from diffeoforge.reference_checkpoint_schedule import render_adapter

    if compact(config):
        from diffeoforge.reference_atlas_handoff import adapter_source
        from diffeoforge.reference_morphospace_native import adapter_source as morphospace_adapter
        from diffeoforge.reference_stopping import stopping_context

        labels = tuple(path.name for path in staged_subjects)

        estimator_source = render_adapter(
            estimator_source, adapter_source(config),
            convergence_only=(
                config["output"].get("checkpoint_mode") == "compact_convergence_export"
            ),
            morphospace_source=morphospace_adapter(
                config, labels, stopping=stopping_context(config, labels, run_id)),
        )
    if "numerical_profile" in config["runtime"]:
        from diffeoforge.reference_numerical_profile import observer

        if len(staged_subjects) < 2:
            raise ConfigurationError("Numerical experiments require a joint atlas")
        estimator_source = (estimator_source or "") + observer(config)
    if estimator_source:
        rendered["sitecustomize.py"] = estimator_source.encode("utf-8")
    from diffeoforge.reference_finite_accepted_guard import extend_engine_files

    rendered = extend_engine_files(config, len(staged_subjects), rendered)
    from diffeoforge.pilot_preview_configuration import extend_engine_files as extend_live_preview

    rendered = extend_live_preview(config, len(staged_subjects), rendered)
    if config["output"].get("process_control") == "linux_session_v1":
        from diffeoforge.reference_process_control import CONTROL_SOURCE

        rendered["backend_control.py"] = CONTROL_SOURCE.encode("utf-8")
    return rendered


def generate_engine_files(
    config: Mapping[str, Any],
    engine_directory: Path,
    staged_template: Path,
    staged_subjects: Sequence[Path],
    staged_control_points: Path | None = None,
    staged_momenta: Path | None = None,
    *,
    run_id: str | None = None,
) -> tuple[Path, ...]:
    """Generate protected XML inputs and any run-local singleton adapter."""

    validate_reference_config(config)
    rendered = render_engine_file_bytes(
        config,
        staged_template,
        staged_subjects,
        staged_control_points,
        staged_momenta,
        run_id=run_id,
    )
    model_path = engine_directory / "model.xml"
    dataset_path = engine_directory / "data_set.xml"
    optimization_path = engine_directory / "optimization_parameters.xml"
    model_path.write_bytes(rendered["model.xml"])
    dataset_path.write_bytes(rendered["data_set.xml"])
    optimization_path.write_bytes(rendered["optimization_parameters.xml"])
    paths = [model_path, dataset_path, optimization_path]
    if "sitecustomize.py" in rendered:
        adapter = engine_directory / "sitecustomize.py"
        adapter.write_bytes(rendered["sitecustomize.py"])
        paths.append(adapter)
    from diffeoforge.pilot_preview_configuration import ASSET as LIVE_PREVIEW_ASSET

    for name in ("finite_accepted_guard.py", "regional_guard_runtime.py", LIVE_PREVIEW_ASSET,
                 "ordinary_guard_runtime.py", "ordinary-scope.json", "cpu_surface_gather.py",
                 "guard-policy.json", "fused_varifold.py",
                 "pilot_review_runtime.py", "linear_conditioning.py", "conditioning.npy"):
        if name in rendered:
            asset = engine_directory / name
            asset.write_bytes(rendered[name])
            paths.append(asset)
    if "backend_control.py" in rendered:
        control = engine_directory / "backend_control.py"
        control.write_bytes(rendered["backend_control.py"])
        paths.append(control)
    return tuple(paths)


def generate_resume_optimization_file(
    config: Mapping[str, Any],
    path: Path,
) -> Path:
    """Generate optimization XML that resumes from the run-local state file."""

    validate_reference_config(config)
    if "numerical_profile" in config["runtime"]:
        raise ConfigurationError("Numerical experiments require a fresh run")
    validate_engine_parameters(config)
    path.write_bytes(
        _optimization_xml(
            config,
            state_file="../output/deformetrica-state.p",
        )
    )
    return path


def _command_run_directory(path: Path, *, follow_symlinks: bool) -> Path:
    return path.resolve() if follow_symlinks else path.absolute()


def _windows_to_wsl(path: Path, *, follow_symlinks: bool = True) -> str:
    raw = str(_command_run_directory(path, follow_symlinks=follow_symlinks))
    match = re.match(r"^([A-Za-z]):[\\/](.*)$", raw)
    if not match:
        raise ConfigurationError(f"Cannot translate path to WSL: {path}")
    remainder = PureWindowsPath(raw).parts[1:]
    return "/mnt/{}/{}".format(match.group(1).lower(), "/".join(remainder))


def build_command(
    config: Mapping[str, Any],
    run_directory: Path,
    *,
    follow_run_directory_symlinks: bool = True,
) -> CommandSpec:
    """Resolve the exact native or WSL command for a prepared run."""

    validate_reference_config(config)
    arguments = (
        "estimate",
        "engine/model.xml",
        "engine/data_set.xml",
        "-p",
        "engine/optimization_parameters.xml",
        "--output=output",
        "-v",
        config["runtime"]["verbosity"],
    )
    return _build_launcher_command(
        config,
        run_directory,
        arguments=arguments,
        follow_run_directory_symlinks=follow_run_directory_symlinks,
    )


def build_shooting_command(
    config: Mapping[str, Any],
    run_directory: Path,
    *,
    follow_run_directory_symlinks: bool = True,
    verified_grid: bool = False,
) -> CommandSpec:
    """Resolve an exact Deformetrica ``compute Shooting`` command.

    The caller must prepare ``engine/model.xml`` with model type ``Shooting``,
    an immutable momenta file, and the source run's optimization parameters.
    This helper only applies the same verified launcher, device, compiler, and
    thread contract used for atlas estimation.
    """

    from diffeoforge.reference_numerical_profile import reject_experimental_shooting

    validate_reference_config(config)
    reject_experimental_shooting(config, run_directory)
    if type(verified_grid) is not bool:
        raise TypeError("verified_grid must be a boolean")
    from diffeoforge.reference_production import active, shooting_source

    if verified_grid or active(config):
        from diffeoforge.reference_shooting_grid import SITECUSTOMIZE

        adapter = run_directory / "engine/sitecustomize.py"
        body = adapter.read_text(encoding="utf-8") if adapter.is_file() else ""
        if (not body.startswith(shooting_source(config))
                or verified_grid and body != shooting_source(config) + SITECUSTOMIZE):
            raise ConfigurationError("Verified Shooting grid adapter is missing or changed")
    arguments = (
        "compute",
        "engine/model.xml",
        "-p",
        "engine/optimization_parameters.xml",
        "--output=output",
        "-v",
        config["runtime"]["verbosity"],
    )
    return _build_launcher_command(
        config,
        run_directory,
        arguments=arguments,
        follow_run_directory_symlinks=follow_run_directory_symlinks,
        verified_shooting_grid=verified_grid,
    )


def reference_process_environment(config: Mapping[str, Any]) -> dict[str, str]:
    """Process-scoped legacy runtime settings, shared by execution and its probe.

    CPU compatibility is supported by the retained public Intel/AMD full-atlas
    pair, not a guarantee for arbitrary CPUs, BLAS libraries or datasets.
    """
    runtime = config["runtime"]
    gpu_kernels = runtime["device"] == "cuda"
    environment = {
        "OMP_NUM_THREADS": str(runtime["threads"]),
        "CUDA_VISIBLE_DEVICES": "0" if gpu_kernels else "-1",
    }
    if gpu_kernels:
        # Ubuntu 24.04 defaults to GCC 13, while the CUDA 12 toolkit used by
        # the verified Deformetrica 4.3 runtime supports host compilers only
        # through GCC 12.  Scope the compatible compiler to this process.
        environment.update(
            {
                "CC": "/usr/bin/gcc-12",
                "CXX": "/usr/bin/g++-12",
                "CUDAHOSTCXX": "/usr/bin/g++-12",
            }
        )
    else:
        environment["USE_CUDA"] = "0"
        environment["MKL_CBWR"] = REFERENCE_CPU_MKL_MODE
        if "numerical_profile" in runtime:
            environment.update(MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                               NUMEXPR_NUM_THREADS="1")
    return environment


def _build_launcher_command(
    config: Mapping[str, Any],
    run_directory: Path,
    *,
    arguments: tuple[str, ...],
    follow_run_directory_symlinks: bool,
    verified_shooting_grid: bool = False,
) -> CommandSpec:
    """Apply one validated reference runtime to a prepared engine operation."""

    runtime = config["runtime"]
    launcher = runtime["launcher"]
    gpu_kernels = runtime["device"] == "cuda"
    environment = reference_process_environment(config)
    command_run_directory = _command_run_directory(
        run_directory,
        follow_symlinks=follow_run_directory_symlinks,
    )

    from diffeoforge.reference_singleton_compat import needs_adapter

    singleton = arguments[0] == "estimate" and needs_adapter(config)
    from diffeoforge.reference_checkpoint_schedule import needs_adapter as compact

    scipy_compat = (arguments[0] == "estimate"
                    and config.get("optimization", {}).get("method") == "lbfgs")
    estimate_adapter = arguments[0] == "estimate" and (
        compact(config) or "numerical_profile" in runtime or "production_profile" in runtime
    )
    if (singleton or verified_shooting_grid or scipy_compat or estimate_adapter
            or "production_profile" in runtime):
        # Use the original executable/interpreter. The adapter is confined to this
        # protected engine directory; no global runtime or package file changes.
        environment["PYTHONPATH"] = (
            _windows_to_wsl(run_directory / "engine",
                            follow_symlinks=follow_run_directory_symlinks)
            if launcher["type"] == "wsl" else
            CONTAINER_WORKING_DIRECTORY + "/engine" if launcher["type"] == "container" else
            str(command_run_directory / "engine")
        )
    if launcher["type"] == "native":
        executable = launcher["executable"]
        return CommandSpec(
            argv=(executable, *arguments),
            working_directory=str(command_run_directory),
            environment=environment,
        )

    if launcher["type"] == "wsl":
        if os.name != "nt":
            raise ConfigurationError("The WSL launcher is only available from Windows.")
        if shutil.which("wsl.exe") is None:
            raise ConfigurationError("wsl.exe is not available on PATH.")
        wsl_directory = _windows_to_wsl(
            run_directory,
            follow_symlinks=follow_run_directory_symlinks,
        )
        env_arguments = tuple(f"{key}={value}" for key, value in environment.items())
        unset_arguments = ("-u", "USE_CUDA") if gpu_kernels else ()
        supervised = (
            ("/usr/bin/python3", "-I", "-B", "engine/backend_control.py")
            if arguments[0] == "estimate"
            and config["output"].get("process_control") == "linux_session_v1"
            else ()
        )
        return CommandSpec(
            argv=(
                "wsl.exe",
                "-d",
                launcher["distribution"],
                "--cd",
                wsl_directory,
                "--",
                "env",
                *unset_arguments,
                *env_arguments,
                *supervised,
                launcher["executable"],
                *arguments,
            ),
            working_directory=str(command_run_directory),
            environment=environment,
        )

    if launcher["type"] == "container":
        engine = launcher["engine"]
        image = launcher["image"]
        mount = f"type=bind,source={command_run_directory},target={CONTAINER_WORKING_DIRECTORY}"
        container_environment = tuple(
            argument
            for key, value in environment.items()
            for argument in ("--env", f"{key}={value}")
        )
        user_arguments = () if os.name == "nt" else ("--user", f"{os.getuid()}:{os.getgid()}")
        return CommandSpec(
            argv=(
                engine,
                "run",
                "--rm",
                "--pull=never",
                "--network=none",
                "--read-only",
                "--tmpfs=/tmp:rw,exec,nosuid,size=1g",
                "--mount",
                mount,
                "--workdir",
                CONTAINER_WORKING_DIRECTORY,
                *user_arguments,
                *container_environment,
                image,
                *arguments,
            ),
            working_directory=str(command_run_directory),
            environment=environment,
        )

    raise ConfigurationError(f"Unsupported launcher type: {launcher['type']}")


def ensure_launcher_available(config: Mapping[str, Any]) -> None:
    """Fail before computation when the configured launcher cannot be invoked."""

    launcher = config["runtime"]["launcher"]
    if launcher["type"] == "native":
        executable = launcher["executable"]
        if Path(executable).is_absolute() and not Path(executable).is_file():
            raise ConfigurationError(f"Deformetrica executable does not exist: {executable}")
        if not Path(executable).is_absolute() and shutil.which(executable) is None:
            raise ConfigurationError(f"Deformetrica executable is not on PATH: {executable}")
        return

    if launcher["type"] == "wsl":
        probe = probe_wsl_launcher(launcher)
        if not probe.ready:
            guidance = f" {probe.guidance}" if probe.guidance else ""
            raise ConfigurationError(
                f"Deformetrica WSL runtime is unavailable: {probe.summary}.{guidance}"
            )
        return

    if launcher["type"] == "container":
        engine = launcher["engine"]
        if shutil.which(engine) is None:
            raise ConfigurationError(f"Container engine is not available on PATH: {engine}")
        try:
            completed = subprocess.run(
                [engine, "image", "inspect", launcher["image"]],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
                **hidden_windows_process_kwargs(),
            )
        except subprocess.TimeoutExpired as error:
            raise ConfigurationError(
                f"Timed out while inspecting container image: {launcher['image']}"
            ) from error
        if completed.returncode != 0:
            detail = completed.stderr.strip() or completed.stdout.strip()
            raise ConfigurationError(
                f"Container image is not available locally: {launcher['image']}. "
                f"Build or pull it before execution. {detail}"
            )
        return

    raise ConfigurationError(f"Unsupported launcher type: {launcher['type']}")
