"""Nonblocking, crash-released ownership of a single immutable reference run."""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

from diffeoforge.config import ConfigurationError
from diffeoforge.private_runs import _acquire_nonblocking_lock, _LeaseHeld
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs


@contextmanager
def _windows_lease(identity: os.stat_result) -> Iterator[int]:
    """A named event lives until the last handle closes, even across driver death."""
    from ctypes import wintypes

    # A byte-range lock would be released on process death despite handle
    # inheritance. Use the existing journal's volume and file ID across aliases.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateEventW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    name = f"Global\\DiffeoForge-Run-{identity.st_dev:x}-{identity.st_ino:x}"
    ctypes.set_last_error(0)
    handle = create(None, True, False, name)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            raise _LeaseHeld
        yield handle
    finally:
        close(handle)


@contextmanager
def claim_run(directory: Path | str) -> Iterator[int]:
    """Claim the pre-existing lifecycle journal without creating or changing any file."""
    path = Path(directory).expanduser() / "events.jsonl"
    if path.is_symlink() or not path.is_file():
        raise ConfigurationError(f"Run event log is missing or symbolic: {path}")
    with ExitStack() as stack:
        try:
            journal = stack.enter_context(path.open("rb"))
            if os.name == "nt":
                handle = stack.enter_context(_windows_lease(os.fstat(journal.fileno())))
            else:
                _acquire_nonblocking_lock(journal)
                # Close, never LOCK_UN: the inherited file description must keep
                # its flock until both the driver and the backend have exited.
                handle = journal.fileno()
        except _LeaseHeld as error:
            raise ConfigurationError(
                f"Run is already in use by another execution, recovery or resume: {path.parent}"
            ) from error
        except OSError as error:
            raise ConfigurationError(f"Cannot lock run {path.parent}: {error}") from error
        yield handle


@contextmanager
def inherit_ownership(handles: list[int], options: dict[str, Any]) -> Iterator[None]:
    """Pass only this launch's leases through Popen's explicit inheritance list."""
    if os.name != "nt":
        options["pass_fds"] = tuple(handles)
        yield
        return
    startup = options["startupinfo"]
    startup.lpAttributeList = {"handle_list": handles}
    try:
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        yield
    finally:
        for handle in handles:
            os.set_handle_inheritable(handle, False)


def wsl_stopped(distribution: str) -> bool:
    """Prove a known guest is offline after a crash without starting it."""
    from diffeoforge.reference_runtime import (
        _decode_windows_output,
        _run_wsl,
        installed_wsl_distributions,
    )

    known = {name.casefold() for name in installed_wsl_distributions()}
    if distribution.casefold() not in known:
        return False
    try:
        result = _run_wsl(["--list", "--running", "--quiet"], timeout=5)
        output = _decode_windows_output(result.stdout)
    except (OSError, subprocess.TimeoutExpired):
        return False
    names = {line.strip().strip("\x00").casefold() for line in output.splitlines()}
    names.discard("")
    return (
        result.returncode == 0 and "\ufffd" not in output
        and names <= known and distribution.casefold() not in names
    )


def require_container_stopped(run: Path) -> None:
    """A Docker client can exit while the daemon still owns the bind mount."""
    from diffeoforge.backends.deformetrica_reference import CONTAINER_WORKING_DIRECTORY

    def query(*args):
        return subprocess.run(
            ["docker", *args], check=True, capture_output=True, timeout=5,
            **hidden_windows_process_kwargs(),
        ).stdout.decode("utf-8")

    work = CONTAINER_WORKING_DIRECTORY
    try:
        ids = query("ps", "--no-trunc", "--quiet", "--filter", f"volume={work}").split()
        if not ids:
            return
        if any(not re.fullmatch("[0-9a-f]{64}", name) for name in ids):
            raise ValueError("Invalid container identity")
        mounts = query("inspect", "--type", "container", "--format", "{{json .Mounts}}", *ids)
        if len(mounts.splitlines()) != len(ids):
            raise ValueError("Missing container mount list")
        for line in mounts.splitlines():
            sources = [m["Source"] for m in json.loads(line) if m["Destination"] == work]
            if len(sources) != 1 or not sources[0]:
                raise ValueError("Unverified container mount")
            source = sources[0]
            # Docker Desktop can report a Linux guest alias of a Windows drive.
            if os.name == "nt":
                source = re.sub(r"^/(?:run/desktop/mnt/host|host_mnt|mnt/host|mnt)/([a-zA-Z])/",
                                r"\1:/", source)
            path = Path(source)
            if not path.is_absolute() or path.resolve() == run:
                raise ValueError("A container may still be writing to this run")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        raise ConfigurationError(
            f"Cannot verify container shutdown for {run}. Check the original Docker engine."
        ) from error
