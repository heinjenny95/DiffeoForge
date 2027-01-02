"""Atomic MP4 export of the selected interactive PC movie and camera."""

import math
import uuid
from pathlib import Path

from diffeoforge.desktop.export_destination import publish_export

_WIDTH, _HEIGHT = 1920, 1080


def export_axis_movie(
    target,
    movie,
    rotation,
    zoom,
    background,
    foreground,
    *,
    mesh_edges=True,
    protected=(),
    replace_existing=True,
):
    """Render the on-screen score path off the GUI thread, then verify every frame."""
    target = Path(target).expanduser()
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError("Choose a regular MP4 destination")
    target = target.resolve()
    if target.suffix.lower() != ".mp4" or any(
        target.is_relative_to(Path(p).resolve()) for p in protected if p is not None
    ):
        raise ValueError("Choose an MP4 destination outside the saved result/media")
    if target.exists() and not replace_existing:
        raise ValueError(f"{target.name} already exists. Choose another name.")

    stage = target.with_name(f".df-{uuid.uuid4().hex}.mp4")
    try:
        import imageio.v2 as imageio
        import numpy as np
        from PySide6.QtGui import QColor, QImage, QPainter

        from diffeoforge.desktop.axis_movie_data import FPS, SCORES
        from diffeoforge.desktop.axis_movie_render import AxisMovieRenderer, paint_movie
        from diffeoforge.desktop.mesh_view import checked_rotation

        rotation = checked_rotation(rotation)
        if not math.isfinite(zoom) or zoom <= 0:
            raise ValueError("Invalid movie zoom")
        background, foreground = QColor(background), QColor(foreground)
        if not background.isValid() or not foreground.isValid():
            raise ValueError("Invalid movie colors")
        movie.verify()
        renderer = AxisMovieRenderer(movie, _WIDTH // 2)
        try:
            with imageio.get_writer(
                stage,
                fps=FPS,
                codec="libx264",
                pixelformat="yuv420p",
                macro_block_size=1,
                ffmpeg_params=["-crf", "15", "-threads", "2", "-movflags", "+faststart"],
            ) as writer:
                plate = QImage(_WIDTH, _HEIGHT, QImage.Format.Format_RGB888)
                for index in range(len(SCORES)):
                    image = renderer.render(index, rotation, zoom, background, mesh_edges)
                    if image.isNull() or (image.width(), image.height()) != (_WIDTH, _WIDTH // 2):
                        raise ValueError("The PC movie renderer returned an incomplete frame")
                    plate.fill(background)
                    painter = QPainter(plate)
                    try:
                        paint_movie(
                            painter, plate.rect(), image, movie, index, background, foreground
                        )
                    finally:
                        painter.end()
                    # RGB888 rows are 32-bit aligned at 1920 pixels. Stream one frame at a time.
                    pixels = np.frombuffer(plate.constBits(), dtype=np.uint8)
                    writer.append_data(pixels.reshape(_HEIGHT, _WIDTH, 3))
        finally:
            renderer.close()

        with imageio.get_reader(stage) as reader:
            if not math.isclose(reader.get_meta_data()["fps"], FPS, abs_tol=1e-6):
                raise ValueError("Exported movie frame rate differs")
            count = 0
            for count, frame in enumerate(reader, 1):
                if frame.shape != (_HEIGHT, _WIDTH, 3) or count > len(SCORES):
                    raise ValueError("Exported movie frame differs")
            if count != len(SCORES):
                raise ValueError("Exported movie frame count differs")
        movie.verify()
        publish_export(stage, target, replace_existing=replace_existing)
        return target
    except (OSError, ValueError):
        raise
    except Exception as error:
        raise ValueError(f"Could not export the interactive PC movie. {error}") from error
    finally:
        stage.unlink(missing_ok=True)
