"""Isolated CUDA ranges for joint native integrations on the pinned runtime."""

PROFILE = "loss-screened-ranges-v1"

SOURCE = r"""
def _df_install_batched_rk2():
    import copy
    import logging
    import torch
    import pykeops
    from deformetrica.core import GpuMode
    from deformetrica.core.models.deterministic_atlas import DeterministicAtlas
    from deformetrica.core.model_tools.deformations.exponential import Exponential
    from deformetrica.core.model_tools.attachments.multi_object_attachment import (
        MultiObjectAttachment,
    )
    from deformetrica.support.kernels.keops_kernel import KeopsKernel

    original = DeterministicAtlas._compute_attachment_and_regularity
    if getattr(original, '_df_batch', False):
        raise RuntimeError("Duplicate batch RK2 instrumentation")
    announced = False

    class BatchKernel:
        # Keep each specimen in its own dense block. Allocate explicit ranges
        # rather than relying on legacy KeOps automatic batch descriptors.
        def __init__(self, base, n):
            self.gamma = base.gamma
            self.velocity = base.gaussian_convolve[1]
            self.force = base.gaussian_convolve_gradient_x[1]
            self.n = n
            self.descriptors = {}

        def ranges(self, m, c):
            idx = (m, c)
            if idx not in self.descriptors:
                n = self.n
                if min(m, c) < 1 or n * max(m, c) >= 2**30:
                    raise RuntimeError("Invalid batch size")
                def bounds(width):
                    start = torch.arange(n, dtype=torch.int32) * width
                    return torch.stack((start, start + width), dim=1).contiguous()
                # GpuConv1D_ranges.cu in 1.4.1 copies 2*n int32s from the
                # slice storage even though only n entries are semantically
                # required. Use a contiguous prefix of owned, padded storage.
                storage = torch.zeros(2 * n, dtype=torch.int32)
                storage[:n] = torch.arange(1, n + 1, dtype=torch.int32)
                ends = storage[:n]
                i, j = bounds(m), bounds(c)
                self.descriptors[idx] = (i, ends, j, j, ends, i)
            return self.descriptors[idx]

        def convolve(self, x, q, p):
            return self.velocity(
                self.gamma, x.contiguous().view(-1, 3), q.contiguous().view(-1, 3),
                p.contiguous().view(-1, 3), device_id=-1,
                ranges=self.ranges(x.size(1), q.size(1))).view_as(x)

        def convolve_gradient(self, p, q):
            a, b = q.contiguous().view(-1, 3), p.contiguous().view(-1, 3)
            return -2 * self.gamma * self.force(
                self.gamma, a, a, b, b, device_id=-1,
                ranges=self.ranges(q.size(1), q.size(1))).view_as(q)

    def supports(kernel):
        return (type(kernel) is KeopsKernel and kernel.gpu_mode is GpuMode.KERNEL
                and kernel.cuda_type == "float64"
                and kernel.gamma.device.type == "cpu"
                and kernel.gamma.dtype == torch.float64 and kernel.gamma.numel() == 1)

    def calculate(self, dataset, template_data, template_points, control_points,
                  momenta, with_grad=False, device='cpu'):
        nonlocal announced
        e = self.exponential
        n = len(dataset.deformable_objects)
        x = template_points.get("landmark_points")
        q, p = control_points, momenta
        eligible = (type(self) is DeterministicAtlas and self.number_of_processes == 1
                    and self.gpu_mode is GpuMode.KERNEL and str(device) == 'cpu'
                    and type(e) is Exponential and not e.dense_mode
                    and e.use_rk2_for_shoot and e.use_rk2_for_flow
                    and 'update' not in vars(e) and e.number_of_time_points >= 2
                    and getattr(e.flow, '__module__', '') == '_df_production'
                    and type(self.multi_object_attachment) is MultiObjectAttachment
                    and getattr(self.multi_object_attachment, '_df_dense', '') == 'surface-f64-v1'
                    and pykeops.__version__ == '1.4.1' and pykeops.gpu_available
                    and supports(e.kernel) and supports(e.shoot_kernel)
                    and 2 <= n <= 32 and set(template_points) == {'landmark_points'}
                    and all(torch.is_tensor(a) and a.dtype == torch.float64
                            and a.device.type == 'cpu' for a in (x, q, p))
                    and x.ndim == q.ndim == 2 and x.shape[1] == q.shape[1] == 3
                    and p.shape == (n, q.shape[0], 3)
                    and 0 < n * q.size(0) <= 65536 and 0 < n * x.size(0) <= 500000
                    and n * (x.size(0) + 2*q.size(0)) * e.number_of_time_points <= 16000000)
        if not eligible:
            return original(self, dataset, template_data, template_points, q, p,
                            with_grad, device=device)

        if not announced:
            logging.getLogger(__name__).info(
                "DiffeoForge joint RK2 using separate CUDA ranges for %d specimens", n)
            announced = True
        b = copy.copy(e)
        b.kernel = BatchKernel(e.kernel, n)
        b.shoot_kernel = BatchKernel(e.shoot_kernel, n)
        b.cometric_matrices = {}
        b.set_initial_template_points({'landmark_points': torch.stack([x] * n)})
        b.set_initial_control_points(torch.stack([q] * n))
        b.set_initial_momenta(p.contiguous())
        # Use the actual installed midpoint shooting and corrected Heun flow.
        b.update()
        trajectory = b.template_points_t['landmark_points']
        if (len(trajectory) != e.number_of_time_points or
                trajectory[-1].shape != (n, x.shape[0], 3)):
            raise RuntimeError("Incomplete batched trajectory")

        # Retain the native per-specimen call (including preview capture).
        # Only replace integration, with views of this specimen's trajectory.
        def select(index):
            def load():
                e.cometric_matrices.clear()
                e.control_points_t = [e.initial_control_points] + [
                    v[index] for v in b.control_points_t[1:]]
                e.momenta_t = [e.initial_momenta] + [v[index] for v in b.momenta_t[1:]]
                e.template_points_t = {
                    "landmark_points": [e.initial_template_points["landmark_points"]]
                    + [v[index] for v in trajectory[1:]]}
                e.shoot_is_modified = e.flow_is_modified = False
            return load

        attachment = regularity = 0.
        try:
            for i, subject in enumerate(dataset.deformable_objects):
                e.update = select(i)
                a, r = DeterministicAtlas._deform_and_compute_attachment_and_regularity(
                    e, template_points, q, p[i], self.template, template_data,
                    self.multi_object_attachment, subject[0], self.objects_noise_variance,
                    device=device)
                attachment += a
                regularity += r
        finally:
            vars(e).pop('update', None)
        return self._compute_gradients(attachment, regularity, template_data,
                                       self.freeze_template, template_points,
                                       self.freeze_control_points, q, self.freeze_momenta, p,
                                       self.use_sobolev_gradient, self.sobolev_kernel, with_grad)

    calculate._df_batch = True
    DeterministicAtlas._compute_attachment_and_regularity = calculate


_df_install_batched_rk2()
"""
