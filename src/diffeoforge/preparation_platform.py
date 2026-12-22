"""Preserve the interpreter's Windows label in fingerprinted preparation plans."""

import platform
import sys

# Read only the interpreter's release names. Calling win32_ver() or uname()
# would also start WMI queries. Labels (including Server 2025) vary even
# between Python patch releases and are part of the plan fingerprint.
_CLIENTS = getattr(platform, "_WIN32_CLIENT_RELEASES", ())
_SERVERS = getattr(platform, "_WIN32_SERVER_RELEASES", ())


def _windows_release(version: tuple[int, int, int], product_type: int) -> str:
    # Keep a numeric build and product family if no release name is available.
    fallback = "Client" if product_type == 1 else "Server"
    if isinstance(_CLIENTS, dict):
        # Python 3.11 uses major/minor keys and defaults to the client name.
        key = version[:2]
        family = (version[0], None)
        if product_type == 3 and isinstance(_SERVERS, dict):
            label = _SERVERS.get(key) or _SERVERS.get(family)
            if label:
                return label
        return _CLIENTS.get(key) or _CLIENTS.get(family) or fallback

    releases = _CLIENTS if product_type == 1 else _SERVERS
    return next((name for minimum, name in releases if version >= minimum), fallback)


def planner_platform() -> str:
    """Identify the planning host without starting WMI on Windows."""
    if sys.platform != "win32":
        return platform.platform()

    win = sys.getwindowsversion()
    # The kernel DLL's platform_version can differ from the OS build. Run
    # manifests deliberately use a separate, existing kernel/architecture field.
    version = (win.major, win.minor, win.build)
    release = _windows_release(version, win.product_type)
    pack = f"SP{win.service_pack_major}"
    if win.service_pack_minor and not isinstance(_CLIENTS, dict):
        pack += f".{win.service_pack_minor}"
    return f"Windows-{release}-{win.major}.{win.minor}.{win.build}-{pack}"
