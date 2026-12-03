# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Navigation rendering primitives for the ParaTranz string dialog."""

from __future__ import annotations

from collections.abc import Iterable

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QBrush, QFont, QFontDatabase, QPalette, QPen
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate

from transbridge.converter.translation_entry import STAGE_HIDDEN
from transbridge.ui.foundation.adapters import DomainBrushes
from transbridge.ui.workbench.stage_row_palette import stage_palette_for_scheme

from ._strings_common import _KEY_ROLE, STAGE_ROLE


class NavItemDelegate(QStyledItemDelegate):
    """Render stage tints, left accent bar, elided original text, and monospace key on two rows."""

    def __init__(self, parent=None, *, domain_brushes: DomainBrushes | None = None) -> None:
        super().__init__(parent)
        self._normal_brush = QBrush()
        self._key_brush = QBrush()
        self._selected_brush = QBrush()
        self._stage_bg_brushes: dict[int, QBrush] = {}
        self._stage_accent_brushes: dict[int, QBrush] = {}
        self._mono_family = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
        self.apply_domain_brushes(domain_brushes)

    def apply_domain_brushes(self, domain_brushes: DomainBrushes | None) -> None:
        """Compile brushes outside paint; a theme revision only swaps this cache."""

        palette = QApplication.palette()
        self._selected_brush = QBrush(palette.brush(QPalette.ColorRole.HighlightedText))
        if domain_brushes is None:
            self._normal_brush = QBrush(palette.brush(QPalette.ColorRole.Text))
            self._key_brush = QBrush(palette.brush(QPalette.ColorRole.PlaceholderText))
            is_dark = palette.color(QPalette.ColorRole.Base).lightness() < 128
        else:
            self._normal_brush = QBrush(domain_brushes.translation("source").foreground)
            self._key_brush = QBrush(domain_brushes.label("neutral").foreground)
            is_dark = domain_brushes.stage(0).background.color().lightness() < 128
        self._normal_pen = QPen(self._normal_brush, 1)
        self._key_pen = QPen(self._key_brush, 1)
        self._selected_pen = QPen(self._selected_brush, 1)

        stage_palette = stage_palette_for_scheme(is_dark)
        self._stage_bg_brushes = {
            stage: QBrush(style.row_background)
            for stage, style in stage_palette.stages.items()
            if style.row_background is not None
        }
        self._stage_accent_brushes = {
            stage: QBrush(style.accent_bar)
            for stage, style in stage_palette.stages.items()
            if style.accent_bar is not None
        }
        hidden_style = stage_palette.stages.get(STAGE_HIDDEN)
        self._hidden_pen = (
            QPen(QBrush(hidden_style.muted_text), 1)
            if hidden_style is not None and hidden_style.muted_text is not None
            else self._key_pen
        )
        self._separator_pen = QPen(stage_palette.row_separator, 1)

    def paint(self, painter, option, index) -> None:
        stage = index.data(STAGE_ROLE)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if not selected and isinstance(stage, int):
            bg_brush = self._stage_bg_brushes.get(stage)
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
            painter.setPen(self._separator_pen)
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        if isinstance(stage, int):
            accent_brush = self._stage_accent_brushes.get(stage)
            if accent_brush is not None:
                painter.fillRect(QRect(option.rect.left(), option.rect.top(), 3, option.rect.height()), accent_brush)

        rect = option.rect.adjusted(10, 4, -8, -4)
        raw_original = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        original = raw_original.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
        key = str(index.data(_KEY_ROLE) or "")
        split = rect.height() * 58 // 100
        original_rect = QRect(rect.x(), rect.y(), rect.width(), split)
        key_rect = QRect(rect.x(), rect.y() + split, rect.width(), rect.height() - split)

        hidden = not selected and stage == STAGE_HIDDEN
        painter.setPen(self._selected_pen if selected else (self._hidden_pen if hidden else self._normal_pen))
        painter.setFont(option.font)
        painter.drawText(
            original_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(original, Qt.TextElideMode.ElideRight, max(0, original_rect.width())),
        )

        key_font = QFont(option.font)
        if self._mono_family:
            key_font.setFamily(self._mono_family)
        if key_font.pointSize() > 0:
            key_font.setPointSize(max(key_font.pointSize() - 1, 8))
        painter.setFont(key_font)
        painter.setPen(self._selected_pen if selected else (self._hidden_pen if hidden else self._key_pen))
        painter.drawText(
            key_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(key, Qt.TextElideMode.ElideMiddle, max(0, key_rect.width())),
        )
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return QSize(0, 56)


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
