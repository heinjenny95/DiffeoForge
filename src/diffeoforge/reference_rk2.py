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
