"""Bind the CUDA transport schedule only when sealing new guided comparisons."""

PROFILE = "keops-heun-2d-v1"


def selected(config):
    provenance = config.get("project", {}).get("parameter_provenance", {})
    return provenance.get("pilot_transport") == PROFILE


def eligible(config):
    from diffeoforge.reference_production import active

    rt = config["runtime"]
    opt = config["optimization"]
    model = config["model"]
    project = config["project"]
    prov = project.get("parameter_provenance", {})
    return (
        active(config)
        and rt.get("device") == "cuda"
        and rt.get("kernel_backend") == "keops"
        and rt.get("processes") == 1
        and rt.get("precision") == "float64"
        and opt.get("method") == "gradient_ascent"
        and opt.get("freeze_template")
        and opt.get("freeze_control_points")
        and "line_search_profile" not in opt
        and "atlas_stop" not in project
        and model["deformation"].get("use_rk2")
        and "initial_momenta" not in model["deformation"]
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


def rk2_source(config):
    from diffeoforge.reference_rk2 import SOURCE

    if not selected(config):
        return SOURCE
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
