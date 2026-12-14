"""Fixed coordinates for NEW protected regional candidates; no native equations change."""

from pathlib import Path

import numpy as np

from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import read_vtk_points, sha256_file

VERSION = 'retain-linear-coordinates-v1'


def _unit_field_gain(controls, width, matrix):
    """Maximum Gaussian velocity norm for a unit step in optimizer coordinates.

    For p = B z, ||v||_V^2 = sum_j p_j.T K p_j, and K(x, x) = 1.
    Thus sqrt(lambda_max(B.T K B)) bounds the initial speed at every
    position for ||z||_F <= 1, including between control points.
    """
    if not np.isfinite(width) or width <= 0:
        raise ConfigurationError('Regional movement width must be finite and positive')
    with np.errstate(over='raise', invalid='raise', divide='raise'):
        kernel = np.empty((len(controls), len(controls)), dtype=np.float64)
        for start in range(0, len(controls), 128):
            diff = (controls[start:start+128, None] - controls[None]) / width
            kernel[start:start+128] = -np.einsum('ijk,ijk->ij', diff, diff)
        np.exp(kernel, out=kernel)
        gram = matrix.T @ (kernel @ matrix)
        largest = np.linalg.eigvalsh((gram + gram.T) * 0.5)[-1]
    if not np.isfinite(largest) or largest <= 0:
        raise ConfigurationError('Invalid regional motion scale')
    return float(np.sqrt(largest))


def _scaled_coordinates(controls, width, matrix, objects):
    """Scale a fixed map, never clip a physical parameter or native step."""
    focus = [obj['kernel_width'] for obj in objects if obj['id'].startswith('focus')]
    if not focus or not all(np.isfinite(w) and w > 0 for w in focus):
        raise ConfigurationError('Adaptive coordinates require finite positive patch widths')
    # One optimizer-coordinate unit should resolve the narrowest patch
    # and remain small relative to the deformation kernel. Never enlarge B.
    target = min(min(focus) / 4, width / 8)
    gain = _unit_field_gain(controls, width, matrix)
    return matrix * min(1.0, target / gain)


def validate(config):
    marker = config.get('project', {}).get('parameter_provenance', {}).get('regional_conditioning')
    if marker is None:
        return None
    path = Path(marker['matrix'])
    control_path = Path(config['model']['deformation']['initial_control_points'])
    if (not path.is_absolute() or sha256_file(path) != marker['sha256']
            or sha256_file(control_path) != marker['control_points_sha256']):
        raise ConfigurationError('Regional coordinate matrix or control identity changed')
    matrix = np.load(path, allow_pickle=False)
    count = marker['controls']
    controls = np.loadtxt(control_path, ndmin=2)
    if (marker.get('version') != VERSION or type(count) is not int or not 1 <= count <= 2000
            or controls.shape != (count, 3) or not np.isfinite(controls).all()
            or matrix.dtype != np.float64 or matrix.shape != (count, count)
            or not np.isfinite(matrix).all() or not np.array_equal(matrix, matrix.T)
            or np.linalg.eigvalsh(matrix).min() <= 0):
        raise ConfigurationError('Invalid positive-definite regional coordinate basis')
    return matrix


def prepare_new(config, directory, *, same_objective=False):
    """Prepare only: legacy numerical extensions keep their existing coordinates."""
    from diffeoforge.reference_surface_gather import DOUBLE_GATHER
    from diffeoforge.regional_fit import read_plan

    provenance = config['project'].get('parameter_provenance', {})
    plan = read_plan(config)
    marker = provenance.get('regional_conditioning')
    stable = provenance.get('surface_gather') == DOUBLE_GATHER
    if stable and (not plan or (same_objective and marker is None)):
        raise ConfigurationError('Adaptive fit lost its regional plan or optimizer coordinates')
    if not plan or (not stable and not plan.get('fixed_protection')):
        provenance.pop('regional_conditioning', None)
        return
    if same_objective:
        if marker is not None:
            validate(config)
        return
    # This is a new objective contract. Old prepared plans are not rewritten or
    # silently upgraded merely by being opened/rendered in a newer application.
    if not stable and not plan.get('material_selection'):
        provenance.pop('regional_conditioning', None)
        return
    control_path = Path(config['model']['deformation']['initial_control_points'])
    controls = np.loadtxt(control_path, ndmin=2)
    if (controls.ndim != 2 or controls.shape[1] != 3 or not 1 <= len(controls) <= 2000
            or not np.isfinite(controls).all()):
        raise ConfigurationError('Protected regional coordinates require 1–2000 finite controls')
    width = config['model']['deformation']['kernel_width']
    matrix = np.eye(len(controls))
    if plan.get('fixed_protection'):
        fixed = next(o for o in plan['objects'] if o['id'] == 'fixed')
        focus = next(o for o in plan['objects'] if o['id'] == 'focus')
        if 'red_weights' in plan:
            # Independent terms can have very different physical areas and
            # weights. Use the tightest scale regardless of mark order.
            focus = min((o for o in plan['objects'] if o['kind'] == 'SurfaceMesh'),
                        key=lambda o: o['noise_std'])
        root = Path(provenance['regional_fit']['manifest']).parent
        positions = np.asarray(read_vtk_points(root / fixed['source']['copy']), float)
        A = np.exp(-np.sum((positions[:, None]-controls[None])**2, axis=2)/width**2)
        _, singular, vt = np.linalg.svd(A, full_matrices=False)
        ridge = 1/focus['noise_std']**2
        matrix = matrix/np.sqrt(ridge)+(vt.T*(
            1/np.sqrt(ridge+2*singular*singular/fixed['noise_std']**2)-1/np.sqrt(ridge)))@vt
        matrix = (matrix+matrix.T)*.5
    if stable:
        matrix = _scaled_coordinates(controls, width, matrix, plan['objects'])
    path = Path(directory).resolve() / 'optimizer-coordinates.npy'
    with path.open('xb') as stream:
        np.save(stream, matrix, allow_pickle=False)
    provenance['regional_conditioning'] = dict(version=VERSION, matrix=str(path),
        sha256=sha256_file(path), controls=len(controls),
        control_points_sha256=sha256_file(control_path))
    validate(config)
