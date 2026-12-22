"""Private native dependencies of the isolated PyMeshLab 2025.7.post1 worker."""

import importlib.metadata
import importlib.util
import shutil
from pathlib import Path

FILTERS = ("meshing", "sampling", "select")
QT_FRAMEWORKS = ("QtCore", "QtGui", "QtNetwork", "QtOpenGL", "QtWidgets", "QtXml")


def mesh_package():
    if importlib.metadata.version("pymeshlab") != "2025.7.post1":
        raise RuntimeError("Unexpected PyMeshLab version. Check the desktop requirements.")
    root = Path(importlib.util.find_spec("pymeshlab").origin).parent
    # Keep the Python wrappers in the mesh worker's PYZ only. The general
    # PyInstaller hook would pull in unrelated plugins and a second Qt tree
    # for every executable that can submit mesh work.
    modules = [
        ("pymeshlab" + suffix, str(root / filename), "PYMODULE")
        for suffix, filename in (
            ("", "__init__.py"), (".replacer", "replacer.py"),
            (".polyscope_functions", "polyscope_functions.py"),
        )
    ]
    return root, modules


def _native_files(root, paths):
    for name in paths:
        path = root / name
        if not path.is_file():
            raise FileNotFoundError(f"Missing PyMeshLab worker dependency: {name}")
        yield path


def windows_binaries(root):
    # Include the imported extension and the three plugins loaded dynamically
    # by MeshLab. Keep the Qt 5 DLLs adjacent to the extension as in the wheel.
    extension, = root.glob("pmeshlab.*.pyd")
    names = [
        extension.name, "meshlab-common.dll", "external-glew.dll",
        "Qt5Core.dll", "Qt5Gui.dll", "Qt5OpenGL.dll", "Qt5Widgets.dll", "Qt5Xml.dll",
        *(f"lib/plugins/filter_{name}.dll" for name in FILTERS),
    ]
    binaries = [(str(p), str(Path("pymeshlab") / p.relative_to(root).parent))
                for p in _native_files(root, names)]
    # OpenMP is a runtime dependency of the Windows wheel. Use its recorded
    # installation, even when the build host has a system-wide copy.
    runtime = next((p.locate() for p in importlib.metadata.files("msvc-runtime")
                    if p.name.lower() == "vcomp140.dll" and p.locate().is_file()), None)
    if runtime is None:
        raise FileNotFoundError("Missing vcomp140.dll from msvc-runtime")
    return [*binaries, (str(runtime.resolve()), "pymeshlab")]


def mac_native_files(root, machine):
    """The vendor's Mach-O dependencies differ between the two native wheels."""
    if machine not in {"arm64", "x86_64"}:
        raise RuntimeError(f"Unsupported macOS mesh worker architecture: {machine}")
    extension, = root.glob("pmeshlab.*.so")
    libraries = ["meshlab-common", "external-glew", "omp"]
    if machine == "arm64":
        libraries += [
            "glib-2.0.0", "gthread-2.0.0", "intl.8", "md4c.0", "pcre2-16.0",
            "pcre2-8.0", "png16.16", "zstd.1",
        ]
    names = [
        extension.name,
        *(f"PlugIns/libfilter_{name}.so" for name in FILTERS),
        *(f"Frameworks/lib{name}.dylib" for name in libraries),
    ]
    for qt in QT_FRAMEWORKS:
        version = f"Frameworks/{qt}.framework/Versions/5"
        names.extend((f"{version}/{qt}", f"{version}/Resources/Info.plist"))
    return list(_native_files(root, names))


def install_mac_filters(root, machine, app):
    # PyInstaller normalizes linked paths to @rpath/<basename>. For example,
    # Qt 5 and PySide6 would both become @rpath/QtCore. Preserve this wheel's
    # private @loader_path/Frameworks layout and sign the augmented app.
    from PyInstaller.utils.osx import sign_binary

    destination = Path(app) / "Contents/Frameworks/pymeshlab"
    files = mac_native_files(root, machine)
    destination.mkdir()
    for path in files:
        target = destination / path.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        if path.suffix in {".dylib", ".so"}:
            sign_binary(str(target))
    # Wheel installation expands symlinks. Rebuild conventional versioned
    # frameworks to avoid duplicate Qt binaries and broken code signatures.
    for qt in QT_FRAMEWORKS:
        framework = destination / f"Frameworks/{qt}.framework"
        (framework / "Versions/Current").symlink_to("5", target_is_directory=True)
        (framework / qt).symlink_to(f"Versions/Current/{qt}")
        (framework / "Resources").symlink_to("Versions/Current/Resources", target_is_directory=True)
        sign_binary(str(framework))
    sign_binary(str(app), deep=True)
