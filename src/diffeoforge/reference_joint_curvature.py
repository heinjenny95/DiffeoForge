"""Preconditioned limited-memory ascent for newly prepared joint fits.

The generated code runs in the pinned engine. The original solver and
checkpoint readers must remain byte-identical for historical contracts.
"""

PROFILE = "block-lbfgs-v1"

_CURVATURE = r'''
def _df_lb_count(parameters):
    # At most ten pairs and 64 MiB of Float64 secant vectors.
    return min(10, (64 * 1024**2) // (2 * sum(v.nbytes for v in parameters.values())))


def _df_lb_at(estimator):
    states = getattr(estimator, "_df_lb_states", None)
    if states is None:
        return []
    return states[estimator.current_iteration]


def _df_lb_restore(estimator, pairs):
    x = estimator.current_parameters
    if (type(pairs) is not list
            or len(pairs) > min(estimator.current_iteration, _df_lb_count(x))):
        raise RuntimeError("Invalid joint optimizer history length")
    for pair in pairs:
        if type(pair) is not tuple or len(pair) != 2:
            raise RuntimeError("Invalid joint optimizer history pair")
        for block in pair:
            if type(block) is not dict or any(type(v) is not _df_sg_np.ndarray
                                              for v in block.values()):
                raise RuntimeError("Invalid joint optimizer history block")
            _df_sg_arrays(x, block)
        if _df_sg_slope(*pair) <= 0.:
            raise RuntimeError("Nonpositive joint optimizer curvature")
    estimator._df_lb_states = {estimator.current_iteration: pairs}


def _df_lb_plus(a, b, weight):
    return {k: a[k] + weight * b[k] for k in a}


def _df_lb_direction(estimator, gradient):
    pairs = _df_lb_at(estimator)
    if not pairs:
        return _df_sg_direction(estimator, gradient)
    # Two-loop inverse-Hessian product for the negative log likelihood.
    # Ascend the log likelihood. Sobolev smoothing applies only to H0.
    q = gradient
    data = []
    for s, y in reversed(pairs):
        sy = _df_sg_slope(s, y)
        a = _df_sg_slope(s, q) / sy
        q = _df_lb_plus(q, y, -a)
        data.append((s, y, sy, a))
    hq = _df_sg_direction(estimator, q)
    z = {k: hq[k] * estimator.step[k] for k in q}
    for s, y, sy, a in reversed(data):
        z = _df_lb_plus(z, s, a - _df_sg_slope(y, z) / sy)
    if _df_sg_slope(gradient, z) <= 0.:
        return _df_sg_direction(estimator, gradient)
    # The shared line search applies the positive block scales itself.
    return {k: v / estimator.step[k] for k, v in z.items()}


def _df_lb_accept(estimator, gradient, accepted):
    x, att, reg, raw, rates = accepted
    # The previous state is also needed when cancellation rolls back a step.
    pairs = _df_lb_at(estimator)
    i = estimator.current_iteration
    s = _df_lb_plus(x, estimator.current_parameters, -1.)
    y = _df_lb_plus(gradient, raw, -1.)
    if _df_sg_slope(s, y) <= 0.:
        estimator._df_lb_states = {i: pairs, i + 1: []}
        return accepted
    # A positive global secant need not have positive curvature per block.
    # Adapt usable blocks only, with at most a fourfold change each way.
    hy = _df_sg_direction(estimator, y)
    new = {}
    for k in sorted(estimator.step):
        sy_k = float(_df_sg_np.sum(s[k] * y[k]))
        yy_k = float(_df_sg_np.sum(y[k] * hy[k]))
        v = float(estimator.step[k])
        if sy_k > 0. and yy_k > 0.:
            v *= _df_sg_math.sqrt(max(1. / 16., min(16., sy_k / yy_k / v)))
        new[k] = v
    _df_sg_rates(raw, new)
    count = _df_lb_count(x)
    updated = (pairs + [(s, y)])[-count:] if count else []
    estimator._df_lb_states = {i: pairs, i + 1: updated}
    return x, att, reg, raw, new


'''


def _replace(source, marker, replacement):
    if source.count(marker) != 1:
        raise RuntimeError("Unexpected joint solver source")
    return source.replace(marker, replacement)


def solver(screened):
    marker = "def _df_sg_search("
    body = _replace(screened, marker, _CURVATURE + marker)
    body = _replace(body, "        direction = _df_sg_direction(self, gradient)",
                    '        use_pairs = joint and not getattr(self, '
                    '"_df_individual_initialization", False)\n'
                    '        direction = (_df_lb_direction if use_pairs else '
                    '_df_sg_direction)(self, gradient)')
    marker = "        (self.current_parameters, self.current_attachment, self.current_regularity,"
    return _replace(body, marker,
                    "        if use_pairs:\n"
                    "            accepted = _df_lb_accept(self, gradient, accepted)\n" + marker)


def optimizer_source(config):
    from diffeoforge.reference_optimizer_state import OPTIMIZER_SOURCE

    if config.get("optimization", {}).get("line_search_profile") != PROFILE:
        return OPTIMIZER_SOURCE
    text = _replace(OPTIMIZER_SOURCE, '"gradient", "step"}', '"gradient", "step", "pairs"}')
    text = _replace(text, "        session.opt_restored = state",
                    '        _df_lb_restore(estimator, state["pairs"])\n'
                    '        session.opt_restored = state')
    marker = "        state[_df_opt_key] = payload"
    return _replace(text, marker, '        payload["pairs"] = _df_lb_at(estimator)\n' + marker)
