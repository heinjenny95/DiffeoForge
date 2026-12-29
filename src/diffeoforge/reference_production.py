"""Versioned numerical contract for newly initialized surface projects."""

from __future__ import annotations

import hashlib

PROFILE = "surface-f64-v1"


def active(config):
    return config.get("runtime", {}).get("production_profile") == PROFILE


def native_source(config):
    """Return a self-contained implementation for the pinned native process."""
    from diffeoforge import reference_production_native, reference_rk2

    if not active(config):
        return ""
    return (
        f"PROFILE = {PROFILE!r}\n"
        + reference_production_native.SOURCE
        + reference_rk2.SOURCE
        + "\ninstall()\n"
        + reference_rk2.DOUBLE_EXPORT
    )


def implementation(config):
    """Bind the deployed arithmetic, including the GA decision procedure."""
    source = native_source(config)
    if config.get("optimization", {}).get("method") == "gradient_ascent":
        from diffeoforge.reference_gradient_search import SOURCE

        source += SOURCE
    return hashlib.sha256(source.encode()).hexdigest()


def adapter_source(config):
    """Fail closed even when Python's site module would swallow an error."""
    if not active(config):
        return ""
    return (
        f"\n# {PROFILE} {implementation(config)}\n"
        "try:\n"
        f"    exec({native_source(config)!r}, {{'__name__': '_df_production'}})\n"
        "except BaseException:\n"
        "    import os, traceback\n"
        "    traceback.print_exc()\n"
        "    os._exit(1)\n"
    )
