"""Verified display samples and the same frame clock as the saved six-view movies."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from diffeoforge.desktop.axis_shape_view import checked_file
from diffeoforge.desktop.surface_rendering import SurfaceLayer

FPS = 12
SCORES = np.r_[
    np.repeat(-2.0, 8),
    np.linspace(-2, 0, 50),
    np.zeros(12),
    np.linspace(0, 2, 50),
    np.repeat(2.0, 8),
]
SCORES.setflags(write=False)


@dataclass(frozen=True, eq=False)
class AxisMovie:
    pc: int
    center: np.ndarray
    scale: float
    limit: float
    samples: np.ndarray
    indices: np.ndarray
    reference: np.ndarray
    _files: tuple[tuple[Path, Path, dict], ...]

    def verify(self):
        for root, relative, record in self._files:
            checked_file(root, relative, record)

    def layer(self, frame: int) -> SurfaceLayer:
        from matplotlib import colormaps

        if not 0 <= frame < len(SCORES):
            raise IndexError("PC movie frame outside the saved path")
        coordinate = (float(SCORES[frame]) + 2) * 4
        left = min(15, int(coordinate))
        weight = coordinate - left
        vertices = (1 - weight) * self.samples[left] + weight * self.samples[left + 1]
        magnitude = np.linalg.norm(vertices - self.reference, axis=1)
        local = magnitude[self.indices].mean(axis=1)
        colors = colormaps["viridis"](np.clip(local / self.limit, 0, 1), bytes=True)
        vertices_rgb = colormaps["viridis"](np.clip(magnitude / self.limit, 0, 1), bytes=True)
        return SurfaceLayer(vertices, self.indices, face_colors=colors, vertex_colors=vertices_rgb)


def read_axis_movie(directory, records, source_run, sources, pc) -> AxisMovie:
    """Load one PC at a time. Never use fitted shapes in place of its native samples."""
    from diffeoforge.analysis.pca_media_rendering import points, read_mesh, topology

    files = []

    def checked(root, relative, record):
        files.append((root, Path(relative), dict(record)))
        return checked_file(*files[-1])

    def display(name):
        return checked(directory, name, records[name])

    def source(name):
        matches = [r for r in sources if Path(r["path"]).name == name]
        if len(matches) != 1:
            raise ValueError(f"Expected one saved PC source for {name}")
        relative = Path(matches[0]["path"]).relative_to(source_run)
        return read_mesh(checked(source_run, relative, matches[0]))

    render = json.loads(display("rendering.json").read_bytes())
    receipt = json.loads(display("native-display-samples/samples.json").read_bytes())
    components = receipt["components"]
    if (
        receipt["return_code"] != 0
        or components != render["components"]
        or components != sorted(set(components))
        or pc not in components
        or receipt["samples_per_axis"] != 17
        or receipt["sd_coordinates"] != np.linspace(-2, 2, 17).tolist()
        or render["samples_per_axis"] != 17
        or render["sd_sample_spacing"] != 0.25
        or render["movie_frames"] != len(SCORES)
        or render["movie_fps"] != FPS
    ):
        raise ValueError("The PC movie path differs from the native sample grid")
    bounds = np.asarray(render["camera_bounds"], dtype=float).reshape(3, 2)
    extent = bounds[:, 1] - bounds[:, 0]
    low, limit = render["displacement_range"]
    if (
        not np.isfinite(bounds).all()
        or np.any(extent < 0)
        or not extent.max()
        or low != 0
        or not np.isfinite(limit)
        or limit <= 0
    ):
        raise ValueError("Invalid movie camera or displacement scale")
    tolerance = float(receipt["anchor_tolerance"])
    # The saved camera contains all endpoints and may extend beyond their bounds.
    precision = receipt["precision"]
    if precision not in ("float32", "float64") or not (
        0 < tolerance <= 100 * np.finfo(precision).eps * max(np.linalg.norm(extent), 1e-12)
    ):
        raise ValueError("Invalid native anchor tolerance")

    ids = np.load(display("proxy-source-vertex-ids.npy"), allow_pickle=False)
    mean = source("mean-momenta.vtk")
    full = topology(mean)
    proxy = topology(read_mesh(display("native-display-samples/source/estimated-template.vtk")))
    indices = proxy.triangles.copy()
    if (
        ids.ndim != 1
        or ids.dtype.kind not in "iu"
        or not len(ids)
        or len(ids) != proxy.points
        or len(ids) != render["display_vertices"]
        or ids.min() < 0
        or ids.max() >= full.points
        or len(np.unique(ids)) != len(ids)
        or full.points != render["source_vertices"]
        or len(indices) != render["display_triangles"]
        or indices.min() < 0
        or indices.max() >= len(ids)
    ):
        raise ValueError("Movie display topology or source vertex mapping differs")
    if 17 * len(ids) * 3 * 8 > 256 * 1024**2:
        raise ValueError("Interactive PC movie exceeds the display memory budget")

    reference = points(mean)[ids]
    samples = np.empty((17, len(ids), 3))
    offset = 17 * components.index(pc)
    for i in range(17):
        path = display(f"native-display-samples/output/Shooting_{offset + i}__endpoint.vtk")
        mesh = read_mesh(path)
        if not proxy.matches(topology(mesh)):
            raise ValueError("Native movie sample topology differs from the display mesh")
        samples[i] = points(mesh)
        if np.linalg.norm(samples[i] - reference, axis=1).max() > limit:
            raise ValueError("Native movie sample exceeds the shared displacement scale")
    for index, direction in ((0, "minus"), (8, "mean"), (16, "plus")):
        endpoint = mean if index == 8 else source(f"pc-{pc:04d}-{direction}.vtk")
        if not full.matches(topology(endpoint)) or (
            np.linalg.norm(samples[index] - points(endpoint)[ids], axis=1).max() > tolerance
        ):
            raise ValueError("Native movie sample differs from its fitted PC anchor")
    center = bounds.mean(axis=1)
    for array in (samples, indices, reference, center):
        array.setflags(write=False)
    return AxisMovie(
        pc, center, float(extent.max()), limit, samples, indices, reference, tuple(files)
    )
