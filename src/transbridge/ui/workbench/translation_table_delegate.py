# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Theme-aware item painting for the Workbench translation table."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from transbridge.converter.translation_entry import STAGE_HIDDEN, TranslationEntry
from transbridge.ui.foundation.adapters import DomainBrushes, ThemeView
from transbridge.ui.project_labels import entry_label_key

from ._theme_support import readable_user_color
from .stage_row_palette import TableStagePalette, is_dark_theme_snapshot, stage_palette_for_scheme
from .translation_table_columns import COL_CHECK, COL_CONTEXT, COL_KEY, COL_MARK, COL_TRANSLATION

if TYPE_CHECKING:
    from .translation_table import TranslationTable


class TranslationThemeDelegate(QStyledItemDelegate):
    """Paint theme state from entry identity without mutating table items."""

    def __init__(self, table: TranslationTable, theme_view: ThemeView | None) -> None:
        super().__init__(table)
        self._table = table
        self._domain: DomainBrushes | None = None
        self._stage_palette: TableStagePalette = stage_palette_for_scheme(False)
        self._stage_backgrounds: dict[str, QBrush] = {}
        self._accent_colors: dict[int, QColor] = {}
        self._text_palettes: dict[tuple[str, str], QPalette] = {}
        self._key_palette: QPalette | None = None
        self._hidden_text_palette: QPalette | None = None
        self._field_palette: QPalette | None = None
        self._key_font: QFont | None = None
        self._domain_factory = DomainBrushes if theme_view is None else theme_view.domain_brushes
        self._revision = 0
        self._rebuild_stage_brushes(QPalette(table.palette()), is_dark=False)
        if theme_view is not None:
            self.apply_theme(theme_view.snapshot())
            theme_view.subscribe(table, self.apply_theme)

    @property
    def revision(self) -> int:
        return self._revision

    def row_background_color(self, stage: int) -> QColor | None:
        """Return the configured row tint color for a stage, or None when un-tinted."""

        style = self._stage_palette.stages.get(stage)
        return None if style is None else style.row_background

    def accent_bar_color(self, stage: int) -> QColor | None:
        """Return the configured left accent bar color for a stage, or None."""

        return self._accent_colors.get(stage)

    def setEditorData(self, editor, index) -> None:  # noqa: N802 - Qt override
        value = index.data(Qt.ItemDataRole.EditRole)
        if index.column() == COL_TRANSLATION:
            # Row metadata refreshes also notify the translation cell. Reapplying
            # its unchanged committed value would discard the user's live draft.
            if editor.property("tbTranslationValue") == value:
                return
            editor.setProperty("tbTranslationValue", value)
        super().setEditorData(editor, index)

    def _rebuild_stage_brushes(self, base_palette: QPalette, *, is_dark: bool) -> None:
        palette = stage_palette_for_scheme(is_dark)
        stage_backgrounds: dict[str, QBrush] = {}
        accent_colors: dict[int, QColor] = {}
        hidden_text_palette: QPalette | None = None
        for stage, style in palette.stages.items():
            if style.row_background is not None:
                stage_backgrounds[str(stage)] = QBrush(style.row_background)
            if style.accent_bar is not None:
                accent_colors[stage] = style.accent_bar
            if stage == STAGE_HIDDEN and style.muted_text is not None:
                hidden_text_palette = self._text_palette(base_palette, QBrush(style.muted_text))
        key_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        point_size = self._table.font().pointSizeF()
        if point_size > 0:
            key_font.setPointSizeF(point_size)
        self._stage_palette = palette
        self._stage_backgrounds = stage_backgrounds
        self._accent_colors = accent_colors
        self._hidden_text_palette = hidden_text_palette
        self._field_palette = self._text_palette(base_palette, QBrush(palette.field_badge.foreground))
        self._key_font = key_font

    def apply_theme(self, snapshot) -> None:
        try:
            domain = self._domain_factory(snapshot)
        except Exception:  # noqa: BLE001 - retain last-good brushes on adapter failure
            return
        snapshot_palette = getattr(snapshot, "palette", None)
        base_palette = (
            QPalette(snapshot_palette) if isinstance(snapshot_palette, QPalette) else QPalette(self._table.palette())
        )
        self._rebuild_stage_brushes(base_palette, is_dark=is_dark_theme_snapshot(snapshot))
        text_palettes = {
            ("translation", state): self._text_palette(base_palette, domain.translation(state).foreground)
            for state in ("source", "translated")
        }
        self._domain = domain
        self._text_palettes = text_palettes
        self._key_palette = self._text_palette(base_palette, domain.stage("0").foreground)
        self._revision = snapshot.revision
        self._table.viewport().update()

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: N802 - Qt override
        super().initStyleOption(option, index)
        entry = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, TranslationEntry):
            return
        if index.column() == COL_KEY:
            option.textElideMode = Qt.TextElideMode.ElideMiddle
            if self._key_font is not None:
                option.font = self._key_font
        elif index.column() == COL_CONTEXT and self._key_font is not None:
            option.font = self._key_font

        background = self._background(entry, index.column())
        if background is not None:
            option.backgroundBrush = background

        text_palette: QPalette | None = None
        if entry.stage == STAGE_HIDDEN:
            text_palette = self._hidden_text_palette
            if index.column() == COL_TRANSLATION and not entry.translation:
                option.font.setItalic(True)
        elif index.column() == COL_KEY:
            if self._domain is not None:
                text_palette = self._key_palette
        elif index.column() == COL_CONTEXT:
            text_palette = self._field_palette
        elif index.column() == COL_TRANSLATION:
            if not entry.translation:
                option.font.setItalic(True)
                if self._domain is not None:
                    text_palette = self._text_palettes[("translation", "source")]
        elif index.column() == COL_MARK:
            labels = self._table._entry_labels.get(entry_label_key(entry), set()) if entry.id else set()
            if labels:
                raw = self._table._label_library.get(next(iter(labels)), {}).get("color")
                foreground = readable_user_color(raw, option.palette)
                text_palette = self._text_palette(option.palette, QBrush(foreground))
        if text_palette is not None:
            option.palette = text_palette

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        entry = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, TranslationEntry):
            super().paint(painter, option, index)
            return

        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        is_selected = bool(styled.state & QStyle.StateFlag.State_Selected)

        if not is_selected and styled.backgroundBrush.style() != Qt.BrushStyle.NoBrush:
            painter.fillRect(option.rect, styled.backgroundBrush)
        styled.backgroundBrush = QBrush()

        if index.column() == COL_CONTEXT:
            text = styled.text
            styled.text = ""
            # The base delegate would reload the field text from the model.
            widget = styled.widget or self._table
            widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, widget)
            if text:
                self._paint_field_badge(painter, styled, entry, text, is_selected=is_selected)
        else:
            super().paint(painter, styled, index)

        if not is_selected:
            painter.save()
            painter.setPen(QPen(self._stage_palette.row_separator, 1))
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
            painter.restore()

        if index.column() == COL_CHECK:
            accent = self._accent_colors.get(entry.stage)
            if accent is not None:
                painter.fillRect(QRect(option.rect.left(), option.rect.top(), 3, option.rect.height()), accent)

    def _paint_field_badge(
        self,
        painter: QPainter,
        styled: QStyleOptionViewItem,
        entry: TranslationEntry,
        text: str,
        *,
        is_selected: bool,
    ) -> None:
        badge = self._stage_palette.field_badge
        available = styled.rect.adjusted(6, 4, -6, -4)
        if available.width() <= 0 or available.height() <= 0:
            return
        metrics = QFontMetrics(styled.font)
        width = min(available.width(), metrics.horizontalAdvance(text) + 14)
        pill = QRect(available)
        pill.setWidth(max(0, width))
        pill.moveLeft(available.x() + max(0, (available.width() - pill.width()) // 2))
        elided = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, pill.width() - 10))
        if is_selected:
            fill = QColor(255, 255, 255, 38)
            border = QColor(255, 255, 255, 72)
            text_color = styled.palette.color(QPalette.ColorRole.HighlightedText)
        else:
            fill = badge.background
            border = badge.border
            stage_style = self._stage_palette.stages.get(entry.stage)
            text_color = (
                stage_style.muted_text
                if stage_style is not None and stage_style.muted_text is not None
                else badge.foreground
            )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(styled.font)
        painter.setBrush(fill)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(pill, 5, 5)
        painter.setPen(text_color)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, elided)
        painter.restore()

    def _background(self, entry: TranslationEntry, column: int) -> QBrush | None:
        del column
        return self._stage_backgrounds.get(str(entry.stage))

    @staticmethod
    def _text_palette(base: QPalette, foreground: QBrush) -> QPalette:
        palette = QPalette(base)
        palette.setBrush(QPalette.ColorRole.Text, foreground)
        return palette


__all__ = ["TranslationThemeDelegate"]
