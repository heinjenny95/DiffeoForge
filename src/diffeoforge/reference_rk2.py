"""Run-local Heun transport for the pinned CPU landmark trajectories."""

# The estimator imports this source in a separate Python 3.8 interpreter.
SOURCE = r"""
def heun_flow(exponential):
    count = exponential.number_of_time_points
    q, p = exponential.control_points_t, exponential.momenta_t
    points = exponential.initial_template_points
    if (exponential.shoot_is_modified or count < 2 or q is None or p is None
            or len(q) != count or len(p) != count):
        raise RuntimeError("RK2 requires a complete, current shooting trajectory")
    if (not exponential.use_rk2_for_shoot or exponential.dense_mode
            or points is None or set(points) != {"landmark_points"}):
        raise RuntimeError("Expected sparse RK2 surface transport")

    # Shooting already includes t=1. Use the same two stored field samples
    # for every interval, including the last, without advancing q or p again.
    dt = 1.0 / (count - 1)
    convolve = exponential.kernel.convolve
    trajectory = [points["landmark_points"]]
    for i in range(count - 1):
        x = trajectory[-1]
        velocity = convolve(x, q[i], p[i])
        predicted = x + dt * velocity
        end_velocity = convolve(predicted, q[i + 1], p[i + 1])
        trajectory.append(x + (dt / 2) * (end_velocity + velocity))

    exponential.template_points_t = {"landmark_points": trajectory}
    exponential.flow_is_modified = False


def install(require_rk2=False):
    from deformetrica.core.model_tools.deformations.exponential import Exponential

    native_flow = Exponential.flow

    def flow(self):
        if self.use_rk2_for_flow:
            return heun_flow(self)
        if require_rk2:
            raise RuntimeError("RK2 experiment cannot use Euler transport")
        return native_flow(self)

    Exponential.flow = flow
"""

# The 4.3.0 surface writer labels even double coordinates as float. Native
# readers then round the final field before a comparison can take place.
DOUBLE_EXPORT = r"""
from pathlib import Path
import numpy as np
from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import SurfaceMesh


def write_surface(self, output_dir, name, points=None):
    xyz = np.asarray(self.points if points is None else points)
    faces = np.asarray(self.connectivity)
    if (xyz.dtype != np.float64 or xyz.shape != (len(self.points), 3)
            or not np.isfinite(xyz).all() or faces.ndim != 2 or faces.shape[1] != 3):
        raise RuntimeError("Expected finite Float64 coordinates and triangular faces")
    with (Path(output_dir) / name).open("w", encoding="ascii") as stream:
        stream.write("# vtk DataFile Version 3.0\nvtk output\nASCII\nDATASET POLYDATA\n")
        stream.write("POINTS %d double\n" % len(xyz))
        np.savetxt(stream, xyz, fmt="%.17g")
        stream.write("POLYGONS %d %d\n" % (len(faces), 4 * len(faces)))
        np.savetxt(stream, faces, fmt="3 %d %d %d")


SurfaceMesh.write = write_surface
"""
