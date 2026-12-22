"""Vertex correspondence for PCA endpoints and display surfaces."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, eq=False)
class SurfaceTopology:
    """Ordered faces retain winding and vertex IDs independently of coordinates."""

    points: int
    triangles: tuple[tuple[int, int, int], ...] | np.ndarray

    def matches(self, other: SurfaceTopology) -> bool:
        if self.points != other.points:
            return False
        # Avoid materializing two more arrays for large tuple-based file reads.
        if isinstance(self.triangles, tuple) and isinstance(other.triangles, tuple):
            return self.triangles == other.triangles
        return np.array_equal(self.triangles, other.triangles)
