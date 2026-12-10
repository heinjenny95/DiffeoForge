from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest


def test_hard_process_exit_releases_private_run_lease(tmp_path: Path) -> None:
    from diffeoforge.private_runs import _acquire_nonblocking_lock, _LeaseHeld, _release_lock

    path = tmp_path / "projection.lease"
    path.write_bytes(b"0")
    ready = tmp_path / "ready"
    code = """
import os
import sys
from pathlib import Path
from diffeoforge.private_runs import _acquire_nonblocking_lock

with Path(sys.argv[1]).open("r+b", buffering=0) as handle:
    _acquire_nonblocking_lock(handle)
    Path(sys.argv[2]).touch()
    sys.stdin.buffer.read(1)
    os._exit(7)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", code, str(path), str(ready)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready.is_file() and process.poll() is None:
            if time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        diagnostic = ""
        if process.poll() is not None and process.stderr is not None:
            diagnostic = process.stderr.read()
        assert ready.is_file(), diagnostic
        with path.open("r+b", buffering=0) as handle:
            with pytest.raises(_LeaseHeld):
                _acquire_nonblocking_lock(handle)
            process.communicate(input="x", timeout=10)
            assert process.returncode == 7
            _acquire_nonblocking_lock(handle)
            _release_lock(handle)
    finally:
        if process.poll() is None:
            if process.stdin is not None:
                process.stdin.close()
            process.wait(timeout=10)


def test_private_run_module_imports_without_optional_numerical_or_qt_modules(
    tmp_path: Path,
) -> None:
    code = (
        "import sys; import diffeoforge.private_runs; "
        "assert 'torch' not in sys.modules; assert 'PySide6' not in sys.modules"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
