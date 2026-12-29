"""Run-local message compatibility for legacy Deformetrica with newer SciPy."""

SOURCE = """
# SciPy message presentation only; objective, gradients and optimizer unchanged.
import scipy.optimize as _df_scipy
_df_minimize = _df_scipy.minimize
def _df_message_compat(*args, **kwargs):
    result = _df_minimize(*args, **kwargs)
    if isinstance(result.message, str):
        result.message = result.message.encode("utf-8")
    return result
_df_scipy.minimize = _df_message_compat
"""

# Deformetrica 4.3 supplies the iteration as a logging argument without a
# placeholder on restore. Keep the message and the recorded iteration.
_RESTORE_LOG = """
import logging as _df_logging
def _df_format_restored_iteration(record):
    if (record.msg == "State file loaded, it was at iteration"
            and isinstance(record.args, tuple) and len(record.args) == 1):
        record.msg += " %s"
    return True
_df_logging.getLogger("deformetrica.core.estimators.scipy_optimize").addFilter(
    _df_format_restored_iteration)
"""


def estimator_adapter_source(config, labels=(), *, restore_optimizer=False):
    """Build the same estimator startup code for new runs and successors."""
    from diffeoforge.reference_finite_accepted_guard import declaration
    from diffeoforge.reference_gradient_search import adapter_source as search
    from diffeoforge.reference_production import adapter_source as production
    from diffeoforge.reference_singleton_compat import SITECUSTOMIZE, needs_adapter

    singleton = SITECUSTOMIZE if needs_adapter(config) else ""
    if config["optimization"]["method"] != "lbfgs":
        return production(config) + search(
            config, labels, restore_optimizer=restore_optimizer
        ) + singleton
    if declaration(config) is not None:
        # Preserve qualified guard bytes. Its installer explicitly rebinds
        # the estimator's minimize alias and disallows automatic recovery.
        precision = production(config)
        return SOURCE + precision + singleton if precision else singleton + SOURCE
    # Importing even the singleton model loads Deformetrica's estimators.
    # They bind "from scipy.optimize import minimize" at import time.
    return SOURCE + production(config) + _RESTORE_LOG + singleton
