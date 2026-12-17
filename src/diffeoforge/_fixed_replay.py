"""One supervised WSL interpreter for sequential fixed replays of one qualification."""

from __future__ import annotations

import json
import os
import queue
import secrets
import subprocess
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

_SESSION = ContextVar("regional_fixed_replays", default=None)

# Keep the original CLI, fresh XML parsing, model creation and native integrator
# on every request. No model, point array, trajectory or QC decision is shared.
# The controlling pipe is also the parent-death signal during native computation.
_BOOT = r"""
import importlib, json, os, queue, sys, threading
def redirect(folder):
    for fd, name in [(1, "stdout.log"), (2, "stderr.log")]:
        with open(os.path.join(folder, name), "xb") as stream:
            os.dup2(stream.fileno(), fd)
def watch_parent():
    try:
        with os.fdopen(0, "rb", buffering=0, closefd=False) as pipe:
            for line in pipe:
                requests.put(json.loads(line))
    finally:
        os._exit(130)
try:
    replies = os.dup(1)
    redirect(".")
    requests = queue.Queue()
    threading.Thread(target=watch_parent, daemon=True).start()
    os.environ["DF_PILOT_TIMEPOINTS"] = "0"
except BaseException:
    import traceback
    traceback.print_exc()
    os._exit(1)
"""
_LOOP = r"""
try:
    import gc, logging
    from deformetrica.__main__ import main
    base = os.path.realpath(os.environ["DF_REPLAY_ROOT"])
    threads = os.environ["OMP_NUM_THREADS"]
    original = os.getcwd()
    number = 0
    if sys.argv[1:6] != ["compute", "engine/model.xml", "-p",
                         "engine/optimization_parameters.xml", "--output=output"]:
        raise RuntimeError("Unexpected fixed replay command")
    while True:
        request = requests.get()
        if request is None:
            os._exit(0)
        relative, count, ordered_grid, token = request
        folder = os.path.join(base, relative)
        if (os.path.realpath(folder) != folder or os.path.commonpath([base, folder]) != base
                or folder == base or (not number and folder != original)
                or type(count) is not int or count < 2 or type(ordered_grid) is not bool):
            raise ValueError("Invalid fixed replay request")
        os.chdir(folder)
        if number:
            redirect(".")
        number += 1
        os.environ["DF_PILOT_TIMEPOINTS"] = str(count)
        os.environ["OMP_NUM_THREADS"] = threads
        print("Fixed replay %d in this qualification process" % number, flush=True)
        if main() not in (0, None):
            raise RuntimeError("Fixed Shooting failed")
        gc.collect()
        for handler in list(logging.root.handlers):
            logging.root.removeHandler(handler)
            handler.close()
        sys.stdout.flush()
        sys.stderr.flush()
        os.write(replies, b"\nDF_REPLAY_OK " + token.encode("ascii") + b"\n")
except BaseException:
    import traceback
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
"""


def session_adapter(geodesic):
    return _BOOT + geodesic + _LOOP


def active_session(config, seed, destination, precision, use_rk2):
    session = _SESSION.get()
    if session is None or os.name != "nt":
        return None
    runtime = config["runtime"]
    launcher = runtime["launcher"]
    if (launcher["type"] != "wsl" or not launcher["executable"].endswith("/deformetrica")
            or runtime["device"] != "cuda" or runtime["kernel_backend"] != "keops"
            or precision != "float64" or use_rk2 is not True or len(seed["subject_labels"]) != 1
            or not destination.resolve().is_relative_to(session.root)):
        return None
    return session


@contextmanager
def qualification_replays(root):
    session = _Session(root)
    token = _SESSION.set(session)
    try:
        yield
    except BaseException:
        session.close(interrupt=True)
        raise
    else:
        session.close()
    finally:
        _SESSION.reset(token)


def _read_replies(stream, replies):
    try:
        while line := stream.readline(4096):
            if line.startswith(b"DF_REPLAY_"):
                replies.put(line.strip())
    finally:
        replies.put(None)


class _Session:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.process = self.job = self.identity = None

    def _start(self, command, cwd):
        from diffeoforge.backends.deformetrica_reference import _windows_to_wsl
        from diffeoforge.desktop.windows_job import WindowsKillOnCloseJob

        argv = list(command.argv)
        pos = argv.index("engine/model.xml") - 2
        argv[pos:pos] = [
            "PYTHONPATH=" + _windows_to_wsl(Path(command.working_directory) / "engine"),
            "DF_REPLAY_ROOT=" + _windows_to_wsl(self.root), "PYTHONDONTWRITEBYTECODE=1",
        ]
        self.job = WindowsKillOnCloseJob()
        self.process = subprocess.Popen(
            argv, cwd=cwd, env={**os.environ, **command.environment},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            **hidden_windows_process_kwargs(),
        )
        self.job.assign(self.process)
        self.replies = queue.Queue()
        threading.Thread(target=_read_replies, args=(self.process.stdout, self.replies),
                         daemon=True).start()

    def compute(self, command, cwd, destination, count, ordered, cancelled, progress):
        relative = destination.resolve().relative_to(self.root).as_posix()
        if cancelled():
            raise InterruptedError("Fixed-model qualification cancelled; saved fits retained")
        # A change in the validated runtime, flags, GPU, threads or distribution
        # requires a fresh interpreter. Only the exact numerical cwd can vary.
        argv = list(command.argv)
        argv[argv.index("--cd") + 1] = None
        identity = (argv, command.environment, cwd)
        if identity != self.identity:
            self.close()
            self._start(command, cwd)
            self.identity = identity
        token = secrets.token_hex(16)
        packet = json.dumps([relative, count, ordered, token]).encode("ascii") + b"\n"
        try:
            self.process.stdin.write(packet)
            self.process.stdin.flush()
            while True:
                if cancelled():
                    raise InterruptedError("Fixed-model check cancelled; saved fits retained")
                progress()
                try:
                    line = self.replies.get(timeout=.1)
                except queue.Empty:
                    if self.process.poll() is None:
                        continue
                    break
                if line == b"DF_REPLAY_OK " + token.encode("ascii"):
                    return
                break
        except BrokenPipeError:
            pass
        raise ValueError(f"Fixed-model Shooting failed; see {destination / 'stderr.log'}")

    def close(self, *, interrupt=False):
        process, job = self.process, self.job
        self.process = self.job = self.identity = None
        try:
            if process is not None:
                try:
                    if not interrupt:
                        process.stdin.write(b"null\n")
                        process.stdin.flush()
                        if process.wait(timeout=10):
                            raise ValueError("Fixed replay worker did not finish cleanly")
                finally:
                    try:
                        process.stdin.close()  # EOF stops the Linux worker even mid-replay.
                    except BrokenPipeError:
                        pass
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        process.wait(timeout=10)
        finally:
            if job:
                job.close()
            if process is not None:
                process.stdout.close()
