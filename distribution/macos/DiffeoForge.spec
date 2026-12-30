"""Native macOS bundle of the GUI and its supervised sibling workers."""
import os
import platform
import runpy
from pathlib import Path

repository = Path(SPEC).resolve().parents[2]
package = repository / "src/diffeoforge"
mac_version = runpy.run_path(str(package / "_macos_version.py"))["mac_version"]
mac_identity = mac_version(runpy.run_path(str(package / "__init__.py"))["__version__"])
os.environ["DIFFEOFORGE_BUILD_ENTRYPOINT_PLATFORM"] = "macos"
shared_spec = repository / "distribution/windows/DiffeoForge.spec"
exec(compile(shared_spec.read_text(encoding="utf-8"), str(shared_spec), "exec"))
application = BUNDLE(
    bundle,
    name="DiffeoForge.app",
    icon=str(asset_directory / "app-icon.icns"),
    bundle_identifier="org.diffeoforge.desktop",
    version=mac_identity.build,
    info_plist={
        "CFBundleShortVersionString": mac_identity.short,
        "CFBundleVersion": mac_identity.build,
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        "LSMinimumSystemVersion": "15.0",
    },
)
mesh_bundle["install_mac_filters"](mesh_package, platform.machine(), application.name)
