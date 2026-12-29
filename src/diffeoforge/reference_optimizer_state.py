"""Persist native GradientAscent's accepted next-step state in its atomic checkpoint."""

import hashlib
import json
import pickletools

from diffeoforge.config import ConfigurationError

OPTIMIZER_KEY = "diffeoforge_gradient_ascent_v1"


def has_optimizer_state(checkpoint_path):
    """Detect the extension without deserializing scientific checkpoint objects."""
    data = checkpoint_path.read_bytes()
    if OPTIMIZER_KEY.encode("ascii") not in data:
        return False
    # A crash can leave the marker intact but truncate its payload. genops
    # stops at the first STOP even if more bytes follow it.
    found = False
    try:
        for opcode, value, position in pickletools.genops(data):
            if opcode.name == "FRAME" and position + 9 + value > len(data):
                raise ValueError("Incomplete checkpoint frame")
            if value == OPTIMIZER_KEY:
                found = True
            if opcode.name == "STOP" and position != len(data) - 1:
                raise ValueError("Trailing checkpoint bytes")
    except (ValueError, TypeError, OverflowError) as exc:
        raise ConfigurationError("Invalid native optimizer-state checkpoint.") from exc
    return found


def optimizer_model_signature(config, labels):
    """Identify the model and numerical settings across a change of stopping rule."""
    from diffeoforge.reference_production import active, implementation

    optimization = dict(config["optimization"])
    for name in ("convergence_tolerance", "max_iterations", "save_every_n_iterations",
                 "print_every_n_iterations"):
        optimization.pop(name, None)
    runtime = dict(config.get("runtime", {}))
    for name in ("verbosity", "launcher"):
        runtime.pop(name, None)
    identity = [labels, config["model"], optimization, runtime]
    if active(config):
        identity.append(implementation(config))
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode("utf-8")).hexdigest()


# This code is embedded in the run's protected adapter for the pinned Python 3.8 runtime.
OPTIMIZER_SOURCE = '''
import pickle as _df_opt_pickle

_df_opt_key = "diffeoforge_gradient_ascent_v1"


def _df_opt_parameter_signature(parameters):
    digest = _df_ms_hashlib.sha256()
    for name in sorted(parameters):
        value = _df_ms_np.asarray(parameters[name])
        digest.update(_df_ms_json_bytes([name, value.dtype.str, value.shape]))
        digest.update(_df_ms_np.ascontiguousarray(value).view(_df_ms_np.uint8))
    return digest.hexdigest()


def _df_opt_check(state, estimator):
    fields = {"iteration", "signature", "parameters_sha256", "initial_log_likelihood",
              "attachment", "regularity", "gradient", "step"}
    if (not isinstance(state, dict) or set(state) != fields
            or type(state["iteration"]) is not int
            or state["iteration"] != estimator.current_iteration
            or state["signature"] != _df_opt_signature
            or state["parameters_sha256"] != _df_opt_parameter_signature(
                estimator.current_parameters)):
        raise RuntimeError("Optimizer state differs from the accepted atlas checkpoint")
    for key in ("initial_log_likelihood", "attachment", "regularity"):
        scalar = _df_ms_np.asarray(state[key])
        if scalar.shape != () or scalar.dtype.kind != "f" or not _df_ms_np.isfinite(scalar):
            raise RuntimeError("Invalid saved optimizer objective")
    _df_ms_check_objective(state["attachment"], state["regularity"])
    steps, gradient = state["step"], state["gradient"]
    if (not isinstance(steps, dict) or not isinstance(gradient, dict) or not steps
            or set(steps) != set(gradient) or not set(steps) <= set(estimator.current_parameters)):
        raise RuntimeError("Saved optimizer gradient and step-size blocks disagree")
    for name, value in gradient.items():
        step = _df_ms_np.asarray(steps[name])
        if (not isinstance(value, _df_ms_np.ndarray) or value.dtype.kind != "f"
                or value.shape != _df_ms_np.shape(estimator.current_parameters[name])
                or not _df_ms_np.isfinite(value).all()
                or step.shape != () or step.dtype.kind != "f"
                or not _df_ms_np.isfinite(step) or step <= 0):
            raise RuntimeError("Invalid saved optimizer gradient or step size")


def _df_opt_initial_fit(estimator):
    session = estimator._df_ms_session
    session.opt_gradient = None
    session.opt_restored = None
    if _df_opt_restore:
        with open(estimator.state_file, "rb") as stream:
            state = _df_opt_pickle.load(stream).get(_df_opt_key)
        _df_opt_check(state, estimator)
        session.opt_restored = state
        _df_ms_logger.info("Restored accepted gradient and next step sizes at iteration %d",
                           estimator.current_iteration)
        return state["attachment"], state["regularity"], state["gradient"]
    return estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)


def _df_opt_initial_steps(estimator, gradient):
    session = estimator._df_ms_session
    steps = (session.opt_restored["step"] if session.opt_restored is not None
             else estimator._initialize_step_size(gradient))
    session.opt_restored = None
    _df_opt_remember_accepted(estimator, steps)
    session.opt_gradient = (int(estimator.current_iteration), gradient)
    session.opt_complete = (session.opt_accepted_state, session.opt_gradient)
    if (not _df_ms_os.path.exists(estimator.state_file)
            or (not _df_opt_restore and estimator.current_iteration == 0
                and getattr(estimator, "_df_sg_v1", False))):
        # A production initializer may already have written the assembled
        # fields alone. Replace them atomically with the first complete state.
        estimator._dump_state_file()
    session.check_interrupt()
    return steps


def _df_opt_initial_objective(estimator, objective, use_protected_reference):
    session = estimator._df_ms_session
    if session.opt_restored is not None and not use_protected_reference:
        objective = session.opt_restored["initial_log_likelihood"]
    if _df_opt_objective_origin is not None and not use_protected_reference:
        origin = _df_opt_objective_origin
        if origin["origin_iteration"] > estimator.current_iteration:
            raise RuntimeError("Saved objective reference is newer than the accepted checkpoint")
        native_value = type(objective)(origin["initial_log_likelihood"])
        if float(native_value) != origin["initial_log_likelihood"]:
            raise RuntimeError("Cannot preserve the original objective in native precision")
        objective = native_value
    session.opt_origin = objective
    return objective


def _df_opt_remember_accepted(estimator, steps):
    # Native proposals use a separate parameter dictionary. A single assignment
    # retains a coherent accepted point even if a later proposal is interrupted.
    estimator._df_ms_session.opt_accepted_state = (
        int(estimator.current_iteration), estimator.current_parameters,
        estimator.current_attachment, estimator.current_regularity,
        estimator.current_log_likelihood, steps.copy() if steps is not None else None)


def _df_opt_next_gradient(estimator, gradient):
    _df_ms_check_gradient(gradient)
    session = estimator._df_ms_session
    if session.continuable != session.accepted:
        session.check_interrupt()
    session.opt_gradient = (int(estimator.current_iteration), gradient)
    # Keep one coherent predecessor until the next accepted derivative is ready.
    # Native proposals allocate new parameter arrays. Step sizes are copied above.
    session.opt_complete = (session.opt_accepted_state, session.opt_gradient)
    session.check_interrupt()


def _df_opt_prepare_terminal(estimator):
    session = estimator._df_ms_session
    if session.opt_gradient is None or session.opt_gradient[0] != session.accepted:
        # Early stops and the last capped step bypass native gradient preparation.
        # A new derivative must be taken at the accepted endpoint. The attachment
        # and regularity used by the original acceptance test stay authoritative.
        _df_ms_logger.info("Computing the continuation gradient at accepted iteration %d",
                           session.accepted)
        try:
            gradient = estimator._evaluate_model_fit(estimator.current_parameters,
                                                      with_grad=True)[2]
            _df_opt_next_gradient(estimator, gradient)
        except (RuntimeError, ValueError, ArithmeticError, _df_ms_np.linalg.LinAlgError) as exc:
            _df_ms_logger.warning("Final atlas gradient unavailable for continuation: %s", exc)


def _df_opt_install_dump(estimator_type):
    original = estimator_type._dump_state_file

    def dump(estimator, *args, **kwargs):
        original(estimator, *args, **kwargs)
        session = getattr(estimator, "_df_ms_session", None)
        ready = getattr(session, "opt_gradient", None)
        if (ready is None or ready[0] != estimator.current_iteration
                or session.opt_accepted_state[0] != estimator.current_iteration):
            return
        payload = dict(iteration=session.accepted, signature=_df_opt_signature,
                       parameters_sha256=_df_opt_parameter_signature(estimator.current_parameters),
                       attachment=estimator.current_attachment,
                       regularity=estimator.current_regularity,
                       initial_log_likelihood=session.opt_origin,
                       gradient=ready[1], step=session.opt_accepted_state[-1])
        # The scheduling wrapper fsyncs and renames the outer temporary file.
        with open(estimator.state_file, "rb") as stream:
            state = _df_opt_pickle.load(stream)
        state[_df_opt_key] = payload
        with open(estimator.state_file, "wb") as stream:
            _df_opt_pickle.dump(state, stream, protocol=_df_opt_pickle.HIGHEST_PROTOCOL)

    estimator_type._dump_state_file = dump
'''
