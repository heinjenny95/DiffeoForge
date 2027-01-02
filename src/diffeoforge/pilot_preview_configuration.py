"""Select and stage a display observer only for explicitly declared new fits."""

DECLARATION = {"version": "pilot-live-preview-v2"}
LEGACY_DECLARATION = {"version": "pilot-live-preview-v1"}
LEGACY_ATLAS_DECLARATION = {"version": "pilot-live-preview-v3"}
ATLAS_DECLARATION = {"version": "pilot-live-preview-v4"}
GRID_ATLAS_DECLARATION = {"version": "pilot-live-preview-v5"}
_ATLAS_DECLARATIONS = (LEGACY_ATLAS_DECLARATION, ATLAS_DECLARATION, GRID_ATLAS_DECLARATION)
ASSET = "pilot_preview_runtime.py"


def supported_single(config, subjects):
    project = config["project"].get("parameter_provenance", {})
    optimization = config["optimization"]
    method = optimization["method"]
    runtime = config["runtime"]
    return (
        subjects == 1
        and runtime["processes"] == 1
        and optimization["freeze_template"]
        and optimization["freeze_control_points"]
        and not project.get("pilot_review")
        and config["output"].get("checkpoint_mode") != "compact_convergence_export"
        and (method == "gradient_ascent"
             or method == "lbfgs" and bool(project.get("finite_accepted_guard")))
    )


def _atlas_supported(config):
    provenance = config["project"].get("parameter_provenance", {})
    return (
        config["runtime"]["processes"] == 1
        and config["optimization"]["method"] == "gradient_ascent"
        and not any(provenance.get(k) for k in (
            "regional_fit", "pilot_review", "finite_accepted_guard", "final_export_recovery",
        ))
    )


def mark_atlas(config, *, grid=True):
    """Opt a newly created desktop atlas into sampled accepted gradients."""
    project = config["project"].get("parameter_provenance")
    if project is not None:
        project.pop("pilot_transport", None)
    if project is not None and _atlas_supported(config):
        project["pilot_live_preview"] = dict(GRID_ATLAS_DECLARATION if grid else ATLAS_DECLARATION)


def mark(config, manifest):
    """Declare display support in the new candidate before sealing its config."""
    project = config["project"].get("parameter_provenance")
    if project is None:
        return
    project.pop("pilot_live_preview", None)
    guided = (manifest.get("attachment_comparison") or {}).get("guided")
    if guided and guided.get("phase") == "joint":
        if len(manifest["inputs"]["subjects"]) > 1 or not config["optimization"]["freeze_template"]:
            mark_atlas(config, grid=False)
    elif guided and supported_single(config, len(manifest["inputs"]["subjects"])):
        project["pilot_live_preview"] = dict(DECLARATION)


def extend_engine_files(config, subjects, rendered):
    declaration = config["project"].get("parameter_provenance", {}).get("pilot_live_preview")
    if declaration in _ATLAS_DECLARATIONS:
        if not subjects or not _atlas_supported(config):
            return rendered
        from diffeoforge.atlas_preview_assets import (
            ATLAS_SOURCE,
            GRID_ATLAS_SOURCE,
            LEGACY_ATLAS_SOURCE,
        )

        source = {
            LEGACY_ATLAS_DECLARATION["version"]: LEGACY_ATLAS_SOURCE,
            ATLAS_DECLARATION["version"]: ATLAS_SOURCE,
            GRID_ATLAS_DECLARATION["version"]: GRID_ATLAS_SOURCE,
        }[declaration["version"]]
    elif declaration in (DECLARATION, LEGACY_DECLARATION) and supported_single(config, subjects):
        from diffeoforge.pilot_preview_assets import LEGACY_SOURCE, SOURCE

        source = LEGACY_SOURCE if declaration == LEGACY_DECLARATION else SOURCE
    else:
        return rendered

    method = config["optimization"]["method"]
    body = (
        "\ntry:\n"
        "    from pathlib import Path as _df_preview_path\n"
        "    from pilot_preview_runtime import install as _df_preview_install\n"
        "    _df_preview_install(_df_preview_path(__file__).resolve().parent, "
        f"guard_module=globals().get('_df_guard'), method={method!r})\n"
        "except Exception:\n"
        "    pass  # A display-only observer cannot stop estimation.\n"
    )
    return dict(rendered, **{
        ASSET: source,
        "sitecustomize.py": rendered.get("sitecustomize.py", b"") + body.encode("utf-8"),
    })


def resume_adapter(config, subjects, adapter, protected):
    """Reattach only the exact, already protected joint publisher on resume."""
    import hashlib

    declaration = config["project"].get("parameter_provenance", {}).get("pilot_live_preview")
    if declaration not in _ATLAS_DECLARATIONS:
        return adapter
    files = extend_engine_files(config, subjects, {"sitecustomize.py": adapter.encode("utf-8")})
    if ASSET in files:
        digest = hashlib.sha256(files[ASSET]).hexdigest()
        if any(row["path"] == "engine/" + ASSET and row["sha256"] == digest
               for row in protected):
            return files["sitecustomize.py"].decode("utf-8")
    return adapter
