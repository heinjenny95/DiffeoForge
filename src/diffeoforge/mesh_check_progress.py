"""Report mesh boundaries within one caller's verification, without an extra scan."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MeshCheck:
    phase: str
    completed: int
    total: int
    name: str
    checking: bool


_observer: ContextVar[Callable[[MeshCheck], None] | None] = ContextVar(
    "mesh_check_observer", default=None
)


@contextmanager
def observe_mesh_checks(callback: Callable[[MeshCheck], None]) -> Iterator[None]:
    """Bind the callback to this operation, including any nested evidence readers."""
    token = _observer.set(callback)
    try:
        yield
    finally:
        _observer.reset(token)


def mesh_check(phase, completed, total, path, *, checking):
    observer = _observer.get()
    if observer is not None:
        observer(MeshCheck(phase, completed, total, Path(path).name, checking))


def checking(items, phase, *, name=lambda path: path):
    """Emit completion only after a successful iteration of the verification loop."""
    if _observer.get() is None:
        yield from items
        return
    total = len(items)
    for index, item in enumerate(items):
        path = name(item)
        mesh_check(phase, index, total, path, checking=True)
        yield item
        mesh_check(phase, index + 1, total, path, checking=False)
