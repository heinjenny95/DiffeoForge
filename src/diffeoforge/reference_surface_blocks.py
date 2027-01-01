"""Bound full-resolution surface products without dropping any interactions."""

PREVIOUS = "full-blocks-v1"
PROFILE = "full-blocks-v2"
PROFILES = (PREVIOUS, PROFILE)
KEOPS_TILE = 262_144
TORCH_TILE = 512


def tile_size(config):
    return KEOPS_TILE if config["runtime"].get("kernel_backend") == "keops" else TORCH_TILE


def needs_blocks(config, template, subjects):
    from diffeoforge.reference_production import active

    return active(config) and (
        config["runtime"].get("surface_reduction") in PROFILES
        or max(m.cells for m in (template, *subjects)) > tile_size(config)
    )


def bind_surface_blocks(config, template, subjects):
    """Call on fresh plans/preparations only. Resumes use their original adapter."""
    from diffeoforge.reference_production import active

    # Even a single tile needs the stable arithmetic for far-off coordinates
    # and identical geometry stored in a different triangle order.
    if active(config):
        config["runtime"].setdefault("surface_reduction", PROFILE)


def reconcile_prepared_surface(run, frozen, effective):
    """Verify a preparation-only binding without changing a cached study plan."""
    from diffeoforge.reference_production import active, verify_source

    profile = effective["runtime"].get("surface_reduction")
    if not active(frozen) or profile is None or "surface_reduction" in frozen["runtime"]:
        return frozen
    # Historical runs remain on their own recorded adapter. Verify its
    # settings and implementation before admitting the one added key.
    verify_source(run, effective, exact=True)
    return {**frozen, "runtime": {**frozen["runtime"], "surface_reduction": profile}}


def native_source(config):
    profile = config["runtime"].get("surface_reduction")
    if profile not in PROFILES:
        return ""
    source = (
        f"\n# {profile}\n_DF_TILE = {tile_size(config)}\n"
        f"_DF_FACE_BATCH = {KEOPS_TILE}\n"
        + _SOURCE
    )
    if profile == PREVIOUS:
        return source
    if config["runtime"].get("kernel_backend") == "torch":
        source += _TORCH_DIFFERENCES
    return source + _PAIRED_CHECK


# This extension runs inside the pinned Deformetrica Python 3.8 process.
# Both the loss-only path and the gradient path evaluate every pair. A
# normal autograd loop retains every block until backward. Instead accumulate
# the first derivative during forward, releasing each tile's graph at once.
_SOURCE = r'''
_df_single_product = product
_df_single_source = source_product
_df_single_description = describe


def describe(obj, points, kind):
    if points is not None or len(obj.connectivity) <= _DF_FACE_BATCH:
        return _df_single_description(obj, points, kind)
    count = len(obj.connectivity)
    x = torch.empty((count, 3), dtype=torch.float64, device="cpu")
    u = torch.empty_like(x)
    a = None if kind == "current" else x.new_empty((count,))
    # This is the fixed target. Validate its points once, before gathering.
    xyz = double(torch.as_tensor(obj.points), "surface")
    with torch.no_grad():
        for start in range(0, count, _DF_FACE_BATCH):
            part = slice(start, start + _DF_FACE_BATCH)
            idx = torch.as_tensor(obj.connectivity[part], dtype=torch.long)
            p, q, r = (torch.index_select(xyz, 0, idx[:, j]) for j in range(3))
            x[part] = double((p + q + r) / 3., "centers")
            normal = torch.cross(q - p, r - p, dim=1) / 2.
            area = double(torch.norm(normal, 2, 1), "areas")
            if not (area > 0).all():
                raise ValueError("Collapsed Float64 surface triangle")
            if a is None:
                u[part] = normal
            else:
                u[part] = normal / area[:, None]
                a[part] = area
    return x, u, a


def _df_slice(data, start, grad):
    return tuple(
        None if t is None else t[start:start + _DF_TILE].detach().requires_grad_(grad)
        for t in data
    )


def _df_tiles(left, right, kernel, derivative):
    grads = [torch.zeros_like(t) for t in left if t is not None] if derivative else []
    # For <X,X>, differentiate each row against a fixed copy of all columns.
    # Symmetry gives the identical contribution from the second argument.
    factor = 2 if left is right else 1

    def row(i):
        part = slice(i, i + _DF_TILE)
        lhs = _df_slice(left, i, derivative)
        inputs = tuple(t for t in lhs if t is not None)
        for j in range(0, len(right[0]), _DF_TILE):
            rhs = _df_slice(right, j, False)
            if derivative:
                with torch.enable_grad():
                    value = _df_single_source(lhs, rhs, kernel)
                    for out, term in zip(grads, torch.autograd.grad(value, inputs)):
                        out[part].add_(term, alpha=factor)
            else:
                value = _df_single_product(lhs, rhs, kernel)
            yield float(value.detach())

    total = math.fsum(math.fsum(row(i)) for i in range(0, len(left[0]), _DF_TILE))
    for grad in grads:
        double(grad, "surface product derivative")
    return double(left[0].new_tensor(total), "surface product"), grads


class _DFSurfaceProduct(torch.autograd.Function):
    @staticmethod
    def forward(ctx, x, u, a, right, kernel, symmetric):
        left = (x, u, a)
        value, grads = _df_tiles(left, left if symmetric else right, kernel, True)
        ctx.save_for_backward(*grads)
        return value

    @staticmethod
    @torch.autograd.function.once_differentiable
    def backward(ctx, weight):
        gx, gu, *ga = ctx.saved_tensors
        return gx * weight, gu * weight, ga[0] * weight if ga else None, None, None, None


def _df_full_product(left, right, kernel, single):
    if max(len(left[0]), len(right[0])) <= _DF_TILE:
        return single(left, right, kernel)
    if left is not right and any(t is not None and t.requires_grad for t in right):
        raise RuntimeError("The target of a full surface product must be fixed")
    if torch.is_grad_enabled() and any(t is not None and t.requires_grad for t in left):
        return _DFSurfaceProduct.apply(*left, right, kernel, left is right)
    return _df_tiles(left, right, kernel, False)[0]


def product(left, right, kernel):
    return _df_full_product(left, right, kernel, _df_single_product)


def source_product(left, right, kernel):
    return _df_full_product(left, right, kernel, _df_single_source)
'''


_TORCH_DIFFERENCES = r'''
def _df_single_product(left, right, kernel):
    # Subtract first. Squaring absolute positions then subtracting their
    # products can lose even the sign of a squared distance far from zero.
    x, u, a = left
    y, v, b = right
    d = (x[:, None, :] - y[None, :, :]) / float(kernel.kernel_width)
    weights = torch.exp(-torch.sum(d * d, dim=2))
    if a is None:
        return torch.sum(u * (weights @ v))
    dot = u @ v.t()
    return torch.dot(a, (weights * dot.square()) @ b)


_df_single_source = _df_single_product
'''


_PAIRED_CHECK = r'''
_df_ordered_norm = paired_norm


def paired_norm(left, right, width):
    if left[0].shape != right[0].shape:
        return None
    # The ordinary near-zero path assumes matching triangle order. Match
    # exactly permuted centres before evaluating the cancellation-safe sum.
    x, y = left[0].detach().numpy(), right[0].detach().numpy()
    if not np.array_equal(x, y):
        i, j = np.lexsort(x.T), np.lexsort(y.T)
        if np.array_equal(x[i], y[j]):
            order = np.empty_like(i)
            order[i] = j
            right = tuple(t[order] if t is not None else None for t in right)
    return _df_ordered_norm(left, right, width)


_df_signed_metric = metric


def metric(kind):
    compute = _df_signed_metric(kind)
    def checked(*args, **kwargs):
        result = compute(*args, **kwargs)
        if float(result.detach()) < 0:
            raise ValueError("Unresolved negative squared surface discrepancy")
        return result
    return checked


MultiObjectAttachment.current_distance = staticmethod(metric("current"))
MultiObjectAttachment.varifold_distance = staticmethod(metric("varifold"))
'''
