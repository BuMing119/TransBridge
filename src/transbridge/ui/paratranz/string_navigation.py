# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Navigation rendering primitives for the ParaTranz string dialog."""

from __future__ import annotations

from collections.abc import Iterable

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QFontMetrics, QPalette, QPen
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate

from transbridge.converter.translation_entry import STAGE_HIDDEN
from transbridge.ui.foundation.adapters import DomainBrushes
from transbridge.ui.workbench.stage_row_paint import (
    DelegatePaletteWatch,
    ItemPalettePaint,
    StagePaintCache,
    item_color_group,
    monospace_font,
)

from ._strings_common import _KEY_ROLE, STAGE_ROLE


class NavItemDelegate(QStyledItemDelegate):
    """Render stage tints, left accent bar, elided original text, and monospace key on two rows."""

    def __init__(self, parent=None, *, domain_brushes: DomainBrushes | None = None) -> None:
        super().__init__(parent)
        self._paint_cache = StagePaintCache()
        self._colors = ItemPalettePaint(((QPalette.ColorRole.Text, None), (QPalette.ColorRole.PlaceholderText, None)))
        self._override_is_dark = None
        self._palette_watch = DelegatePaletteWatch(self)
        self.apply_domain_brushes(domain_brushes)

    def _prepare_palette(self, palette):
        self._paint_cache.prepare(palette, self._override_is_dark)
        self._colors.prepare(palette)

    def apply_domain_brushes(self, domain_brushes: DomainBrushes | None) -> None:
        """Compile brushes outside paint; a theme revision only swaps this cache."""

        self._override_is_dark = None
        self._normal_pen = self._key_pen = None
        if domain_brushes is not None:
            self._override_is_dark = domain_brushes.stage(0).background.color().lightness() < 128
            self._normal_pen = QPen(domain_brushes.translation("source").foreground, 1)
            self._key_pen = QPen(domain_brushes.label("neutral").foreground, 1)
        self._palette_watch.refresh()

    def paint(self, painter, option, index) -> None:
        stage = index.data(STAGE_ROLE)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        group = item_color_group(option)
        paints = self._paint_cache.resolve(option.palette, group, self._override_is_dark)
        if not selected and isinstance(stage, int):
            bg_brush = paints.backgrounds.get(stage)
            if bg_brush is not None:
                painter.fillRect(option.rect, bg_brush)

        display_option = option.__class__(option)
        self.initStyleOption(display_option, index)
        display_option.text = ""
        widget = option.widget
        item_style = widget.style() if widget is not None else QApplication.style()
        item_style.drawControl(QStyle.ControlElement.CE_ItemViewItem, display_option, painter, widget)

        painter.save()
        if not selected:
            painter.setPen(paints.separator)
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        if isinstance(stage, int):
            accent_brush = paints.accents.get(stage)
            if accent_brush is not None:
                painter.fillRect(QRect(option.rect.left(), option.rect.top(), 3, option.rect.height()), accent_brush)

        rect = option.rect.adjusted(10, 4, -8, -4)
        raw_original = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        original = raw_original.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
        key = str(index.data(_KEY_ROLE) or "")
        key_font = monospace_font(option.font, smaller=True)
        key_metrics = QFontMetrics(key_font, painter.device())
        text_height = QFontMetrics(option.font, painter.device()).height()
        split = max(0, min(rect.height(), (rect.height() + text_height - key_metrics.height()) // 2))
        original_rect = QRect(rect.x(), rect.y(), rect.width(), split)
        key_rect = QRect(rect.x(), rect.y() + split, rect.width(), rect.height() - split)

        if selected:
            normal_pen = key_pen = paints.highlighted_pen
        elif group == QPalette.ColorGroup.Disabled:
            normal_pen = key_pen = paints.disabled_pen
        elif stage == STAGE_HIDDEN:
            normal_pen = key_pen = paints.hidden_pen
        else:
            normal_pen = self._normal_pen or self._colors.pen(option.palette, group, QPalette.ColorRole.Text)
            key_pen = self._key_pen or self._colors.pen(option.palette, group, QPalette.ColorRole.PlaceholderText)
        painter.setPen(normal_pen)
        painter.setFont(option.font)
        painter.drawText(
            original_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(original, Qt.TextElideMode.ElideRight, max(0, original_rect.width())),
        )

        painter.setFont(key_font)
        painter.setPen(key_pen)
        painter.drawText(
            key_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            key_metrics.elidedText(key, Qt.TextElideMode.ElideMiddle, max(0, key_rect.width())),
        )
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        title_h = QFontMetrics(option.font, option.widget).height()
        key_h = QFontMetrics(monospace_font(option.font, smaller=True), option.widget).height()
        return QSize(0, max(56, title_h + key_h + 10))


def filtered_indices(
    strings: Iterable[dict],
    *,
    selected_stages: set[int],
    modifier_id: int,
    current_user_id: object,
) -> list[int]:
    """Return stable source indices matching the current navigation filter."""

    result: list[int] = []
    for index, item in enumerate(strings):
        if selected_stages and item.get("stage", 0) not in selected_stages:
            continue
        if modifier_id in (1, 2) and current_user_id is not None:
            user = item.get("user") or {}
            user_id = user.get("uid") or user.get("id")
            if modifier_id == 1 and user_id != current_user_id:
                continue
            if modifier_id == 2 and user_id == current_user_id:
                continue
        result.append(index)
    return result


def sync_candidates(strings: Iterable[dict], saved_string: dict, new_stage: int) -> list[dict]:
    """Find same-original strings whose stage may be safely raised."""

    current_id = saved_string.get("id")
    current_original = saved_string.get("original", "")
    return [
        item
        for item in strings
        if item.get("original") == current_original
        and item.get("id") != current_id
        and 0 <= item.get("stage", 0) < new_stage
    ]
