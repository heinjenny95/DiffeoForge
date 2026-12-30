"""Windows executable metadata for the desktop and supervised workers."""

from packaging.version import Version


def version_numbers(version: str) -> tuple[int, int, int, int]:
    """Keep the private build counter in the fourth Windows version field."""
    parsed = Version(version)
    if len(parsed.release) != 3 or parsed.epoch or parsed.local or parsed.is_postrelease:
        raise ValueError(f"Unsupported Windows package version: {version!r}")
    major, minor, patch = parsed.release
    revision = parsed.dev if parsed.dev is not None else parsed.pre[1] if parsed.pre else 0
    numbers = major, minor, patch, revision
    if max(numbers) > 65535:
        raise ValueError(f"Windows version fields must fit in 16 bits: {version!r}")
    return numbers


def executable_version(name: str, version: str, label: str):
    from PyInstaller.utils.win32 import versioninfo as win

    numbers = version_numbers(version)
    strings = {
        "CompanyName": "DiffeoForge contributors",
        "FileDescription": f"{name} {label}",
        "FileVersion": version,
        "InternalName": name,
        "OriginalFilename": f"{name}.exe",
        "ProductName": "DiffeoForge",
        "ProductVersion": version,
    }
    table = win.StringTable(
        "040904B0", [win.StringStruct(key, value) for key, value in strings.items()]
    )
    return win.VSVersionInfo(
        ffi=win.FixedFileInfo(
            filevers=numbers,
            prodvers=numbers,
            flags=2 if Version(version).is_prerelease else 0,  # VS_FF_PRERELEASE
        ),
        kids=[
            win.StringFileInfo([table]),
            win.VarFileInfo([win.VarStruct("Translation", [0x0409, 1200])]),
        ],
    )
