"""Expose only the adjacent, explicitly packaged reference executable."""
import os
import subprocess
import sys
from pathlib import Path


def configure_runtime_path():
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return
    contents = Path(sys.executable).resolve().parents[1]
    native = contents / "Resources/ReferenceRuntime/bin"
    if (native / "deformetrica").is_file():
        os.environ["PATH"] = str(native) + os.pathsep + os.environ.get("PATH", "")
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"


def offer_compiler_setup():
    """Offer Apple's installer before a first fit, without blocking results access."""
    if sys.platform != "darwin" or not getattr(sys, "frozen", False) or len(sys.argv) != 1:
        return
    try:
        # Check the selection before invoking xcrun, which may prompt on its own.
        for args in (["/usr/bin/xcode-select", "--print-path"],
                     ["/usr/bin/xcrun", "--find", "clang++"]):
            if subprocess.run(args, capture_output=True, timeout=10).returncode:
                break
        else:
            return
        prompt = (
            'display dialog "DiffeoForge needs Apple Command Line Tools to calculate fits. '
            'Open the Apple installer now? Wait for installation to finish before starting '
            'a pilot. You can still view saved results." with title "DiffeoForge" '
            'buttons {"Later", "Open Installer"} default button "Open Installer" '
            'cancel button "Later"'
        )
        answer = subprocess.run(["/usr/bin/osascript", "-e", prompt], capture_output=True)
        if answer.returncode == 0:
            offered = subprocess.run(
                ["/usr/bin/xcode-select", "--install"], capture_output=True, timeout=30
            )
            if offered.returncode:
                subprocess.run([
                    "/usr/bin/osascript", "-e",
                    'display alert "Apple setup could not start" message '
                    '"Check Software Update or ask your administrator to install '
                    'Command Line Tools for Xcode. Reopen DiffeoForge afterwards."',
                ], capture_output=True)
    except (OSError, subprocess.TimeoutExpired):
        # Managed Macs may block these commands. Results must remain accessible.
        return

