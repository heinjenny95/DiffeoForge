"""Run-local strong Wolfe ascent for the production deterministic surface profile."""

from diffeoforge import reference_joint_batch, reference_joint_curvature, reference_loss_screen
from diffeoforge.reference_convergence_context import UPDATE_SHA256

PROFILE = "safeguarded-ascent-v1"
BOUNDED_SEARCH = "bounded-proposals-v1"
SCREENED_SEARCH = reference_loss_screen.PROFILE
CURVATURE_SEARCH = reference_joint_curvature.PROFILE
RANGES_SEARCH = reference_joint_batch.PROFILE
JOINT_SEARCH = SCREENED_SEARCH

# The generated engine executes this code in the pinned Python 3.8 runtime.
# Do not depend on the desktop Python environment or an installed DiffeoForge.
_START = r'''
import ast as _df_sg_ast
import hashlib as _df_sg_hash
import inspect as _df_sg_inspect
import logging as _df_sg_logging
import math as _df_sg_math
import textwrap as _df_sg_text
import numpy as _df_sg_np

_df_sg_log = _df_sg_logging.getLogger("deformetrica.core.estimators.gradient_ascent")
_df_sg_resolution = 64 * _df_sg_np.finfo(_df_sg_np.float64).eps


def _df_sg_format_restore(record):
    # Native 4.3 passes a logging argument without a format placeholder.
    if (record.msg == "State file loaded, it was at iteration"
            and isinstance(record.args, tuple) and len(record.args) == 1):
        record.msg += " %s"
    return True


def _df_sg_arrays(parameters, gradient):
    if (not gradient or set(gradient) != set(parameters)
            or any(parameters[k].shape != gradient[k].shape for k in gradient)):
        raise RuntimeError("The free parameter and derivative blocks disagree")
    for blocks in (parameters, gradient):
        for value in blocks.values():
            if value.dtype != _df_sg_np.float64 or not value.size:
                raise RuntimeError("Expected nonempty Float64 optimizer blocks")
            if not _df_sg_np.isfinite(value).all():
                raise FloatingPointError("Nonfinite optimizer block")


def _df_sg_terms(attachment, regularity):
    values = (attachment, regularity, attachment + regularity)
    for value in values:
        scalar = _df_sg_np.asarray(value)
        if scalar.shape or scalar.dtype != _df_sg_np.float64:
            raise RuntimeError("Expected Float64 scalar objective terms")
        if not _df_sg_math.isfinite(value):
            raise FloatingPointError("Nonfinite optimizer objective")
    return tuple(map(float, values))


def _df_sg_stationary(parameters, gradient, objective, origin, tolerance):
    # A first-order residual in parameter coordinates. Independent of step
    # size, preconditioner, printing schedule and the previous acceptance.
    with _df_sg_np.errstate(over="raise", invalid="raise"):
        residual = max(float(_df_sg_np.max(_df_sg_np.abs(g) * _df_sg_np.maximum(
            1., _df_sg_np.abs(parameters[k])))) for k, g in gradient.items())
    threshold = float(tolerance) * max(1., abs(float(objective) - float(origin)))
    if not _df_sg_math.isfinite(threshold) or threshold <= 0.:
        raise FloatingPointError("Invalid scaled-gradient tolerance")
    return residual <= threshold


def _df_sg_direction(estimator, gradient):
    model = estimator.statistical_model
    if "landmark_points" not in gradient or not model.use_sobolev_gradient:
        return gradient
    # The native Gaussian preconditioner changes only the search direction.
    # Preserve the raw derivative for both Wolfe slopes and stationarity.
    from deformetrica.core.models.deterministic_atlas import utilities
    device, _ = utilities.get_best_device(gpu_mode=model.gpu_mode)
    def tensor(value):
        return utilities.move_data(value, device=device, dtype=model.tensor_scalar_type,
                                   requires_grad=False)
    x = tensor(estimator.current_parameters["landmark_points"])
    g = tensor(gradient["landmark_points"])
    smoothed = model.sobolev_kernel.convolve(x, x, g).detach().cpu().numpy()
    result = dict(gradient, landmark_points=smoothed)
    _df_sg_arrays(estimator.current_parameters, result)
    return result


def _df_sg_rates(gradient, steps):
    if (set(steps) != set(gradient) or any(
            _df_sg_np.asarray(step).shape or _df_sg_np.asarray(step).dtype != _df_sg_np.float64
            or not _df_sg_math.isfinite(float(step)) or step <= 0 for step in steps.values())):
        raise FloatingPointError("Invalid GradientAscent step sizes")


def _df_sg_slope(gradient, ray):
    with _df_sg_np.errstate(over="raise", invalid="raise"):
        value = _df_sg_math.fsum(
            float(_df_sg_np.sum(gradient[k] * ray[k])) for k in sorted(ray))
    if not _df_sg_math.isfinite(value):
        raise FloatingPointError("Nonfinite directional derivative")
    return value


def _df_sg_trial(estimator, ray, alpha):
    with _df_sg_np.errstate(over="raise", invalid="raise"):
        candidate = {k: value + alpha * ray[k]
                     for k, value in estimator.current_parameters.items()}
        if not all(_df_sg_np.isfinite(v).all() for v in candidate.values()):
            raise FloatingPointError("Nonfinite proposal")
    estimator._df_sg_preview = None
    estimator._df_sg_pending = True
    try:
        att, reg, raw = estimator._evaluate_model_fit(candidate, with_grad=True)
    except RuntimeError as error:
        # The pinned estimator translates ValueError from an inadmissible
        # model proposal. Never absorb backend, CUDA, or memory errors.
        if not str(error.args[0] if error.args else "").startswith(
                "Failure of the gradient_ascent algorithm:"):
            raise
        raise FloatingPointError("Invalid gradient proposal") from error
    finally:
        estimator._df_sg_pending = False
    terms = _df_sg_terms(att, reg)
    _df_sg_arrays(candidate, raw)
    return (candidate, att, reg, raw), terms, _df_sg_slope(raw, ray)


def _df_sg_floor(estimator, old, new):
    scale = max(1., *map(abs, old + new))
    model = getattr(estimator, "statistical_model", None)
    variances = getattr(model, "objects_noise_variance", None)
    if variances is None:
        # Analytic scalar controls have no surface products.
        return _df_sg_resolution * scale
    # Each successful trial has just evaluated the fixed targets, including
    # after recovery. Reuse those validated self terms, never checkpoint a
    # second mutable cache. A local residual omits its leading global object.
    weighted = []
    residual = getattr(model.multi_object_attachment.compute_weighted_distance,
                       "_df_residual", False)
    for visits in estimator.dataset.deformable_objects:
        objects = visits[0].object_list
        if len(objects) != len(variances):
            raise RuntimeError("Target and variance counts disagree")
        for index in range(int(residual), len(objects)):
            cached = getattr(objects[index], "_df_target", None)
            variance = float(variances[index])
            if cached is None or not _df_sg_math.isfinite(variance) or variance <= 0:
                raise RuntimeError("Missing surface norm or invalid variance")
            weighted.append(abs(float(cached[-1])) / variance)
    target = _df_sg_math.fsum(weighted)
    if not weighted or not _df_sg_math.isfinite(target):
        raise FloatingPointError("Invalid weighted target norm")
    # ||X|| <= ||Y|| + ||X-Y|| in the weighted direct sum. Bound the
    # magnitudes of XX, YY and twice XY *before* their cancellation.
    size = 2 * _df_sg_math.sqrt(target) + _df_sg_math.sqrt(max(abs(old[0]), abs(new[0])))
    bound = size * size
    if not _df_sg_math.isfinite(bound):
        raise FloatingPointError("Surface resolution scale overflow")
    return _df_sg_resolution * max(scale, bound)


def _df_sg_search(estimator, gradient, direction, check_interrupt):
    old = _df_sg_terms(estimator.current_attachment, estimator.current_regularity)
    _df_sg_rates(gradient, estimator.step)
    with _df_sg_np.errstate(over="raise", invalid="raise"):
        ray = {k: direction[k] * estimator.step[k] for k in gradient}
    slope = _df_sg_slope(gradient, ray)
    if slope < 0:
        raise FloatingPointError("GradientAscent direction points downhill")
    if slope == 0:
        return None, "numerical_stagnation"
    # Strong Wolfe bracket. Fit the zero of the slope by secant on the
    # bracket, safeguarding both expansion and contraction. One evaluation
    # per iteration, with the accepted gradient reused for the next search.
    lo, dlo, hi, dhi, alpha = 0., slope, None, None, 1.
'''

# The v302 adapter is part of the optimizer identity. Keep its exact bytes
# on replay. Only newly prepared joint fits opt into the bounded proposals.
_BOUND_FIRST = r'''
    # F = attachment + regularity <= 0. A unit step requiring MORE than
    # the entire available improvement cannot pass sufficient increase.
    # Restart the scalar search at a prediction of 10% of the remaining
    # gap. Do not change the ray, accepted rates, or the acceptance tests.
    if old[2] < 0 and 0.1 * slope > -old[2]:
        alpha = (0.1 * -old[2]) / slope
        if alpha <= 0.:
            return None, "numerical_stagnation"
    gain_lo = 0.
    gain_hi = None
'''

_EVALUATE = r'''
    finite = resolved = unresolved_optimum = False
    for attempt in range(1, estimator.max_line_search_iterations + 1):
        check_interrupt()
        try:
            candidate, new, derivative = _df_sg_trial(estimator, ray, alpha)
            floor = _df_sg_floor(estimator, old, new)
            gain = _df_sg_math.fsum((new[0], new[1], -old[0], -old[1]))
            prediction = alpha * slope
            if not all(map(_df_sg_math.isfinite, (gain, prediction))):
                raise FloatingPointError("Overflow in objective comparison")
        except (FloatingPointError, OverflowError, _df_sg_np.linalg.LinAlgError):
            hi, dhi = alpha, None
        else:
            check_interrupt()
            finite = True
            curved = abs(derivative) <= 0.5 * slope
            unresolved_optimum |= curved and abs(gain) <= floor and 0.1 * prediction <= floor
            reliable = gain > floor and new[2] > old[2] and new[2] <= 0
            resolved |= abs(gain) > floor
            armijo = reliable and gain >= 0.1 * prediction
            if armijo and curved:
                growth = float(estimator.line_search_expand) if derivative > 0 else 1.
                steps = {k: float(v) * alpha * growth for k, v in estimator.step.items()}
                _df_sg_rates(gradient, steps)
                _df_sg_log.info(
                    "DiffeoForge safeguarded-ascent-v1 accepted trial %d "
                    "alpha=%.17g gain=%.17g predicted=%.17g slope_ratio=%.17g",
                    attempt, alpha, gain, prediction, derivative / slope)
                return candidate + (steps,), None
            if (derivative > 0.5 * slope and (armijo or
                    (abs(gain) <= floor and prediction <= floor))):
                # Allow extrapolation even when the first move rounded away.
                lo, dlo = alpha, derivative
            else:
                hi, dhi = alpha, derivative
'''

_TRACK = r'''
            if lo == alpha:
                gain_lo = gain
            else:
                gain_hi = gain
'''

_BRACKET = r'''
        check_interrupt()
        if hi is None:
            # Extrapolate a decreasing derivative, otherwise grow geometrically.
            alpha = lo * (min(1024., max(2., slope / (slope - dlo)))
                          if slope > dlo else 16.)
        else:
            # An invalid evaluation supplies no derivative. Contract aggressively.
            fraction = (0.125 if dhi is None else
                        max(1./64., min(63./64., dlo / (dlo - dhi))) if dhi < 0 else 0.5)
'''

_BOUND_ZOOM = r'''
            # A poor, nearly flat upper endpoint attracts slope secants
            # even if it is far worse than the lower endpoint. Interpolate
            # the two values and the lower slope instead. Its quadratic
            # maximum is in the first half of the interval for a loss.
            if dhi is not None and gain_hi <= gain_lo:
                loss_rate = (gain_lo - gain_hi) / (hi - lo)
                fraction = max(1./64., 0.5 / (1. + loss_rate / dlo))
'''

_FINISH = r'''
            alpha = lo + fraction * (hi - lo)
        if not _df_sg_math.isfinite(alpha) or alpha <= lo or (hi is not None and alpha >= hi):
            break
    if not finite:
        raise FloatingPointError("No admissible finite line-search trial")
    if unresolved_optimum or not resolved:
        return None, "numerical_stagnation"
    return None, "line_search_exhausted"


def _df_sg_stop(estimator, session, reason):
    if session is not None:
        session.reason = reason
    if reason == "native_tolerance":
        _df_sg_log.info("DiffeoForge safeguarded-ascent-v1 scaled gradient tolerance satisfied")
        _df_sg_log.info("Tolerance threshold met. Stopping the optimization process.")
    elif reason == "numerical_stagnation":
        estimator._df_native_stop = reason
        _df_sg_log.info("DiffeoForge safeguarded-ascent-v1 numerical stagnation")
    else:
        _df_sg_log.info("Number of line search loops exceeded. Stopping.")


def _df_sg_update(self):
    super(_df_sg_ga, self).update()
    session = getattr(self, "_df_ms_session", None)
    joint = session is not None and hasattr(session, "policy")
    if session is None and not getattr(self, "_df_individual_initialization", False):
        session = self._df_ms_session = _df_sg_State(self.current_iteration)
    check_interrupt = session.check_interrupt if joint else lambda: None
    unlimited = joint and session.policy.get("unlimited_iterations", False)
    use_tolerance = not joint or session.policy["mode"] == "optimizer_convergence"
    if session is not None:
        fit = _df_opt_initial_fit(self)
    else:
        fit = self._evaluate_model_fit(self.current_parameters, with_grad=True)
    self.current_attachment, self.current_regularity, gradient = fit
    _df_sg_terms(*fit[:2])
    _df_sg_arrays(self.current_parameters, gradient)
    self.current_log_likelihood = self.current_attachment + self.current_regularity
    if joint:
        _df_ms_initial(self, gradient)
    self.print()
    origin = self.current_log_likelihood
    reference = getattr(self, "_df_sg_reference", None)
    if reference is not None and not getattr(self, "_df_individual_initialization", False):
        origin = reference(self, origin)
    if session is not None:
        origin = _df_opt_initial_objective(self, origin, reference is not None)
        if (not _df_sg_math.isfinite(origin)
                or _df_sg_np.asarray(origin).dtype != _df_sg_np.float64):
            raise FloatingPointError("Invalid Float64 optimizer origin")
        if (session.opt_restored is not None and
                session.opt_restored["initial_log_likelihood"] != origin):
            raise RuntimeError("Saved optimizer origin differs from the protected objective")
        self.step = _df_opt_initial_steps(self, gradient)
    else:
        self.step = self._initialize_step_size(gradient)
    _df_sg_rates(gradient, self.step)
    # A restored accepted state is tested before advancing. A crash during a
    # positive tolerance decision cannot silently turn it into another update.
    if use_tolerance and _df_sg_stationary(self.current_parameters, gradient,
            self.current_log_likelihood, origin, self.convergence_tolerance):
        _df_sg_stop(self, session, "native_tolerance")
        return
    if joint and session.can_stop(session.observations[-1]):
        session.reason = "morphospace_stable"
        return
    while self.callback_ret and (unlimited or self.current_iteration < self.max_iterations):
        check_interrupt()
        direction = _df_sg_direction(self, gradient)
        try:
            accepted, reason = _df_sg_search(self, gradient, direction, check_interrupt)
        finally:
            # Native likelihood evaluation installs each trial on the model.
            # Only a verified step below may replace the accepted parameters.
            self._set_parameters(self.current_parameters)
        if reason is not None:
            self._df_sg_preview = None
            _df_sg_stop(self, session, reason)
            break
        check_interrupt()
        (self.current_parameters, self.current_attachment, self.current_regularity,
         gradient, self.step) = accepted
        self.current_log_likelihood = self.current_attachment + self.current_regularity
        self._set_parameters(self.current_parameters)
        self.current_iteration += 1
        if joint:
            _df_ms_accept(self)
        hit = use_tolerance and _df_sg_stationary(self.current_parameters, gradient,
            self.current_log_likelihood, origin, self.convergence_tolerance)
        if joint:
            _df_ms_tolerance(self, hit)
        elif session is not None:
            session.continuable = session.accepted = self.current_iteration
            _df_opt_remember_accepted(self, self.step)
        if session is not None:
            _df_opt_next_gradient(self, gradient)
        preview = getattr(self, "_df_sg_preview", None)
        if preview is not None:
            self._df_sg_preview = None
            preview()
        if (hit or (not unlimited and self.current_iteration == self.max_iterations)
                or self.current_iteration % self.print_every_n_iters == 0):
            self.print()
        if hit:
            _df_sg_stop(self, session, "native_tolerance")
            break
        if self.callback is not None:
            self._call_user_callback(float(self.current_log_likelihood),
                                     float(self.current_attachment),
                                     float(self.current_regularity), gradient)
        if joint and _df_ms_after_callback(self):
            break
        if self.current_iteration % self.save_every_n_iters == 0:
            self.write()


def _df_sg_bind(original, expected_sha256, unlimited_iterations,
                reference=None, require_saved=False):
    if original is not _df_sg_update or expected_sha256 != _df_sg_sha:
        raise RuntimeError("Unexpected GradientAscent binding")
    if reference is not None:
        native = _df_sg_ast.parse(_df_sg_native_source).body[0]
        _df_sg_ga._df_sg_reference = staticmethod(_df_bind_reference(
            native, reference, require_saved))
    return _df_sg_update


def _df_sg_install(expected_sha256):
    global _df_sg_ga, _df_sg_native_source, _df_sg_sha
    from deformetrica.core.estimators.gradient_ascent import GradientAscent as _df_sg_ga
    from deformetrica.core.models.deterministic_atlas import DeterministicAtlas
    _df_sg_native_source = _df_sg_text.dedent(_df_sg_inspect.getsource(_df_sg_ga.update))
    _df_sg_sha = _df_sg_hash.sha256(_df_sg_native_source.encode("utf-8")).hexdigest()
    if _df_sg_sha != expected_sha256:
        raise RuntimeError("Unsupported native GradientAscent.update source")
    native_gradient = DeterministicAtlas._compute_gradients
    native_initial = _df_sg_ga._initialize_step_size

    def raw(attachment, regularity, template_data, freeze_template, template_points,
            freeze_control_points, control_points, freeze_momenta, momenta,
            use_sobolev_gradient, sobolev_kernel, with_grad=False):
        return native_gradient(attachment, regularity, template_data, freeze_template,
                               template_points, freeze_control_points, control_points,
                               freeze_momenta, momenta, False, sobolev_kernel, with_grad)

    def initial(self, gradient):
        steps = native_initial(self, _df_sg_direction(self, gradient))
        _df_sg_rates(gradient, steps)
        return steps

    DeterministicAtlas._compute_gradients = staticmethod(raw)
    _df_sg_log.addFilter(_df_sg_format_restore)
    _df_sg_ga._df_sg_v1 = True
    _df_sg_ga._initialize_step_size = initial
    _df_sg_ga.update = _df_sg_update
'''


SOURCE = _START + _EVALUATE[1:] + _BRACKET[1:] + _FINISH[1:]
BOUNDED_SOURCE = (_START + _BOUND_FIRST + _EVALUATE + _TRACK + _BRACKET + _BOUND_ZOOM + _FINISH)
SCREENED_SOURCE = reference_loss_screen.screened_source(BOUNDED_SOURCE)
CURVATURE_SOURCE = reference_joint_curvature.solver(SCREENED_SOURCE)


def solver_source(config):
    profile = config["optimization"].get("line_search_profile")
    if profile is None:
        return SOURCE
    if profile == CURVATURE_SEARCH:
        if config.get("project", {}).get("atlas_stop", {}).get("version") != 3:
            raise ValueError("Block L-BFGS requires a version 3 joint stopping policy")
        return CURVATURE_SOURCE
    if profile in (SCREENED_SEARCH, RANGES_SEARCH):
        return SCREENED_SOURCE
    if profile != BOUNDED_SEARCH:
        raise ValueError("Unsupported gradient line search")
    return BOUNDED_SOURCE


def bind_joint_search(config):
    """Pin proposals only when preparing a fresh production atlas, never on resume."""
    from diffeoforge.reference_atlas_stop import independent
    from diffeoforge.reference_production import active

    if (active(config) and independent(config["project"].get("atlas_stop"))
            and config["optimization"]["method"] == "gradient_ascent"):
        default = RANGES_SEARCH if config["runtime"].get("device") == "cuda" else JOINT_SEARCH
        config["optimization"].setdefault("line_search_profile", default)


# Compact GA runs without an atlas quality policy (including pilot fits)
# use the same optimizer checkpoint codec and next-step state as joint fits.
PLAIN_SOURCE = r'''
import json as _df_ms_json
import os as _df_ms_os
_df_ms_hashlib = _df_sg_hash
_df_ms_logger = _df_sg_log
_df_ms_np = _df_sg_np
_df_ms_check_objective = _df_sg_terms


def _df_ms_json_bytes(value):
    text = _df_ms_json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return (text + "\n").encode("utf-8")


def _df_ms_check_gradient(gradient):
    if any(not _df_ms_np.isfinite(value).all() for value in gradient.values()):
        raise FloatingPointError("Nonfinite optimizer gradient")


class _df_sg_State:
    def __init__(self, iteration):
        self.continuable = self.accepted = iteration

    def check_interrupt(self):
        pass
'''


def adapter_source(config, labels=(), *, restore_optimizer=False):
    """Use only the declared new GA profile and fail closed even outside compact runs."""
    from diffeoforge.reference_optimizer_state import OPTIMIZER_SOURCE, optimizer_model_signature
    from diffeoforge.reference_production import active

    if not active(config) or config["optimization"]["method"] != "gradient_ascent":
        return ""
    body = solver_source(config) + f"\n_df_sg_install({UPDATE_SHA256!r})\n"
    if not config.get("project", {}).get("atlas_stop"):
        body += (
            PLAIN_SOURCE + OPTIMIZER_SOURCE
            + f"\n_df_opt_signature = {optimizer_model_signature(config, tuple(labels))!r}\n"
            + f"_df_opt_restore = {restore_optimizer!r}\n"
            "_df_opt_objective_origin = None\n"
            "_df_opt_install_dump(_df_sg_ga)\n"
        )
    return (
        "\ntry:\n"
        + "\n".join("    " + line for line in body.splitlines())
        + "\nexcept BaseException:\n"
        "    import os, traceback\n"
        "    traceback.print_exc()\n"
        "    os._exit(1)\n"
    )
