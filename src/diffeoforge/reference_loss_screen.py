"""Skip reverse-mode work only for a provably losing upper bracket endpoint.

The generated source runs in the pinned single-process deterministic atlas.
Preserve the forward graph, reductions, step proposals and accepted gradients.
No look-ahead state is required in a checkpoint.
"""

PROFILE = "loss-screened-proposals-v1"

_SCREEN = r'''
import threading as _df_sg_threading
_df_sg_active = _df_sg_threading.local()
_df_sg_loss = object()


def _df_sg_losing(estimator, attachment, regularity):
    old = _df_sg_terms(estimator.current_attachment, estimator.current_regularity)
    new = _df_sg_terms(attachment, regularity)
    gain = _df_sg_math.fsum((new[0], new[1], -old[0], -old[1]))
    if not (gain < 0. and new[2] < old[2] and max(*old, *new) <= 0.):
        return False
    # The upper endpoint must lose unambiguously, including relative to
    # any later lower endpoint admitted within the resolution allowance.
    # Bound both component magnitudes conservatively by the total cost.
    floor = _df_sg_floor(estimator, old, (new[2], 0., new[2]))
    return gain < -16. * floor

'''

_FORWARD = r'''        # Always run the original with_grad=True forward including fused
        # CUDA products. Only here is the complete cohort objective known.
        owner = getattr(_df_sg_active, "owner", None)
        if (with_grad and owner is not None
                and type(owner.statistical_model) is DeterministicAtlas
                and owner.statistical_model.number_of_processes == 1):
            att, reg = native_gradient(attachment, regularity, template_data, freeze_template,
                                       template_points, freeze_control_points, control_points,
                                       freeze_momenta, momenta, False, sobolev_kernel, False)
            if _df_sg_losing(owner, att, reg):
                return att, reg, _df_sg_loss
'''

_REJECT = r'''    if raw is _df_sg_loss:
        # No missing derivative may enter the Wolfe acceptance path.
        estimator._df_sg_preview = None
        if not _df_sg_losing(estimator, att, reg):
            raise RuntimeError("Losing trial changed before interpolation")
        _df_sg_log.info("DiffeoForge loss-screened-proposals-v1 skipped backward")
        return None, terms, _df_sg_loss
'''

_ZOOM = r'''            if dhi is _df_sg_loss:
                # The bounded solver overwrites its secant fraction with
                # quadratic interpolation here. It uses no upper slope.
                if not gain_hi <= gain_lo:
                    raise RuntimeError("Unresolved upper endpoint requires a gradient")
            else:
'''


def screened_source(bounded):
    """Keep earlier sealed source strings byte-for-byte intact."""
    def replace(text, original, new):
        if text.count(original) != 1:
            raise RuntimeError("Unexpected bounded line-search source")
        return text.replace(original, new)

    def insert(text, marker, extra):
        return replace(text, marker, extra + marker)

    body = insert(bounded, "def _df_sg_trial(", _SCREEN)
    body = insert(body, "        att, reg, raw = estimator._evaluate_model_fit(",
                  "        _df_sg_active.owner = estimator\n")
    body = insert(body, "        estimator._df_sg_pending = False",
                  "        _df_sg_active.owner = None\n")
    body = insert(body, "    _df_sg_arrays(candidate, raw)", _REJECT)
    body = insert(body, "        return native_gradient(attachment, regularity,", _FORWARD)
    body = replace(body, "curved = abs(derivative)",
                   "curved = candidate is not None and abs(derivative)")
    body = replace(body, "if (derivative > 0.5 * slope",
                   "if (candidate is not None and derivative > 0.5 * slope")
    start = body.index("            # An invalid evaluation")
    end = body.index("            # A poor, nearly flat", start)
    branch = body[start:end]
    return replace(body, branch, _ZOOM + "".join(
        "    " + line if line.strip() else line for line in branch.splitlines(keepends=True)
    ))
