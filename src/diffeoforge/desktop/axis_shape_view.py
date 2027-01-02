"""Synchronized display of the three inventoried geodesic endpoint samples."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

from diffeoforge.analysis.pca_topology import SurfaceTopology
from diffeoforge.desktop.appearance import canvas_palette
from diffeoforge.desktop.landmark_3d_widget import camera_rotation, screen_drag_rotation
from diffeoforge.desktop.mesh_view import checked_rotation
from diffeoforge.desktop.surface_rendering import SurfaceFrameCache, SurfaceLayer, SurfaceScene
from diffeoforge.mesh import sha256_file

_LOADER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pc-display-shapes")
_SHAPE_COLOR = (68, 161, 197, 255)


def checked_file(directory, relative, record):
    path = directory / relative
    if (
        path.is_symlink()
        or not path.resolve().is_relative_to(directory.resolve())
        or path.stat().st_size != record["bytes"]
        or sha256_file(path) != record["sha256"]
    ):
        raise ValueError(f"Saved display material changed: {path.name}")
    return path


def project_axis_source(base, directory, metadata, records):
    """Return original sample inventory and camera for a verified rotated gallery."""
    if base is None or base == directory or "view_source_sha256" not in metadata:
        return None
    try:
        path = base / "media.json"
        if path.is_symlink():
            return None
        manifest = path.read_bytes()
        if hashlib.sha256(manifest).hexdigest() != metadata["view_source_sha256"]:
            return None
        original = json.loads(manifest)
        if any(original[k] != metadata[k] for k in ("source_run", "sources", "specimen_labels")):
            return None
        native = {item["path"]: item for item in original["files"]}
        ids = "proxy-source-vertex-ids.npy"
        if native[ids]["sha256"] != records[ids]["sha256"]:
            return None

        def scales(folder, inventory):
            path = checked_file(folder, "rendering.json", inventory["rendering.json"])
            render = json.loads(path.read_bytes())
            return render["displacement_range"], render["normal_component_range"]

        if scales(base, native) != scales(directory, records):
            return None
        return (base, native), checked_rotation(metadata["mesh_view"]["rotation"])
    except (OSError, KeyError, TypeError, ValueError):
        # A standalone gallery can still display its own verified plates.
        return None


def read_axis_shapes(directory, records, pc, observed):
    from diffeoforge.analysis.pca_media_rendering import faces, points, read_mesh

    def checked(relative):
        return checked_file(directory, relative, records[relative])

    receipt = json.loads(checked("native-display-samples/samples.json").read_text(encoding="utf-8"))
    if receipt["return_code"] != 0:
        raise ValueError("Native display samples did not finish")
    offset = 17 * receipt["components"].index(pc)
    indices = [offset, offset + 8, offset + 16]
    if observed:
        endpoints = {
            item["side"]: item["output_index"]
            for item in receipt["observed_endpoints"]
            if item["pc"] == pc
        }
        indices = [endpoints["minimum"], offset + 8, endpoints["maximum"]]
    layers = []
    first = None
    for index in indices:
        path = checked(f"native-display-samples/output/Shooting_{int(index)}__endpoint.vtk")
        mesh = read_mesh(path)
        coords, triangles = points(mesh).copy(), faces(mesh).copy()
        if (
            coords.ndim != 2
            or coords.shape[1] != 3
            or not np.isfinite(coords).all()
            or not len(triangles)
            or triangles.min() < 0
            or triangles.max() >= len(coords)
        ):
            raise ValueError("Invalid native endpoint display geometry")
        current = SurfaceTopology(len(coords), triangles)
        if first is None:
            first = current
        elif not first.matches(current):
            raise ValueError("Endpoint surface topology differs")
        layers.append(
            SurfaceLayer(
                coords, triangles, color=_SHAPE_COLOR, directional_shading=True, mesh_edges=True
            )
        )
    bounds = np.vstack([np.vstack((item.vertices.min(0), item.vertices.max(0))) for item in layers])
    low, high = bounds.min(0), bounds.max(0)
    return layers, (low + high) / 2, max(float(np.max(high - low)), 1e-12), None


def read_axis_maps(directory, records, source_run, sources, pc, signed):
    from matplotlib import colormaps

    from diffeoforge.analysis.pca_media_rendering import point_normals, points, read_mesh, topology

    filenames = {Path(item["path"]).name: item for item in sources}

    def source(name):
        record = filenames[name]
        path = Path(record["path"]).relative_to(source_run)
        return read_mesh(checked_file(source_run, path, record))

    shape_layers, center, scale, _ = read_axis_shapes(directory, records, pc, False)
    ids = np.load(
        checked_file(
            directory, "proxy-source-vertex-ids.npy", records["proxy-source-vertex-ids.npy"]
        ),
        allow_pickle=False,
    )
    rendering = json.loads(
        checked_file(directory, "rendering.json", records["rendering.json"]).read_text(
            encoding="utf-8"
        )
    )
    lo, hi = rendering["normal_component_range" if signed else "displacement_range"]
    if not np.isfinite([lo, hi]).all() or hi < lo or (hi == lo and lo != 0):
        raise ValueError("The saved map scale is invalid")
    mean = source("mean-momenta.vtk")
    reference = points(mean)
    if (
        ids.ndim != 1
        or ids.dtype.kind not in "iu"
        or not len(ids)
        or ids.min() < 0
        or ids.max() >= len(reference)
        or np.unique(ids).size != ids.size
    ):
        raise ValueError("Saved display vertex identifiers do not match the mean surface")
    normals = point_normals(mean) if signed else None
    if normals is not None and (normals.shape != reference.shape or not np.isfinite(normals).all()):
        raise ValueError("The saved mean surface has no consistent finite normals")
    layers = []
    for direction, shape in (("minus", shape_layers[0]), ("plus", shape_layers[2])):
        mesh = source(f"pc-{pc:04d}-{direction}.vtk")
        endpoint = points(mesh)
        if (
            endpoint.shape != reference.shape
            or not np.isfinite(endpoint).all()
            or not topology(mean).matches(topology(mesh))
            or len(ids) != len(shape.vertices)
        ):
            raise ValueError("Displacement map topology differs from the saved model")
        displacement = endpoint - reference
        values = (
            np.einsum("ij,ij->i", displacement, normals)
            if signed
            else np.linalg.norm(displacement, axis=1)
        )
        local = values[ids][shape.indices].mean(axis=1)
        if hi == lo and np.any(values != 0):
            raise ValueError("Nonzero displacement on a zero-width map scale")
        normalized = (
            np.clip((local - lo) / (hi - lo), 0, 1)
            if hi > lo
            else np.full_like(local, 0.5 if signed else 0)
        )
        cmap = colormaps["coolwarm" if signed else "viridis"]
        colors = cmap(normalized, bytes=True)
        vertex_levels = (np.clip((values[ids] - lo) / (hi - lo), 0, 1) if hi > lo
                         else np.full(len(ids), 0.5 if signed else 0.0))
        # Match the saved map: the endpoint vertices on the inventoried display topology.
        layers.append(SurfaceLayer(endpoint[ids].copy(), shape.indices, face_colors=colors,
                                   vertex_colors=cmap(vertex_levels, bytes=True)))
    ramp = colormaps["coolwarm" if signed else "viridis"](np.linspace(0, 1, 21), bytes=True)
    return layers, center, scale, (lo, hi, ramp)


class AxisShapeView(QWidget):
    failed = Signal(str)
    frame_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(235)
        self.setAccessibleName("PC endpoint shapes with synchronized rotation and zoom")
        self.setToolTip("Drag to rotate. Scroll to zoom. Double-click to reset.")
        self._frames = [SurfaceFrameCache(self, progressive_navigation=True) for _ in range(3)]
        for frame in self._frames:
            frame.changed.connect(self.update)
            frame.changed.connect(self.frame_changed)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._receive)
        self._future = self._key = self._layers = self._drag = None
        self._captions = ()
        self._keys = ()
        self._map_scale = None
        self._mesh_edges = True
        self._home_rotation = camera_rotation(-0.55, 0.30)
        self._rotation = self._home_rotation.copy()
        self._zoom = 1.0

    def set_mesh_edges(self, enabled):
        self._mesh_edges = enabled
        self._keys = ()
        for frame in self._frames:
            frame.clear()
        self.update()
        self.frame_changed.emit()

    def set_project_rotation(self, rotation):
        self.clear()
        self._home_rotation = camera_rotation(-0.55, 0.30) if rotation is None else rotation.copy()
        self._rotation = self._home_rotation.copy()
        self._zoom = 1.0

    def clear(self):
        if self._future is not None:
            self._future.cancel()
        self._timer.stop()
        self._future = self._key = self._layers = self._drag = None
        self._keys = ()
        for frame in self._frames:
            frame.clear()
        self.update()

    def load(self, directory, records, pc, observed):
        key = directory, pc, observed
        if key == self._key:
            return
        self.clear()
        self._key = key
        self._captions = (
            ("Observed minimum", "Mean", "Observed maximum")
            if observed
            else ("−2 SD", "Mean", "+2 SD")
        )
        self._future = _LOADER.submit(read_axis_shapes, directory, records, pc, observed)
        self._timer.start()

    def load_map(self, directory, records, source_run, sources, pc, signed):
        key = directory, pc, signed, "map"
        if key == self._key:
            return
        self.clear()
        self._key = key
        self._captions = ("−2 SD", "+2 SD")
        self._future = _LOADER.submit(
            read_axis_maps, directory, records, source_run, sources, pc, signed
        )
        self._timer.start()

    def _receive(self):
        if self._future is None or not self._future.done():
            return
        self._timer.stop()
        # A failure handler can synchronously queue a different component.
        future, self._future = self._future, None
        try:
            self._layers, self._center, self._scale, self._map_scale = future.result()
        except (OSError, KeyError, TypeError, IndexError, ValueError, RuntimeError) as error:
            self._key = None
            self.failed.emit(str(error))
            return
        self.update()

    @property
    def ready(self):
        return bool(self._keys) and all(
            frame.ready(key) for frame, key in zip(self._frames, self._keys, strict=False)
        )

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        palette = canvas_palette(self)
        painter.fillRect(self.rect(), palette.base())
        painter.setPen(palette.text().color())
        if self._layers is None:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Loading saved shapes")
            return
        width = max(1, self.width() // len(self._layers))
        caption_height = max(27, painter.fontMetrics().height() + 8)
        legend_height = 46 if self._map_scale is not None else 0
        # The renderer uses the shorter side for a common scale. Center square
        # cells and captions together when a tall viewport leaves extra space.
        available = self.height() - caption_height - legend_height
        height = max(1, min(width, available - 12))
        top = (available - height) // 2
        image_y = top + caption_height
        keys = []
        for i, (layer, frame) in enumerate(zip(self._layers, self._frames, strict=False)):
            scene = SurfaceScene(
                width,
                height,
                self._center,
                self._scale,
                self._rotation,
                self._zoom,
                (0, 0),
                (layer,),
                navigation=self._drag is not None,
                margin=12,
                background="transparent",
                smooth=not self._mesh_edges,
            )
            key = (
                self._key,
                width,
                height,
                self._rotation.tobytes(),
                self._zoom,
                scene.navigation,
                scene.smooth,
            )
            keys.append(key)
            image = frame.request(key, scene)
            if image is not None and image.width() == width and image.height() == height:
                painter.drawImage(i * width, image_y, image)
            painter.drawText(
                QRect(i * width, top, width, caption_height),
                Qt.AlignmentFlag.AlignCenter,
                self._captions[i],
            )
        self._keys = tuple(keys)
        if self._map_scale is not None:
            low, high, colors = self._map_scale
            legend_y = image_y + height
            start, end = self.width() * 0.25, self.width() * 0.75
            gradient = QLinearGradient(start, 0, end, 0)
            for i, rgba in enumerate(colors):
                gradient.setColorAt(i / (len(colors) - 1), QColor(*map(int, rgba)))
            painter.fillRect(QRect(int(start), legend_y + 6, int(end - start), 9), gradient)
            painter.drawText(int(start), legend_y + 36, f"{low:.3g}")
            high_text = f"{high:.3g}"
            painter.drawText(
                int(end) - painter.fontMetrics().horizontalAdvance(high_text),
                legend_y + 36,
                high_text,
            )
            painter.drawText(
                QRect(0, legend_y + 14, self.width(), 30),
                Qt.AlignmentFlag.AlignCenter,
                "Model units",
            )

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.position()

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._drag is not None:
            delta = event.position() - self._drag
            self._drag = event.position()
            self._rotation = screen_drag_rotation(delta.x(), delta.y()) @ self._rotation
            self.update()

    def mouseReleaseEvent(self, event):  # noqa: N802
        self._drag = None
        self.update()

    def wheelEvent(self, event):  # noqa: N802
        self._zoom = min(5, max(0.25, self._zoom * 1.15 ** (event.angleDelta().y() / 120)))
        self.update()
        event.accept()

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        self._rotation = self._home_rotation.copy()
        self._zoom = 1
        self.update()
