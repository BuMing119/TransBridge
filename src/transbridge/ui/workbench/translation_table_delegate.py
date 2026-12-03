# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Theme-aware item painting for the Workbench translation table."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPalette
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from transbridge.converter.translation_entry import STAGE_HIDDEN, TranslationEntry
from transbridge.ui.foundation.adapters import DomainBrushes, ThemeView
from transbridge.ui.project_labels import entry_label_key

from ._theme_support import readable_user_color
from .stage_row_paint import DelegatePaletteWatch, StagePaintCache, foreground_palette, item_color_group, monospace_font
from .stage_row_palette import is_dark_theme_snapshot
from .translation_table_columns import COL_CHECK, COL_CONTEXT, COL_KEY, COL_MARK, COL_TRANSLATION

if TYPE_CHECKING:
    from .translation_table import TranslationTable


class TranslationThemeDelegate(QStyledItemDelegate):
    """Paint theme state from entry identity without mutating table items."""

    def __init__(self, table: TranslationTable, theme_view: ThemeView | None) -> None:
        super().__init__(table)
        self._domain: DomainBrushes | None = None
        self._paint_cache = StagePaintCache()
        self._override_is_dark: bool | None = None
        self._text_palettes = {}
        self._domain_factory = DomainBrushes if theme_view is None else theme_view.domain_brushes
        self._revision = 0
        self._palette_watch = DelegatePaletteWatch(self)
        if theme_view is not None:
            self.apply_theme(theme_view.snapshot())
            theme_view.subscribe(table, self.apply_theme)

    @property
    def revision(self) -> int:
        return self._revision

    def row_background_color(self, stage: int) -> QColor | None:
        """Return the configured row tint color for a stage, or None when un-tinted."""

        base = self.parent().palette()
        style = self._paint_cache.resolve(base, base.currentColorGroup(), self._override_is_dark).palette.stages.get(
            stage
        )
        return None if style is None else style.row_background

    def accent_bar_color(self, stage: int) -> QColor | None:
        """Return the configured left accent bar color for a stage, or None."""

        base = self.parent().palette()
        brush = self._paint_cache.resolve(base, base.currentColorGroup(), self._override_is_dark).accents.get(stage)
        return brush.color() if brush is not None else None

    def setEditorData(self, editor, index) -> None:  # noqa: N802 - Qt override
        value = index.data(Qt.ItemDataRole.EditRole)
        if index.column() == COL_TRANSLATION:
            # Row metadata refreshes also notify the translation cell. Reapplying
            # its unchanged committed value would discard the user's live draft.
            if editor.property("tbTranslationValue") == value:
                return
            editor.setProperty("tbTranslationValue", value)
        super().setEditorData(editor, index)

    def apply_theme(self, snapshot) -> None:
        try:
            domain = self._domain_factory(snapshot)
        except Exception:  # noqa: BLE001 - retain last-good brushes on adapter failure
            return
        self._domain = domain
        self._override_is_dark = is_dark_theme_snapshot(snapshot)
        self._text_palettes.clear()
        self._palette_watch.refresh()
        self._revision = snapshot.revision
        self.parent().viewport().update()

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: N802 - Qt override
        self._prepare_cell(option, index)

    def _prepare_palette(self, base):
        self._paint_cache.prepare(base, self._override_is_dark)
        self._workbench_palettes(base)

    def _workbench_palettes(self, base):
        key = base.cacheKey()
        if key not in self._text_palettes:
            if len(self._text_palettes) >= 8:
                del self._text_palettes[next(iter(self._text_palettes))]
            key_palette = source_palette = None
            if self._domain is not None:
                key_palette = foreground_palette(base, self._domain.stage(0).foreground)
                source_palette = foreground_palette(base, self._domain.translation("source").foreground)
            self._text_palettes[key] = (key_palette, source_palette, {})
        return self._text_palettes[key]

    def _prepare_cell(self, option, index):
        base = option.palette
        paints = self._paint_cache.resolve(base, item_color_group(option), self._override_is_dark)
        key_palette, source_palette, label_palettes = self._workbench_palettes(base)
        super().initStyleOption(option, index)
        entry = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, TranslationEntry):
            return
        if index.column() == COL_KEY:
            option.textElideMode = Qt.TextElideMode.ElideMiddle
        if index.column() in (COL_KEY, COL_CONTEXT):
            option.font = monospace_font(option.font)
        if entry.stage in paints.backgrounds:
            option.backgroundBrush = paints.backgrounds[entry.stage]

        text_palette: QPalette | None = None
        if entry.stage == STAGE_HIDDEN:
            text_palette = paints.hidden_palette
            if index.column() == COL_TRANSLATION and not entry.translation:
                option.font.setItalic(True)
        elif index.column() == COL_KEY:
            text_palette = key_palette
        elif index.column() == COL_CONTEXT:
            text_palette = paints.field_palette
        elif index.column() == COL_TRANSLATION:
            if not entry.translation:
                option.font.setItalic(True)
                text_palette = source_palette
        elif index.column() == COL_MARK:
            table = self.parent()
            labels = table._entry_labels.get(entry_label_key(entry), set()) if entry.id else set()
            if labels:
                raw = table._label_library.get(next(iter(labels)), {}).get("color")
                text_palette = self._label_palette(raw, base, label_palettes)
        if text_palette is not None:
            option.palette = text_palette
        return paints

    @staticmethod
    def _label_palette(raw, base, cache):
        color_name = raw if isinstance(raw, str) else ""
        if color_name not in cache:
            if len(cache) >= 128:
                del cache[next(iter(cache))]
            cache[color_name] = foreground_palette(base, QBrush(readable_user_color(raw, base)))
        return cache[color_name]

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        entry = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, TranslationEntry):
            super().paint(painter, option, index)
            return

        styled = QStyleOptionViewItem(option)
        paints = self._prepare_cell(styled, index)
        is_selected = bool(styled.state & QStyle.StateFlag.State_Selected)

        if not is_selected and styled.backgroundBrush.style() != Qt.BrushStyle.NoBrush:
            painter.fillRect(option.rect, styled.backgroundBrush)
        styled.backgroundBrush = paints.no_brush

        text = styled.text if index.column() == COL_CONTEXT else ""
        if text:
            styled.text = ""
        widget = styled.widget or self.parent()
        widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, widget)
        if text:
            paints.paint_badge(painter, styled, entry.stage, text, styled.rect.adjusted(6, 4, -6, -4), is_selected)

        if not is_selected:
            painter.save()
            painter.setPen(paints.separator)
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
            painter.restore()

        if index.column() == COL_CHECK:
            accent = paints.accents.get(entry.stage)
            if accent is not None:
                painter.fillRect(QRect(option.rect.left(), option.rect.top(), 3, option.rect.height()), accent)


__all__ = ["TranslationThemeDelegate"]
