"""Run-local CPU Current arithmetic for the pinned 4.3.0 interpreter only."""

# This source is embedded in the protected adapter. Keep Python 3.8 syntax.
SOURCE = r"""
import numpy as np
import torch


def _double(value, name):
    if (not torch.is_tensor(value) or value.dtype != torch.float64 or value.device.type != "cpu"
            or not torch.isfinite(value.detach()).all()):
        raise RuntimeError("Expected finite CPU Float64 " + name)
    return value


def _faces(points, triangles, tensor_scalar_type=torch.DoubleTensor,
           tensor_integer_type=torch.LongTensor, device="cpu"):
    # The native constructor captures the import-time single precision default.
    # Do the entire cross product in double, even for an explicit FloatTensor view.
    if torch.device(device).type != "cpu":
        raise RuntimeError("Current experiment requires CPU surfaces")
    xyz = torch.as_tensor(points, dtype=torch.float64, device=device)
    indices = torch.as_tensor(triangles, dtype=torch.long, device=device)
    a, b, c = (xyz[indices[:, i]] for i in range(3))
    centers = (a + b + c) / 3.
    normals = torch.cross(b - a, c - a, dim=1) / 2.
    return centers.type(tensor_scalar_type), normals.type(tensor_scalar_type)


def _geometry(self, points=None, tensor_scalar_type=torch.DoubleTensor,
              tensor_integer_type=torch.LongTensor, device="cpu"):
    return _faces(self.points if points is None else points, self.connectivity,
                  tensor_scalar_type, tensor_integer_type, device)


def current_from_faces(c1, n1, c2, n2, kernel):
    def product(x, nx, y, ny):
        field = _double(kernel.convolve(x, y, ny), "Current convolution")
        return torch.dot(nx.reshape(-1), field.reshape(-1))

    for face in (c1, n1, c2, n2):
        _double(face, "Current geometry")
    distance = product(c1, n1, c1, n1) + product(c2, n2, c2, n2) - 2 * product(c1, n1, c2, n2)
    return _double(distance, "Current distance")


def _current(points, source, target, kernel):
    # No cross-evaluation cache in the reference experiment. Even a mesh edited
    # in place can carry stale centers, normals and an unkeyed target.norm.
    c1, n1 = _geometry(source, _double(points, "source coordinates"))
    c2, n2 = _geometry(target)
    return current_from_faces(c1, n1, c2, n2, kernel)


def _weighted(self, data, multi_obj1, multi_obj2, inverse_weights):
    _double(data["landmark_points"], "deformed coordinates")
    distances = _double(self.compute_distances(data, multi_obj1, multi_obj2), "distances")
    variance = torch.as_tensor(inverse_weights, dtype=torch.float64, device="cpu")
    if variance.shape != distances.shape or not (_double(variance, "variance") > 0).all():
        raise RuntimeError("Expected one positive variance per surface")
    return _double(torch.sum(distances / variance), "weighted distance")


def _regularity(self):
    # Native sign and normalization. Keep both appearances of p and the
    # dependence of K on q in the same graph as the deformed surfaces.
    q = _double(self.initial_control_points, "initial control points")
    p = _double(self.initial_momenta, "initial momenta")
    velocity = _double(self.kernel.convolve(q, q, p), "initial velocity")
    return _double(torch.sum(p * velocity), "regularity")


def install():
    from deformetrica.core.model_tools.attachments.multi_object_attachment import (
        MultiObjectAttachment,
    )
    from deformetrica.core.model_tools.deformations.exponential import Exponential
    from deformetrica.core.models.deterministic_atlas import DeterministicAtlas
    from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import SurfaceMesh

    SurfaceMesh._get_centers_and_normals = staticmethod(_faces)
    SurfaceMesh.get_centers_and_normals = _geometry
    MultiObjectAttachment.current_distance = staticmethod(_current)
    MultiObjectAttachment.compute_weighted_distance = _weighted
    Exponential.get_norm_squared = _regularity
    # 4.3.0 also passes this argument when smoothing is disabled.
    DeterministicAtlas.sobolev_kernel = None
    original = DeterministicAtlas._compute_gradients

    def checked(attachment, regularity, template_data, freeze_template, template_points,
                freeze_control_points, control_points, freeze_momenta, momenta,
                use_sobolev_gradient, sobolev_kernel, with_grad=False):
        parameters = dict(landmark_points=template_points["landmark_points"],
                          control_points=control_points, momenta=momenta)
        for key, tensor in parameters.items():
            _double(tensor, key)
        _double(attachment, "total attachment")
        _double(regularity, "total regularity")
        _double(attachment + regularity, "objective")
        result = original(attachment, regularity, template_data, freeze_template, template_points,
                          freeze_control_points, control_points, freeze_momenta, momenta,
                          use_sobolev_gradient, sobolev_kernel, with_grad)
        if with_grad:
            for key, tensor in parameters.items():
                _double(tensor.grad, "raw gradient " + key)
                gradient = result[2][key]
                if (gradient.dtype != np.float64 or gradient.shape != tensor.shape
                        or not np.isfinite(gradient).all()):
                    raise RuntimeError("Invalid optimizer gradient " + key)
        return result

    DeterministicAtlas._compute_gradients = staticmethod(checked)
"""
