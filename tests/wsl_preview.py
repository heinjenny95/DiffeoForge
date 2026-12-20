"""Simulate the Windows host for WSL command previews without starting a launcher."""

from pathlib import PureWindowsPath
from types import SimpleNamespace

from diffeoforge.backends import deformetrica_reference as backend


def simulate_wsl_preview(monkeypatch, tmp_path):
    def which(command):
        assert command == "wsl.exe"
        return command

    def windows_directory(path, *, follow_symlinks):
        directory = path.resolve() if follow_symlinks else path.absolute()
        return PureWindowsPath("C:/tests", *directory.relative_to(tmp_path.resolve()).parts)

    # Keep real OS modules, filesystem staging, path translation and command building intact.
    monkeypatch.setattr(backend, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(backend, "shutil", SimpleNamespace(which=which))
    if not tmp_path.drive.endswith(":"):
        monkeypatch.setattr(backend, "_command_run_directory", windows_directory)
