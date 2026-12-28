"""Synthetic, independent backend for the process ownership tests."""

import hashlib
import json
import os
import sys
import time
from pathlib import Path

_WINDOWS = sys.platform == "win32"
_POLL = 0.02


def wait_for_cancel(command, token, release):
    deadline = time.monotonic() + 90
    # On Windows os.replace can expose the new name before the rename handle
    # allows readers. Bound sharing retries separately from waiting for publication.
    retries = 10 if _WINDOWS else 0
    while True:
        if release.exists():
            sys.exit("test aborted")
        if time.monotonic() >= deadline:
            raise TimeoutError(command)
        try:
            data = command.read_bytes()
        except FileNotFoundError:
            pass
        except PermissionError:
            if not retries:
                raise
            retries -= 1
        else:
            break
        time.sleep(_POLL)

    if json.loads(data) != {"operation": "cancel", "token": token.decode()}:
        raise ValueError("Cancellation does not match this launch")


def main():
    run = Path.cwd()
    token = Path("logs/backend-control-token").read_bytes()
    (run.parent / f"{run.name}-launch-{os.getpid()}").write_bytes(token)
    Path("output/deformetrica-state.p").write_bytes(b"checkpoint-" + token)
    print("running", flush=True)

    stop = sys.argv[2] == "cancel"
    if stop:
        release = run.parent / "release"
        wait_for_cancel(Path("logs/backend-cancel.json"), token, release)
        print("stopping", flush=True)
        deadline = time.monotonic() + 90
        while not release.exists():
            if time.monotonic() >= deadline:
                raise TimeoutError(release)
            time.sleep(_POLL)

    Path("logs/backend-control.json").write_text(json.dumps({
        "state": "stopped" if stop else "completed", "session_empty": True,
        "token_sha256": hashlib.sha256(token).hexdigest(), "boot_id": "synthetic",
        "identity": {"start_ticks": 1}, "command_received": stop,
    }))


if __name__ == "__main__":
    main()
