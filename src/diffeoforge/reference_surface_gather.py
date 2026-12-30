"""Run-local deterministic CPU triangle indexing for newly prepared guarded fits."""

LEGACY_DECLARATION = {"version": "deterministic-cpu-surface-gather-v1"}
DOUBLE_GATHER = {"version": "bounded-float64-surface-gather-v2"}
DECLARATION = {"version": "deterministic-cpu-surface-gather-v3"}


def _contract(record):
    marker = ((record.get("guided") or {}).get("strategy") or {}).get("adaptive_fit") or {}
    return marker.get("contract", {})


def stable_profile(record):
    from diffeoforge.pilot_adaptive_fit import STABLE_PROBES, search_enabled

    contract = _contract(record)
    return contract.get("probe_profile") == STABLE_PROBES or search_enabled(contract)


def double_surface(config):
    """This higher precision is local to the protected single-specimen fit."""
    return config.get("project", {}).get("parameter_provenance", {}).get(
        "surface_gather"
    ) == DOUBLE_GATHER


def validate_execution_profile(config):
    """Only explicit guarded CUDA surface candidates may install fused reductions."""
    from diffeoforge.config import ConfigurationError
    from diffeoforge.reference_finite_accepted_guard import DECLARATION as GUARD
    from diffeoforge.reference_python_child_isolation import declaration as isolation
    from diffeoforge.reference_varifold import CURRENT_PROFILE, LOCAL_PROFILE, PROFILE

    provenance = config.get("project", {}).get("parameter_provenance", {})
    if "execution_profile" not in provenance:
        return None
    runtime = config.get("runtime", {})
    optimization = config.get("optimization", {})
    method = "current" if provenance["execution_profile"] == CURRENT_PROFILE else "varifold"
    if (provenance["execution_profile"] not in (PROFILE, LOCAL_PROFILE, CURRENT_PROFILE)
            or provenance.get("finite_accepted_guard") != GUARD
            or not provenance.get("regional_fit") or not isolation(config)
            or not double_surface(config) or runtime.get("precision") != "float64"
            or runtime.get("device") != "cuda" or runtime.get("kernel_backend") != "keops"
            or config.get("model", {}).get("attachment", {}).get("type") != method
            or optimization.get("method") != "lbfgs"
            or optimization.get("freeze_template") is not True
            or optimization.get("freeze_control_points") is not True):
        raise ConfigurationError("Invalid guarded Float64 CUDA surface execution profile")
    return provenance["execution_profile"]


def prepare_candidate(config, record):
    """Apply regional hooks after reconstructing the exact continuation settings."""
    from diffeoforge.reference_finite_accepted_guard import POINTER_POLICY, mark_new_configuration
    from diffeoforge.reference_python_child_isolation import mark as isolate_children
    from diffeoforge.regional_continuation import marker as continuation

    provenance = config["project"].get("parameter_provenance", {})
    previous = provenance.get("surface_gather") if continuation(record) else None
    inherited = previous == DOUBLE_GATHER
    mark_new_configuration(config)
    if provenance.get("finite_accepted_guard"):
        provenance["guard_pointer_policy"] = POINTER_POLICY
    if previous == LEGACY_DECLARATION:
        # A same-objective successor must keep the original three-face arithmetic.
        provenance["surface_gather"] = dict(previous)
    if not inherited:
        isolate_children(config, record)
        provenance.pop("execution_profile", None)
        contract = _contract(record)
        if "execution_profile" in contract:
            provenance["execution_profile"] = contract["execution_profile"]
    mark_bounded(config, record, inherited=inherited)


def mark_bounded(config, record, *, inherited=False):
    """Only newly prepared stable comparisons opt in, including their successors."""
    if not (stable_profile(record) or inherited):
        if "execution_profile" in _contract(record):
            validate_candidate(config, record)
        return
    from diffeoforge.config import ConfigurationError
    from diffeoforge.regional_continuation import marker as continuation

    # A same-objective successor must already have inherited its exact precision.
    if continuation(record):
        if not inherited:
            raise ConfigurationError("The saved adaptive surface declaration changed")
    else:
        config["runtime"]["precision"] = "float64"
    config["project"]["parameter_provenance"]["surface_gather"] = dict(DOUBLE_GATHER)
    validate_candidate(config, record)


def validate_candidate(config, record):
    """Recheck the sealed numerical profile before reserving native work."""
    from diffeoforge.config import ConfigurationError
    from diffeoforge.pilot_adaptive_fit import iterative_search
    from diffeoforge.reference_python_child_isolation import declaration as isolation
    from diffeoforge.regional_continuation import marker as continuation

    contract = _contract(record)
    actual = validate_execution_profile(config)
    from diffeoforge.reference_varifold import LOCAL_PROFILE

    if actual == LOCAL_PROFILE and not contract.get("global_limits"):
        raise ConfigurationError("Local residual fitting requires adaptive whole-surface checks")
    # A standalone same-objective continuation has no adaptive ledger. Its
    # profile is copied and checked against the exact saved numerical identity.
    if contract or not continuation(record):
        if (actual != contract.get("execution_profile") or (
            "execution_profile" in contract and (not actual or not iterative_search(contract))
        )):
            raise ConfigurationError("The adaptive execution profile changed")
    gather = config.get("project", {}).get("parameter_provenance", {}).get("surface_gather")
    if (stable_profile(record) or gather == DOUBLE_GATHER) and (
        gather != DOUBLE_GATHER
        or config["runtime"]["precision"] != "float64"
        or not isolation(config)
    ):
        raise ConfigurationError("The adaptive fit requires its guarded Float64 surface model")


_HEADER = br'''"""Equivalent CPU vertex selection with reproducible gradient accumulation."""
import hashlib
import inspect
import json
from pathlib import Path

DECLARATION = %r
NATIVE_SHA = '7e42e1426d2c64247f90057b14232385862a452a674c3955bb3b2499f667be1f'


def install(context):
    import torch
    from deformetrica.core import default
    from deformetrica.support import utilities
    from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import SurfaceMesh

    provenance = context.manifest['effective_config']['project']['parameter_provenance']
    path = Path(__file__).resolve()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    policy = context.policy.get('surface_gather')
    row = context.protected.get('engine/cpu_surface_gather.py')
    if (provenance.get('surface_gather') != DECLARATION
            or policy != dict(declaration=DECLARATION, sha256=digest)
            or row is None or row['sha256'] != digest or row['bytes'] != path.stat().st_size
            or path != context.engine / 'cpu_surface_gather.py'):
        raise ValueError('CPU surface gather declaration/code binding differs')
    original = SurfaceMesh._get_centers_and_normals
    native = inspect.getsourcefile(original)
    if (getattr(SurfaceMesh, '_df_cpu_surface_gather', False) or native is None
            or original.__module__ != SurfaceMesh.__module__
            or hashlib.sha256(Path(native).read_bytes()).hexdigest() != NATIVE_SHA):
        raise ValueError('CPU surface gather requires the qualified original native method')

'''

_GATHER = br'''    def selected(points, triangles, tensor_scalar_type=default.tensor_scalar_type,
                 tensor_integer_type=default.tensor_integer_type, device='cpu'):
        if torch.device(device).type != 'cpu':
            return original(points, triangles, tensor_scalar_type, tensor_integer_type, device)
        points = utilities.move_data(points, dtype=tensor_scalar_type, device=device)
        triangles = utilities.move_data(triangles, dtype=tensor_integer_type, device=device)
        a, b, c = (torch.index_select(points, 0, triangles[:, i]) for i in range(3))
        centers = (a + b + c) / 3.
        normals = torch.cross(b - a, c - a, dim=1) / 2
        assert torch.device(device) == centers.device == normals.device
        return centers, normals

'''

_RECEIPT = br'''    SurfaceMesh._get_centers_and_normals = staticmethod(selected)
    SurfaceMesh._df_cpu_surface_gather = True
    context.verify_content()
    with (context.root / 'output/surface-gather-runtime.json').open('x') as stream:
        json.dump(dict(declaration=DECLARATION, adapter_sha256=digest,
                       original_native_sha256=NATIVE_SHA,
                       cpu_threads=torch.get_num_threads(),
                       mathematical_formula='unchanged', gradient_tolerance='unchanged'), stream)
'''

SOURCE = _HEADER % DECLARATION + _GATHER + _RECEIPT

# Preserve the exact bytes bound into v1 plans. Its implicit axis could select
# the face index instead of the coordinate axis when there were three faces.
LEGACY_SOURCE = _HEADER % LEGACY_DECLARATION + _GATHER.replace(b", dim=1", b"", 1) + _RECEIPT

# SurfaceMesh captures its constructor and cached-reader precision in function
# defaults *before* Deformetrica processes model.xml. Both have to agree with the
# precision of the later dynamic (deformed) surface, even on the first read.
_DOUBLE = br'''    if context.manifest['effective_config']['runtime']['precision'] != 'float64':
        raise ValueError('The protected adaptive surface model must use Float64')
    original_get = SurfaceMesh.get_centers_and_normals

    def selected(points, triangles, tensor_scalar_type=torch.DoubleTensor,
                 tensor_integer_type=default.tensor_integer_type, device='cpu'):
        if points.dtype != torch.float64 or tensor_scalar_type is not torch.DoubleTensor:
            raise RuntimeError('Adaptive surface coordinates lost Float64 precision')
        points = utilities.move_data(points, dtype=tensor_scalar_type, device=device)
        triangles = utilities.move_data(triangles, dtype=tensor_integer_type, device=device)
        a, b, c = (torch.index_select(points, 0, triangles[:, i]) for i in range(3))
        centers = (a + b + c) / 3.
        normals = torch.cross(b - a, c - a, dim=1) / 2
        # Exactly the native varifold denominator. Never repair, clip, or
        # remove a face. Reject a true collapse before native normalization.
        lengths = torch.norm(normals.detach(), 2, 1)
        if (not lengths.numel() or not torch.isfinite(centers.detach()).all()
                or not (torch.isfinite(lengths) & (lengths > 0)).all()):
            raise RuntimeError('Invalid or zero-area Float64 surface triangle. '
                               'Inspect the saved starting surface before retrying.')
        return centers, normals

    def get(self, points=None, tensor_scalar_type=torch.DoubleTensor,
            tensor_integer_type=default.tensor_integer_type, device='cpu'):
        if tensor_scalar_type is not torch.DoubleTensor:
            raise RuntimeError('Adaptive surface normals require Float64 precision')
        return original_get(self, points, tensor_scalar_type, tensor_integer_type, device)

    SurfaceMesh.get_centers_and_normals = get
'''

DOUBLE_SOURCE = _HEADER % DOUBLE_GATHER + _DOUBLE + _RECEIPT


def production_source(gather):
    """Keep the original file guard and use the shared binary64 index_select path."""
    header = (_HEADER % gather).replace(
        b"original = SurfaceMesh._get_centers_and_normals",
        b"original = SurfaceMesh._df_original_faces",
    )
    return header + b"""
    if (SurfaceMesh._df_profile != 'surface-f64-v1'
            or context.manifest['effective_config']['runtime']['precision'] != 'float64'):
        raise ValueError('Missing production surface geometry')
    selected = SurfaceMesh._get_centers_and_normals
""" + _RECEIPT
