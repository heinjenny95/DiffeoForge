"""Smooth lighting for the same display vertices, faces and colour scale."""

import numpy as np
from PySide6.QtGui import QImage


def set_smooth_surface(mesh, actor, layer):
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk

    # Only normals and colours are interpolated. No smoothing of point coordinates.
    normals = vtk.vtkTriangleMeshPointNormals()
    normals.SetInputData(mesh)
    normals.Update()
    surface = normals.GetOutput()
    mapper = actor.GetMapper()
    mapper.SetInputData(surface)
    prop = actor.GetProperty()
    prop.EdgeVisibilityOff()
    prop.LightingOn()
    prop.SetAmbient(0.38)
    prop.SetDiffuse(0.62)
    prop.SetInterpolationToPhong()
    if layer.vertex_colors is not None:
        surface.GetPointData().SetScalars(numpy_to_vtk(layer.vertex_colors, deep=True))
        mapper.SetScalarModeToUsePointData()
        mapper.SetColorModeToDirectScalars()
        mapper.ScalarVisibilityOn()
    else:
        mapper.ScalarVisibilityOff()
        prop.SetColor(*(v / 255.0 for v in layer.color[:3]))


def smooth_frame(scene):
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

    from diffeoforge.analysis.pca_media_rendering import SurfaceRenderer

    (layer,) = scene.layers
    mesh = vtk.vtkPolyData()
    mesh.SetPoints(vtk.vtkPoints())
    mesh.GetPoints().SetData(numpy_to_vtk(layer.vertices, deep=True))
    cells = vtk.vtkCellArray()
    cells.SetData(3, numpy_to_vtkIdTypeArray(layer.indices.astype(np.int64).ravel(), deep=True))
    mesh.SetPolys(cells)
    renderer = SurfaceRenderer((scene.width, scene.height))
    try:
        set_smooth_surface(mesh, renderer.actor, layer)
        camera = renderer.renderer.GetActiveCamera()
        camera.ParallelProjectionOn()
        camera.SetFocalPoint(*scene.center)
        camera.SetPosition(*(scene.center + scene.rotation[2] * scene.scale * 4))
        camera.SetViewUp(*scene.rotation[1])
        factor = 0.9 * max(1.0, min(scene.width, scene.height) - scene.margin) * scene.zoom
        camera.SetParallelScale(scene.scale * scene.height / (2 * factor))
        camera.SetClippingRange(scene.scale, scene.scale * 7)
        renderer.window.Render()
        renderer.capture.ShouldRerenderOff()
        renderer.capture.Update()
        pixels = vtk_to_numpy(renderer.capture.GetOutput().GetPointData().GetScalars())
        pixels = np.ascontiguousarray(pixels.reshape(scene.height, scene.width, 4)[::-1])
        return QImage(
            pixels.data,
            scene.width,
            scene.height,
            pixels.strides[0],
            QImage.Format.Format_RGBA8888_Premultiplied,
        ).copy()
    finally:
        renderer.close()
