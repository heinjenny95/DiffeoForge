"""Evidence-only PyInstaller one-directory build for Windows x86-64 CPU."""

import os
import runpy
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

repository = Path(SPEC).resolve().parents[2]
source = repository / "src"
entrypoint_platform = os.environ.get("DIFFEOFORGE_BUILD_ENTRYPOINT_PLATFORM", "windows")
if entrypoint_platform not in {"windows", "macos"}:
    raise RuntimeError("Unsupported frozen entrypoint platform")
entrypoints = repository / "distribution" / entrypoint_platform
asset_directory = source / "diffeoforge" / "desktop" / "assets"
asset_destination = "diffeoforge/desktop/assets"
desktop_data = [(str(asset_directory / "app-icon.png"), asset_destination)]
desktop_icon = None
if entrypoint_platform == "windows":
    metadata = runpy.run_path(str(source / "diffeoforge" / "__init__.py"))
    executable_version = runpy.run_path(str(entrypoints / "version_info.py"))["executable_version"]
    desktop_icon = str(asset_directory / "app-icon.ico")
    desktop_data.append((desktop_icon, asset_destination))


def executable(*args, name, **options):
    if entrypoint_platform == "windows":
        options["version"] = executable_version(
            name, metadata["__version__"], metadata["display_version"]()
        )
    return EXE(*args, name=name, **options)


schema_directory = source / "diffeoforge" / "schema"
schema_data = [
    (str(path), "diffeoforge/schema")
    for path in sorted(schema_directory.glob("*.json"))
]
native_source_data = [(str(source / "diffeoforge" / "_atlas_distance_metric.py"), "diffeoforge")]
third_party_data = [
    (str(path), "third-party/licenses" if path.parent.name == "licenses" else "third-party")
    for path in sorted((repository / "distribution/third-party").rglob("*"))
    if path.is_file()
]

# imageio resolves its version through importlib.metadata at import time. Its
# plugin/resource hook alone does not collect that distribution metadata.
media_metadata = copy_metadata("imageio") + copy_metadata("imageio-ffmpeg")
mesh_bundle = runpy.run_path(str(repository / "distribution/mesh_filter_bundle.py"))
mesh_package, mesh_modules = mesh_bundle["mesh_package"]()
mesh_metadata = copy_metadata("pymeshlab")
mesh_binaries = []
if entrypoint_platform == "windows":
    mesh_binaries = mesh_bundle["windows_binaries"](mesh_package)
    mesh_metadata += copy_metadata("msvc-runtime")

# savefig selects file backends dynamically; scanning matplotlib.use("Agg")
# misses PDF/SVG exports even when the interactive canvas starts successfully.
matplotlib_hooks = {"matplotlib": {"backends": ["QtAgg", "Agg", "PDF", "SVG"]}}

# The post-build SBOM and installer-plan tools run from source after the frozen
# bundle has been verified. Their implementations and third-party builder
# dependencies must not become part of any runtime executable merely because
# the clean-runner job installs the ``sbom-builder`` extra before PyInstaller.
builder_only_module_prefixes = (
    "boolean",
    "cyclonedx",
    "defusedxml",
    "diffeoforge.desktop.inno_portable_toolchain_evidence",
    "diffeoforge.desktop.inno_signature_evidence",
    "diffeoforge.desktop.inno_toolchain_evidence",
    "diffeoforge.desktop.installer_build_evidence",
    "diffeoforge.desktop.installer_installation_evidence",
    "diffeoforge.desktop.installer_plan",
    "diffeoforge.desktop.mesh_filter_evidence",
    "diffeoforge.desktop.sbom",
    "license_expression",
    "packageurl",
    "py_serializable",
    "sortedcontainers",
)


def is_builder_only_module(module_name):
    return any(
        module_name == prefix or module_name.startswith(f"{prefix}.")
        for prefix in builder_only_module_prefixes
    )


def assert_builder_only_modules_absent(analysis, executable_name):
    embedded = sorted(
        module_name
        for module_name, *_ in analysis.pure
        if is_builder_only_module(module_name)
    )
    if embedded:
        raise RuntimeError(
            f"{executable_name} contains builder-only modules: "
            + ", ".join(embedded)
        )


hidden_imports = [
    module_name
    for module_name in collect_submodules("diffeoforge")
    if not is_builder_only_module(module_name)
]
excluded_modules = [
    "pymeshlab",  # private native dependencies and worker-only PYZ below
    "IPython",
    "pip",
    "pytest",
    "tkinter",
    # Deformetrica loads Torch only inside its separate, pinned runtime.
    "torch",
    "torchvision",
    *builder_only_module_prefixes,
]

desktop_analysis = Analysis(
    [str(entrypoints / "diffeoforge_desktop.py")],
    pathex=[str(source)],
    binaries=[],
    datas=schema_data + native_source_data + third_party_data + media_metadata + desktop_data,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig=matplotlib_hooks,
    runtime_hooks=[],
    excludes=excluded_modules,
    noarchive=False,
    optimize=0,
)
assert_builder_only_modules_absent(desktop_analysis, "DiffeoForge")
desktop_pyz = PYZ(desktop_analysis.pure)
desktop_executable = executable(
    desktop_pyz,
    desktop_analysis.scripts,
    [],
    exclude_binaries=True,
    name="DiffeoForge",
    icon=desktop_icon,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

worker_analysis = Analysis(
    [str(entrypoints / "diffeoforge_worker.py")],
    pathex=[str(source)],
    binaries=mesh_binaries,
    datas=schema_data + native_source_data + mesh_metadata,
    # This executable exclusively handles mesh requests. PySide's startup
    # hook loads Qt 6 before the entry point, colliding with MeshLab's Qt 5.
    hiddenimports=[],
    hookspath=[],
    hooksconfig=matplotlib_hooks,
    runtime_hooks=[],
    excludes=[*excluded_modules, "PySide6", "shiboken6", "matplotlib", "vtkmodules"],
    noarchive=False,
    optimize=0,
)
assert_builder_only_modules_absent(worker_analysis, "DiffeoForgeWorker")
if any(name.startswith("pyi_rth_pyside") for name, *_ in worker_analysis.scripts):
    raise RuntimeError("The mesh worker must not initialize PySide")
worker_pyz = PYZ(worker_analysis.pure, mesh_modules)
worker_executable = executable(
    worker_pyz,
    worker_analysis.scripts,
    [],
    exclude_binaries=True,
    name="DiffeoForgeWorker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

reference_worker_analysis = Analysis(
    [str(entrypoints / "diffeoforge_reference_worker.py")],
    pathex=[str(source)],
    binaries=[],
    datas=schema_data + native_source_data,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig=matplotlib_hooks,
    runtime_hooks=[],
    excludes=excluded_modules,
    noarchive=False,
    optimize=0,
)
assert_builder_only_modules_absent(
    reference_worker_analysis, "DiffeoForgeReferenceWorker"
)
reference_worker_pyz = PYZ(reference_worker_analysis.pure)
reference_worker_executable = executable(
    reference_worker_pyz,
    reference_worker_analysis.scripts,
    [],
    exclude_binaries=True,
    name="DiffeoForgeReferenceWorker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

reference_preparation_worker_analysis = Analysis(
    [str(entrypoints / "diffeoforge_reference_preparation_worker.py")],
    pathex=[str(source)],
    binaries=[],
    datas=schema_data + native_source_data,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig=matplotlib_hooks,
    runtime_hooks=[],
    excludes=excluded_modules,
    noarchive=False,
    optimize=0,
)
assert_builder_only_modules_absent(
    reference_preparation_worker_analysis,
    "DiffeoForgeReferencePreparationWorker",
)
reference_preparation_worker_pyz = PYZ(reference_preparation_worker_analysis.pure)
reference_preparation_worker_executable = executable(
    reference_preparation_worker_pyz,
    reference_preparation_worker_analysis.scripts,
    [],
    exclude_binaries=True,
    name="DiffeoForgeReferencePreparationWorker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

# The Windows setuptools runtime hook queries WMI before the worker entry point.
# Keep build-time packaging libraries out of the long-lived execution process.
reference_execution_excludes = excluded_modules
if entrypoint_platform == "windows":
    reference_execution_excludes = [*excluded_modules, "setuptools", "pkg_resources"]

reference_execution_worker_analysis = Analysis(
    [str(entrypoints / "diffeoforge_reference_execution_worker.py")],
    pathex=[str(source)],
    binaries=[],
    datas=schema_data + native_source_data,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig=matplotlib_hooks,
    runtime_hooks=[],
    excludes=reference_execution_excludes,
    noarchive=False,
    optimize=0,
)
assert_builder_only_modules_absent(
    reference_execution_worker_analysis,
    "DiffeoForgeReferenceExecutionWorker",
)
if entrypoint_platform == "windows" and any(
    name == "pyi_rth_setuptools" for name, *_ in reference_execution_worker_analysis.scripts
):
    raise RuntimeError("Windows reference execution must not run the setuptools startup hook")
reference_execution_worker_pyz = PYZ(reference_execution_worker_analysis.pure)
reference_execution_worker_executable = executable(
    reference_execution_worker_pyz,
    reference_execution_worker_analysis.scripts,
    [],
    exclude_binaries=True,
    name="DiffeoForgeReferenceExecutionWorker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

bundle = COLLECT(
    desktop_executable,
    worker_executable,
    reference_worker_executable,
    reference_preparation_worker_executable,
    reference_execution_worker_executable,
    desktop_analysis.binaries,
    desktop_analysis.datas,
    worker_analysis.binaries,
    worker_analysis.datas,
    reference_worker_analysis.binaries,
    reference_worker_analysis.datas,
    reference_preparation_worker_analysis.binaries,
    reference_preparation_worker_analysis.datas,
    reference_execution_worker_analysis.binaries,
    reference_execution_worker_analysis.datas,
    strip=False,
    upx=False,
    name="DiffeoForge",
)
