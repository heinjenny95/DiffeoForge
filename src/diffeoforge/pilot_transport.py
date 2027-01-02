"""Bind the CUDA transport schedule only when sealing new pilot fits."""

from pathlib import Path

PROFILE = "keops-heun-2d-v1"
SINGLE_PROFILE = "keops-heun-2d-single-v1"
JOINT_PROFILE = "keops-heun-2d-joint-v1"
PROFILES = (PROFILE, SINGLE_PROFILE, JOINT_PROFILE)


def profile(config):
    return config.get("project", {}).get("parameter_provenance", {}).get("pilot_transport")


def selected(config):
    return profile(config) in PROFILES


def _joint_labels(config):
    # Match the order of the staged VTK files, not interactive selection order.
    provenance = config["project"].get("parameter_provenance", {})
    plan = provenance.get("recommendation", {}).get("calibration_plan", {})
    labels = [row["filename"] for row in plan.get("selected_pilot_subjects", [])]
    return sorted(labels, key=Path)


def _scope(config, schedule):
    deformation = config["model"]["deformation"]
    opt = config["optimization"]
    labels = None
    if schedule == JOINT_PROFILE:
        labels = _joint_labels(config)
        if len(labels) < 2 or len(set(labels)) != len(labels):
            return False
    else:
        if not (opt.get("freeze_template") and opt.get("freeze_control_points")):
            return False
        if schedule == PROFILE:
            return "initial_momenta" not in deformation
    if "initial_momenta" not in deformation:
        return "initial_momenta_subjects" not in deformation
    subjects = deformation.get("initial_momenta_subjects")
    return bool(
        deformation.get("initial_control_points")
        and deformation["initial_momenta"]
        and isinstance(subjects, list)
        and (subjects == labels if schedule == JOINT_PROFILE else len(subjects) == 1)
    )


def eligible(config, schedule=None):
    from diffeoforge.reference_production import active

    rt = config["runtime"]
    opt = config["optimization"]
    model = config["model"]
    project = config["project"]
    prov = project.get("parameter_provenance", {})
    schedule = schedule or profile(config) or PROFILE
    return (
        active(config)
        and rt.get("device") == "cuda"
        and rt.get("kernel_backend") == "keops"
        and rt.get("processes") == 1
        and rt.get("precision") == "float64"
        and opt.get("method") == "gradient_ascent"
        and schedule in PROFILES
        and _scope(config, schedule)
        and "line_search_profile" not in opt
        and "atlas_stop" not in project
        and model["deformation"].get("use_rk2")
        and model["attachment"]["type"] in ("current", "varifold")
        and not any(
            k in prov
            for k in (
                "regional_fit",
                "regional_conditioning",
                "execution_profile",
                "pilot_review",
                "finite_accepted_guard",
                "python_child_isolation",
                "surface_gather",
            )
        )
    )


def mark(config, manifest):
    """Keep the original candidate, including retries, on its sealed adapter."""
    prov = config["project"].get("parameter_provenance")
    if prov is None:
        return
    prov.pop("pilot_transport", None)
    record = manifest.get("attachment_comparison") or {}
    guided = record.get("guided") or {}
    if (
        guided.get("phase") == "screen"
        and guided.get("history") == []
        and guided.get("screen_trials_spent") == 2
        and sorted(record.get("methods", {}).values()) == ["current", "varifold"]
        and len(manifest["inputs"]["subjects"]) == 1
        and eligible(config)
    ):
        prov["pilot_transport"] = PROFILE
        return
    phase = guided.get("phase")
    if phase not in {"screen", "refine", "validate", "joint"}:
        return
    if config["model"]["attachment"]["type"] not in record.get("methods", {}).values():
        return
    subjects = manifest["inputs"]["subjects"]
    if not subjects or any(not row.get("filename") for row in subjects):
        return
    labels = sorted((s["filename"] for s in subjects), key=Path)
    if phase == "joint":
        if eligible(config, JOINT_PROFILE) and labels == _joint_labels(config):
            prov["pilot_transport"] = JOINT_PROFILE
    elif len(labels) == 1 and labels[0] == guided.get("target"):
        mark_single(config, labels[0])


def mark_single(config, target):
    """Seal a new guided singleton or approved-shape projection, never a probe."""
    prov = config["project"].get("parameter_provenance")
    if prov is None:
        return
    prov.pop("pilot_transport", None)
    deformation = config["model"]["deformation"]
    if (eligible(config, SINGLE_PROFILE)
            and deformation.get("initial_momenta_subjects", [target]) == [target]):
        prov["pilot_transport"] = SINGLE_PROFILE


def validate_subjects(config, staged_subjects, staged_momenta):
    """Check both cold and warm starts against the actual native dataset order."""
    from diffeoforge.config import ConfigurationError

    if not selected(config):
        return
    labels = [path.name for path in staged_subjects]
    if profile(config) == JOINT_PROFILE:
        if len(labels) < 2 or labels != _joint_labels(config):
            raise ConfigurationError("Joint pilot transport requires the declared pilot subjects")
    elif len(labels) != 1:
        raise ConfigurationError("Pilot transport requires a single specimen")
    deformation = config["model"]["deformation"]
    if deformation.get("initial_momenta_subjects", labels) != labels:
        raise ConfigurationError("Pilot transport and initial momenta use different subjects")
    if profile(config) != PROFILE and ("initial_momenta" in deformation) != (
        staged_momenta is not None
    ):
        raise ConfigurationError("Staged momenta differ from the prepared pilot transport")


def rk2_source(config):
    from diffeoforge.reference_rk2 import SOURCE

    if not selected(config):
        return SOURCE
    return accelerated_rk2_source()


def accelerated_rk2_source():
    """Share the exact Heun implementation with eligible atlas initializers."""
    from diffeoforge.reference_rk2 import SOURCE

    binding = "convolve = exponential.kernel.convolve"
    if SOURCE.count(binding) != 1:
        raise RuntimeError("Unexpected RK2 transport source")
    return _TRANSPORT + SOURCE.replace(binding, "convolve = _df_transport(exponential.kernel)")


# The pinned KeOps 1.4.1 production adapter checks CUDA availability and
# version. Only Heun velocity summation changes its grid. In reverse mode
# there are few control rows and many vertex columns. GPU_2D distributes
# column blocks while retaining the ordered block sum in both directions.
_TRANSPORT = r"""
def _df_transport(kernel):
    from deformetrica.core import GpuMode
    from deformetrica.support.kernels.keops_kernel import KeopsKernel

    native = kernel.convolve
    if (type(kernel) is not KeopsKernel or kernel.gpu_mode is not GpuMode.KERNEL
            or kernel.cuda_type != "float64"):
        return native

    def velocity(x, q, p):
        # Bound both the forward and transposed grids. At 128 rows per
        # block, the extra three-double partial sums take at most 3 MiB.
        if (x.ndim == q.ndim == p.ndim == 2 and x.shape[1] == q.shape[1] == 3
                and q.shape == p.shape and 4096 <= len(x) <= 32768 and 32 <= len(q) <= 512
                and x.dtype == q.dtype == p.dtype == torch.float64
                and x.device.type == q.device.type == p.device.type == "cpu"):
            gamma = kernel.gamma.to(x.device, dtype=x.dtype)
            return kernel.gaussian_convolve[1](
                gamma, x.contiguous(), q.contiguous(), p.contiguous(),
                backend="GPU_2D", device_id=-1)
        return native(x, q, p)
    return velocity
"""
