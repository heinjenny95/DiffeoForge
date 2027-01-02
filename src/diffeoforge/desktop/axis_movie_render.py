"""Paired orthographic views of one PC score, shared by playback and MP4 export."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

from diffeoforge.desktop.axis_movie_data import SCORES
from diffeoforge.desktop.axis_smooth import set_smooth_surface
from diffeoforge.desktop.surface_rendering import _MESH_EDGE


class AxisMovieRenderer:
    """One offscreen context owned, rendered and finalized on the same worker."""

    def __init__(self, movie, side):
        import vtk
        from vtk.util.numpy_support import numpy_to_vtkIdTypeArray

        self.movie, self.side = movie, side
        self.window = vtk.vtkRenderWindow()
        self.window.SetOffScreenRendering(1)
        self.window.SetSize(2 * side, side)
        self.window.SetMultiSamples(4)
        self.mesh = vtk.vtkPolyData()
        cells = vtk.vtkCellArray()
        cells.SetData(3, numpy_to_vtkIdTypeArray(movie.indices.astype(np.int64).ravel(), deep=True))
        self.mesh.SetPolys(cells)
        self.mesh.SetPoints(vtk.vtkPoints())
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(self.mesh)
        mapper.SetScalarModeToUseCellData()
        mapper.SetColorModeToDirectScalars()
        actor = vtk.vtkActor()
        self.actor = actor
        actor.SetMapper(mapper)
        prop = actor.GetProperty()
        prop.LightingOff()
        prop.EdgeVisibilityOn()
        prop.SetEdgeColor(*QColor(_MESH_EDGE).getRgbF()[:3])
        if hasattr(prop, "SetEdgeOpacity"):
            prop.SetEdgeOpacity(0.43)
        prop.SetLineWidth(0.5)
        self.views = (vtk.vtkRenderer(), vtk.vtkRenderer())
        for i, view in enumerate(self.views):
            view.SetViewport(i / 2, 0, (i + 1) / 2, 1)
            view.AddActor(actor)
            self.window.AddRenderer(view)
        self.capture = vtk.vtkWindowToImageFilter()
        self.capture.SetInput(self.window)
        self.capture.ReadFrontBufferOff()
        self.capture.ShouldRerenderOff()

    def _show_edges(self, layer, rotation):
        from vtk.util.numpy_support import numpy_to_vtk

        # The same two-sided face shading and edge colour as the Maps panel.
        self.actor.GetProperty().LightingOff()
        self.actor.GetProperty().EdgeVisibilityOn()
        self.actor.GetMapper().SetInputData(self.mesh)
        self.actor.GetMapper().SetScalarModeToUseCellData()
        triangles = layer.vertices[layer.indices]
        normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        light = np.abs(normals @ rotation[2]) / np.maximum(np.linalg.norm(normals, axis=1), 1e-12)
        rgb = (layer.face_colors[:, :3] * (0.82 + 0.18 * light[:, None])).astype(np.uint8)
        self.mesh.GetCellData().SetScalars(numpy_to_vtk(rgb, deep=True))

    def render(self, index, rotation, zoom, background, mesh_edges=True):
        from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy

        layer = self.movie.layer(index)
        self.mesh.GetPoints().SetData(numpy_to_vtk(layer.vertices, deep=True))
        if mesh_edges:
            self._show_edges(layer, rotation)
        else:
            set_smooth_surface(self.mesh, self.actor, layer)
        center, scale = self.movie.center, self.movie.scale
        for sign, view in zip((1, -1), self.views, strict=True):
            view.SetBackground(*background.getRgbF()[:3])
            camera = view.GetActiveCamera()
            camera.ParallelProjectionOn()
            camera.SetFocalPoint(*center)
            camera.SetPosition(*(center + sign * rotation[2] * scale * 4))
            camera.SetViewUp(*rotation[1])
            camera.SetParallelScale(scale * 0.65 / zoom)
            camera.SetClippingRange(scale, scale * 7)
        self.window.Render()
        self.capture.Modified()
        self.capture.Update()
        pixels = vtk_to_numpy(self.capture.GetOutput().GetPointData().GetScalars())
        pixels = np.ascontiguousarray(pixels.reshape(self.side, self.side * 2, 3)[::-1])
        return QImage(
            pixels.data, 2 * self.side, self.side, pixels.strides[0], QImage.Format.Format_RGB888
        ).copy()

    def close(self):
        self.window.Finalize()


def paint_movie(painter, rect, image, movie, index, background, foreground):
    """The score always belongs to the displayed frame, even on a slow machine."""
    from matplotlib import colormaps

    painter.fillRect(rect, background)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    font = painter.font()
    size = max(12, min(24, rect.height() // 40, rect.width() // 70))
    font.setPixelSize(size)
    painter.setFont(font)
    painter.setPen(foreground)
    centered = Qt.AlignmentFlag.AlignCenter
    side = max(1, min(rect.width() // 2, rect.height() - size * 5))
    x, y = rect.center().x() + 1, (rect.height() - side - 5 * size) // 2
    painter.drawImage(QRect(x - side, y + 2 * size, side * 2, side), image)
    sd = SCORES[index]
    score = "Mean · 0 SD" if sd == 0 else f"{sd:+.2f} SD".replace("-", "−")
    for left, label in ((x - side, "View"), (x, "Opposite view")):
        painter.drawText(
            QRect(left, y, side, size * 2), centered, f"PC{movie.pc} · {score} · {label}"
        )
    y += side + 2 * size
    half = min(rect.width() // 3, max(side // 2, size * 8))
    gradient = QLinearGradient(x - half, 0, x + half, 0)
    stops = np.linspace(0, 1, 21)
    for t, rgba in zip(stops, colormaps["viridis"](stops, bytes=True), strict=True):
        gradient.setColorAt(float(t), QColor(*map(int, rgba)))
    painter.fillRect(QRect(x - half, y, half * 2, size // 2), gradient)
    y += size // 2
    painter.drawText(QRect(x - half - size * 2, y, size * 4, size * 2), centered, "0")
    painter.drawText(
        QRect(x + half - size * 3, y, size * 6, size * 2), centered, f"{movie.limit:.3g}"
    )
    painter.drawText(
        QRect(0, y, rect.width(), 2 * size),
        centered,
        "Distance from mean · model units" if half > size * 11 else "Model units",
    )
