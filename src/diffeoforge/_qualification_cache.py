"""Disposable, per-user receipts for interrupted regional checks, never QC decisions."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from diffeoforge import __version__
from diffeoforge._mesh_filter_location import mesh_filter_location
from diffeoforge.mesh import sha256_file

_ACTIVE = ContextVar("regional_qualification_cache", default=None)
_LIMIT = 16 * 1024 * 1024


def current_cache():
    return _ACTIVE.get()


def _read(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        return None
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    return data if len(data) <= limit else None


def _secret(folder):
    path = folder / "local.key"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "wb") as stream:
            stream.write(secrets.token_bytes(32))
    key = _read(path, 32)
    if not key or len(key) != 32:
        raise ValueError("No complete local cache key")
    return key


def _worker_identity():
    from importlib.metadata import version

    worker = mesh_filter_location()
    # PyInstaller ships the native filters outside the executable. Read their
    # version without loading the plugins into the supervising process.
    runtime = version("pymeshlab")
    if not runtime:
        raise ValueError("Missing PyMeshLab version")
    return (runtime, sha256_file(worker.artifact))


class _Cache:
    def __init__(self, directory, scope, key, progress):
        self.directory = directory
        self.scope = scope
        self.key = key
        self.progress = progress
        self.hits = {"contacts": 0, "shoot": 0}
        self._memory = {}

    def _name(self, namespace, key):
        return hashlib.sha256(json.dumps([self.scope, namespace, key]).encode()).hexdigest()

    def load(self, namespace, key):
        name = self._name(namespace, key)
        if name in self._memory:
            return self._memory[name]
        if self.directory is None:
            return None
        try:
            record = _read(self.directory / name, _LIMIT + 32)
        except OSError:
            return None
        if not record or len(record) < 32:
            return None
        signature, data = record[:32], record[32:]
        expected = hmac.digest(self.key, name.encode() + data, "sha256")
        return data if hmac.compare_digest(signature, expected) else None

    def save(self, namespace, key, payload):
        if len(payload) > _LIMIT:
            return
        name = self._name(namespace, key)
        if self.directory is None:
            self._memory[name] = payload
            return
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as stream:
                temp = Path(stream.name)
                stream.write(hmac.digest(self.key, name.encode() + payload, "sha256"))
                stream.write(payload)
            os.replace(temp, self.directory / name)
        except OSError:
            self._memory[name] = payload
            if temp is not None:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass


@contextmanager
def qualification_cache(root, run, candidate_id, progress=None):
    """Keep receipts outside projects. Missing bindings disable cross-attempt reuse."""
    from diffeoforge.desktop.recent_projects import default_store_path

    try:
        root, run = Path(root).resolve(), Path(run).resolve()
        scope = json.dumps([
            "regional-qc-v1", __version__, _worker_identity(), str(root), str(run),
            str(candidate_id), sha256_file(root / "study.json"), sha256_file(run / "manifest.json"),
            sha256_file(run / "result.json"), sha256_file(run / "output-inventory.json"),
        ])
        folder = default_store_path().parent / "cache" / "regional-checks-v1"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
            raise ValueError("Linked cache directory")
        cache = _Cache(folder, scope, _secret(folder), progress)
    except (OSError, ValueError, ImportError, RuntimeError):
        cache = _Cache(None, None, None, progress)
    token = _ACTIVE.set(cache)
    try:
        yield cache
    finally:
        _ACTIVE.reset(token)
