"""Display-only locations of automatic search brushes on the verified original mesh."""

import math
import re
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

from diffeoforge import pilot_regions


@dataclass(frozen=True)
class DetectedArea:
    center: tuple[float, float, float]
    radius: float


def live_area_info(study_directory, candidate_id, progress, snapshot):
    """The worker may have advanced while an older view is still being prepared."""
    from diffeoforge.desktop.pilot_adaptive_display import automatic_areas

    active = (progress or {}).get("snapshot") or snapshot
    if (active is not None and active.study_directory == study_directory
            and len(active.candidates) == 1 and active.candidates[0].candidate_id == candidate_id):
        info = (active.attachment_comparison or {}).get("guided")
        if automatic_areas(info):
            return info
    return None


def detected_areas(guided_info, *, target, source_sha256):
    """Use the stored detection order. Never index a preview using seed triangle IDs."""
    from diffeoforge.pilot_adaptive_fit import digest
    from diffeoforge.pilot_auto_correction import VERSION

    if not isinstance(guided_info, dict) or not target or not isinstance(source_sha256, str):
        return ()
    try:
        strategy = guided_info["strategy"]
        source = strategy["automatic_regions"]
        feedback = guided_info["feedback"]
        regions = feedback["regions"]
        if (strategy.get("matched_manual_regions") or source["version"] != VERSION
                or target != guided_info["target"] or target != feedback["target"]
                or feedback.get("regions_cleared")
                or not re.fullmatch(r"[a-f0-9]{64}", source_sha256)
                or source["source_sha256"] != source_sha256
                or not 1 <= len(regions) <= 3 or digest(regions) != source["marks_sha256"]):
            return ()
        checked = pilot_regions.validate({target: regions}, {target: source_sha256})[target]
        if any(row["version"] != pilot_regions.EDIT_VERSION or row["purpose"] != "problem"
               or row["reconstruction"]["sha256"] != source["reconstruction_sha256"]
               for row in checked):
            return ()
        return tuple(DetectedArea(tuple(row["center"]), row["radius"]) for row in checked)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        # A missing or incompatible annotation must not prevent ordinary visual review.
        return ()


def draw_detected_areas(painter, centers, radii):
    """Outline the orthographic brush projections and keep their numbers separate."""
    painter.save()
    try:
        ink = QColor("#132938")
        accent = QColor("#65f5e1")
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        size = max(10, painter.fontMetrics().height() / 2 + 3)
        labels = []
        bounds = QRectF(painter.viewport()).adjusted(size, size, -size, -size)
        for number, ((x, y), radius) in enumerate(zip(centers, radii, strict=True), 1):
            if not all(map(math.isfinite, (x, y, radius))) or radius <= 0:
                continue
            center = QPointF(x, y)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for color, width in ((ink, 4), (accent, 2)):
                painter.setPen(QPen(color, width))
                painter.drawEllipse(center, radius, radius)
            for degrees in (-45, -135, 45, 135, 0, 180, -90, 90):
                angle = math.radians(degrees)
                badge = center + QPointF(math.cos(angle), math.sin(angle)) * (radius + size)
                if bounds.contains(badge) and all(
                    math.hypot(badge.x() - p.x(), badge.y() - p.y()) > 2 * size
                    for _, p in labels
                ):
                    labels.append((number, badge))
                    break
        for number, p in labels:
            painter.setBrush(accent)
            painter.setPen(QPen(ink, 1.5))
            painter.drawEllipse(p, size, size)
            rect = QRectF(p.x() - size, p.y() - size, size * 2, size * 2)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(number))
    finally:
        painter.restore()
