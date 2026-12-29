"""Protected run-local code for the Python 3.8 Deformetrica 4.3 process."""

SOURCE = r"""
import math
import re
import shutil
import tempfile
from pathlib import Path

import numpy as np
import torch

from deformetrica.core import default
from deformetrica.core.observations.deformable_objects.landmarks.landmark import Landmark
from deformetrica.core.model_tools.attachments.multi_object_attachment import MultiObjectAttachment
from deformetrica.core.model_tools.deformations.exponential import Exponential
from deformetrica.core.models import deterministic_atlas as atlas
from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import SurfaceMesh
from deformetrica.in_out.deformable_object_reader import DeformableObjectReader as Reader


def double(x, label):
    if (not torch.is_tensor(x) or x.dtype != torch.float64 or x.device.type != "cpu"
            or not torch.isfinite(x.detach()).all()):
        raise ValueError("Expected finite Float64 host tensor for " + label)
    return x


def faces(points, triangles, tensor_scalar_type=torch.DoubleTensor,
          tensor_integer_type=torch.LongTensor, device="cpu"):
    xyz = double(torch.as_tensor(points, device=device), "surface")
    indices = torch.as_tensor(triangles, dtype=torch.long, device=device)
    a, b, c = (torch.index_select(xyz, 0, indices[:, i]) for i in range(3))
    centers = double((a + b + c) / 3., "centers")
    normals = torch.cross(b - a, c - a, dim=1) / 2.
    areas = double(torch.norm(normals.detach(), 2, 1), "areas")
    if not areas.numel() or not (areas > 0).all():
        raise ValueError("Collapsed Float64 surface triangle")
    return centers, normals


def geometry(self, points=None, tensor_scalar_type=torch.DoubleTensor,
             tensor_integer_type=torch.LongTensor, device="cpu"):
    return faces(self.points if points is None else points, self.connectivity, device=device)


def describe(obj, points, kind):
    centers, n = geometry(obj, points)
    if kind == "current":
        return centers, n, None
    a = torch.norm(n, 2, 1)
    return centers, n / a[:, None], a


def product(left, right, kernel):
    x, u, a = left
    y, v, b = right
    if a is None:
        field = kernel.convolve(x, y, v)
        return torch.dot(u.reshape(-1), double(field, "Current kernel").reshape(-1))
    field = kernel.convolve((x, u), (y, v), b[:, None], mode="varifold")
    return torch.dot(a, double(field, "Varifold kernel").reshape(-1))


source_product = product


def target_terms(target, kernel, kind):
    # Local to this target. Retain one detached entry only. Versions, identities
    # and pointers alone miss edits through NumPy views or an in-place reindex.
    width = float(kernel.kernel_width)
    gamma = getattr(kernel, "gamma", None)
    if not math.isfinite(width) or width <= 0:
        raise ValueError("Invalid kernel width")
    if gamma is not None:
        if float(double(gamma, "gamma")) != 1. / width ** 2:
            raise ValueError("Inconsistent KeOps width and exponent")
    key = (kind, type(kernel), width, getattr(kernel, "gpu_mode", None),
           getattr(kernel, "cuda_type", None))
    points, cells = target.points, target.connectivity
    cached = getattr(target, "_df_target", None)
    if (cached is not None and cached[0] == key
            and cached[1].dtype == points.dtype and np.array_equal(cached[1], points)
            and cached[2].dtype == cells.dtype and np.array_equal(cached[2], cells)):
        return cached[3:]
    with torch.no_grad():
        data = describe(target, None, kind)
        norm = double(product(data, data, kernel), "target self term")
    target._df_target = key, np.copy(points), np.copy(cells), data, norm
    return data, norm


def paired_norm(left, right, width):
    # Rearrange all Gaussian pairs when corresponding faces are close.
    x, y = left[0].detach().numpy(), right[0].detach().numpy()
    if x.shape != y.shape:
        return None
    delta = (x - y) / width
    # Keep every change of exponent bounded, including for distant pairs.
    spread = np.linalg.norm(np.ptp(y, axis=0) / width)
    if np.max(np.linalg.norm(delta, axis=1)) * max(1., spread) > 0.125:
        return None

    def features(data):
        _, normals, areas = data
        n = normals.detach().numpy()
        if areas is None:
            return n
        return ((n[:, :, None] * n[:, None, :]) *
                areas.detach().numpy()[:, None, None]).reshape(len(n), 9)

    v = features(right)
    h = features(left) - v
    if not np.any(delta) and not np.any(h):
        return 0.
    # Relative to K(y_i,y_j), the three other exponents change by
    # A, B and A+B+C. The mixed kernel difference has no first-order
    # terms. Use expm1 to avoid recovering it from four large numbers.
    squares = np.einsum("ij,ij->i", delta, delta)
    blocks = range(0, len(y), 256)

    def pair(i, j):
        r = (y[i, None, :] - y[None, j, :]) / width
        base = np.exp(-np.einsum("ijk,ijk->ij", r, r))
        a = -2 * np.einsum("ijk,ik->ij", r, delta[i]) - squares[i, None]
        b = 2 * np.einsum("ijk,jk->ij", r, delta[j]) - squares[None, j]
        c = 2 * (delta[i] @ delta[j].T)
        mixed = np.expm1(a) * np.expm1(b) + np.exp(a+b) * np.expm1(c)
        terms = ((v[i] @ v[j].T) * mixed
                 + (h[i] @ v[j].T) * np.exp(a) * np.expm1(b+c)
                 + (v[i] @ h[j].T) * np.exp(b) * np.expm1(a+c)
                 + (h[i] @ h[j].T) * np.exp(a+b+c))
        return float(np.sum(base * terms))

    return math.fsum(pair(slice(i, i+256), slice(j, j+256))
                     for i in blocks for j in blocks)


def metric(kind):
    def distance(points, source, target, kernel):
        left = describe(source, points, kind)
        right, yy = target_terms(target, kernel, kind)
        xx = source_product(left, left, kernel)
        xy = source_product(left, right, kernel)
        # Pair the differences before summing. Never infer a zero gradient
        # from a residual that is small on the scale of its self terms.
        result = double((xx - xy) + (yy - xy), "surface discrepancy")
        scale = abs(xx.detach()) + abs(yy) + 2 * abs(xy.detach())
        if result.detach() < -max(1., float(scale)) * 1.e-12:
            raise ValueError("Negative squared surface discrepancy outside roundoff")
        if abs(float(result.detach())) <= 1.e-10 * float(scale):
            stable = paired_norm(left, right, float(kernel.kernel_width))
            if stable is not None:
                # Identical mathematical functional. Keep the dense product
                # derivatives, including at a rounded or exact zero.
                if not math.isfinite(stable) or stable < 0:
                    raise ValueError("Invalid paired squared surface discrepancy")
                return (result - result.detach()) + stable
        return result
    return distance


def weighted(self, data, multi_obj1, multi_obj2, inverse_weights):
    double(data["landmark_points"], "deformed coordinates")
    distances = double(self.compute_distances(data, multi_obj1, multi_obj2), "distances")
    variance = double(torch.as_tensor(inverse_weights, dtype=torch.float64), "variances")
    if variance.shape != distances.shape or not (variance > 0).all():
        raise ValueError("Expected one positive variance per object")
    return double(torch.sum(distances / variance), "weighted distance")


def regularity(self):
    q = double(self.initial_control_points, "controls")
    p = double(self.initial_momenta, "momenta")
    return double(torch.sum(p * double(self.kernel.convolve(q, q, p), "velocity")), "pKp")


def read_file(filename, dimension=None, extract_connectivity=False):
    # VTK converts even ASCII tokens to the header type. Preserve every
    # decimal digit from legacy ASCII inputs without touching the staged file.
    original = _original_reader
    if str(filename).lower().endswith(".vtk"):
        with open(filename, "rb") as stream:
            header = [stream.readline(4096) for _ in range(4)]
            if header[2].strip().upper() == b"ASCII":
                line = stream.readline(4096)
                while line and not line.strip():
                    header.append(line)
                    line = stream.readline(4096)
                if re.fullmatch(rb"\s*POINTS\s+\d+\s+float\s*", line, re.I):
                    with tempfile.TemporaryDirectory() as folder:
                        path = Path(folder) / "points.vtk"
                        with path.open("wb") as copy:
                            copy.writelines(header)
                            copy.write(re.sub(b"float", b"double", line, flags=re.I))
                            shutil.copyfileobj(stream, copy)
                        return original(str(path), dimension, extract_connectivity)
    return original(str(filename), dimension, extract_connectivity)


def write_matrix(array, output_dir, name, fmt="%.17g"):
    if name.endswith("__ControlPoints.txt"):
        if array.dtype != np.float64 or not np.isfinite(array).all():
            raise ValueError("Invalid scientific control point export")
        fmt = "%.17g"
    _original_writer(array, output_dir, name, fmt=fmt)


def write_points(self, output_dir, name, points=None):
    xyz = np.asarray(self.points if points is None else points)
    if (xyz.dtype != np.float64 or xyz.shape != (len(self.points), 3)
            or not np.isfinite(xyz).all()):
        raise ValueError("Invalid Float64 landmark export")
    with (Path(output_dir) / name).open("w", encoding="ascii") as stream:
        stream.write("# vtk DataFile Version 3.0\nvtk output\nASCII\nDATASET POLYDATA\n")
        stream.write("POINTS %d double\n" % len(xyz))
        np.savetxt(stream, xyz, fmt="%.17g")


def checked_gradients(attachment, regularity, template_data, freeze_template, template_points,
                      freeze_control_points, control_points, freeze_momenta, momenta,
                      use_sobolev_gradient, sobolev_kernel, with_grad=False):
    double(double(attachment, "attachment") + double(regularity, "regularity"), "objective")
    result = _original_gradients(
        attachment, regularity, template_data, freeze_template, template_points,
        freeze_control_points, control_points, freeze_momenta, momenta,
        use_sobolev_gradient, sobolev_kernel, with_grad)
    if with_grad:
        for name, value, frozen in (("landmark_points", template_points["landmark_points"],
                                     freeze_template),
                                    ("momenta", momenta, freeze_momenta),
                                    ("control_points", control_points, freeze_control_points)):
            if not frozen:
                double(value.grad, name + " gradient")
                g = result[2][name]
                if (g.dtype != np.float64 or g.shape != value.shape or not np.isfinite(g).all()):
                    raise ValueError("Invalid optimizer gradient " + name)
    return result


_original_reader = Reader.read_file
_original_writer = atlas.write_2D_array
_original_gradients = atlas.DeterministicAtlas._compute_gradients
if getattr(SurfaceMesh, "_df_profile", None) is not None:
    raise RuntimeError("Duplicate production adapter")
torch.set_default_dtype(torch.float64)
default.tensor_scalar_type = torch.DoubleTensor
default.dtype = "float64"
Reader.read_file = staticmethod(read_file)
Landmark.write = write_points
SurfaceMesh._df_original_faces = staticmethod(SurfaceMesh._get_centers_and_normals)
SurfaceMesh._get_centers_and_normals = staticmethod(faces)
SurfaceMesh.get_centers_and_normals = geometry
SurfaceMesh._df_profile = PROFILE
MultiObjectAttachment.current_distance = staticmethod(metric("current"))
MultiObjectAttachment.varifold_distance = staticmethod(metric("varifold"))
MultiObjectAttachment.compute_weighted_distance = weighted
Exponential.get_norm_squared = regularity
atlas.DeterministicAtlas.sobolev_kernel = None
atlas.DeterministicAtlas._compute_gradients = staticmethod(checked_gradients)
atlas.write_2D_array = write_matrix
"""
