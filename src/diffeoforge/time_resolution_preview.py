"""Read-only notices for the three fixed-state integrations of a pilot fit."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Endpoint:
    path: Path
    identity: tuple[int, ...]
    verified_sha256: str | None = field(default=None, compare=False)

    @staticmethod
    def capture(path: Path, verified_sha256=None) -> Endpoint:
        info = path.stat()
        return Endpoint(path, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns),
                        verified_sha256)


@dataclass(frozen=True)
class ResolutionSample:
    root: Path
    candidate_id: str
    counts: tuple[int, ...]
    labels: tuple[str, ...]
    # One row per completed grid, in the seed's exact subject order.
    endpoints: tuple[tuple[Endpoint, ...], ...]


def publish(callback, root, candidate_id, counts, labels, grids):
    """Emit immutable input identities, never mesh data or a scientific decision."""
    if callback is None:
        return
    try:
        labels = tuple(labels)
        counts = tuple(counts)
        if not labels or len(set(labels)) != len(labels) or len(counts) != 3:
            return
        rows = tuple(
            tuple(Endpoint.capture(grids[count][label]) for label in labels)
            for count in counts[:len(grids)]
        )
        callback(ResolutionSample(root, candidate_id, counts, labels, rows))
    except Exception:
        # Display preparation and viewer lifetime cannot veto a numerical check.
        return


def publish_saved(callback, snapshot, source, receipt):
    """Re-use the receipt-bound grids when the fixed check has already run."""
    if callback is None:
        return
    try:
        from diffeoforge.config import load_config

        root = snapshot.study_directory
        n = int(load_config(source.config_path)["model"]["deformation"]["timepoints"])
        counts = (n, 2 * n - 1, 4 * n - 3)
        names = (s.filename for s in snapshot.plan.selected_pilot_subjects)
        labels = tuple(sorted(names, key=Path))
        # evidence() already verified every receipt hash. Only the displayed
        # specimen needs another read, done in the viewer's background loader.
        artifacts = receipt["artifacts"]

        def endpoint(n, index):
            name = "Shooting" if len(labels) == 1 else f"Shooting_{index}"
            suffix = f"/{n}/output/{name}__grid.json"
            grid, = [path for path in artifacts if path.endswith(suffix)]
            path = Path(grid).parent / (name + "__endpoint.vtk")
            precise = path.parent.parent / "endpoints" / path.name
            if precise.as_posix() in artifacts:
                path = precise
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Invalid cached endpoint path")
            return Endpoint.capture(root / path, artifacts[path.as_posix()])

        rows = tuple(tuple(endpoint(n, i) for i in range(len(labels))) for n in counts)
        callback(ResolutionSample(root, source.candidate_id, counts, labels, rows))
    except Exception:
        # Legacy receipts without identifiable grids still retain their original meaning.
        return
