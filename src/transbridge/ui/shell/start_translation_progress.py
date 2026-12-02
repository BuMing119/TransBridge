# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage overlays shared by the current project and catalog progress bars."""

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath
from PyQt6.QtWidgets import QProgressBar


def stage_colors(palette):
    # The warning text token is dark amber in light mode. Use its saturation
    # to produce a yellow fill that remains distinct at miniature track sizes.
    warning = palette.dark().color()
    yellow = QColor.fromHsv(
        46, max(150, warning.hsvSaturation()), 236 if palette.base().color().lightness() > 128 else 255
    )
    return palette.link().color(), palette.linkVisited().color(), yellow


def stage_description(translated, proofread, questionable):
    return f"已翻译（含已校对）{translated:,} 条，已校对 {proofread:,} 条，有疑问 {questionable:,} 条"


def paint_stage_track(painter, rect, palette, total, translated, proofread, questionable):
    track = QRectF(rect)
    radius = track.height() / 2
    outline = QPainterPath()
    outline.addRoundedRect(track, radius, radius)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setClipPath(outline, Qt.ClipOperation.IntersectClip)
    painter.fillRect(track, palette.mid())
    blue, green, yellow = stage_colors(palette)
    if total:
        # Proofread is a subset of translated. Questionable is an independent stage.
        for count, color in ((translated + questionable, yellow), (translated, blue), (proofread, green)):
            if count:
                painter.fillRect(QRectF(track.x(), track.y(), track.width() * count / total, track.height()), color)
    painter.restore()


class TranslationProgressBar(QProgressBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._counts = (0, 0, 0, 0)

    def set_counts(self, total, translated, proofread, questionable):
        self._counts = total, translated, proofread, questionable
        self.setRange(0, total)
        self.setValue(translated)
        description = stage_description(translated, proofread, questionable)
        self.setToolTip(description)
        self.setAccessibleDescription(description)
        self.update()

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        paint_stage_track(painter, self.rect(), self.palette(), *self._counts)
