# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Selectable installer text with a theme-aware, word-level comparison."""

from difflib import SequenceMatcher
import re

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QFont, QPalette, QTextCursor
from PyQt6.QtWidgets import QPlainTextEdit, QSizePolicy, QTextEdit

# CJK scripts can change one character in the middle of a continuous run.
_TOKENS = re.compile(r"[^\W\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+|.", re.DOTALL)


def _token_positions(words):
    offsets = [0]
    for word in words:
        # QTextCursor positions count UTF-16 code units, including astral characters.
        offsets.append(offsets[-1] + len(word.encode("utf-16-le")) // 2)
    return offsets


def changed_ranges(previous, current):
    """Bound comparison work in the GUI for lengthy or repetitive descriptions."""
    if not previous or not current or previous == current or len(previous) + len(current) > 16_384:
        return (), ()
    old = _TOKENS.findall(previous)
    new = _TOKENS.findall(current)
    if len(old) + len(new) > 4096:
        return (), ()
    old_pos, new_pos = _token_positions(old), _token_positions(new)
    removed, added = [], []
    for tag, start, end, other_start, other_end in SequenceMatcher(None, old, new).get_opcodes():
        if tag != "equal":
            if start != end:
                removed.append((old_pos[start], old_pos[end]))
            if other_start != other_end:
                added.append((new_pos[other_start], new_pos[other_end]))
    return removed, added


class SourceText(QPlainTextEdit):
    """Fit short names on a single line and keep longer descriptions scrollable."""

    def __init__(self, *, previous=False):
        super().__init__()
        self._previous = previous
        self._ranges = ()
        self.setReadOnly(True)
        self.setFrameShape(self.Shape.NoFrame)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(1)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self._fit()

    def _fit(self):
        lines = min(max(self.document().lineCount(), 1), 4)
        height = lines * self.fontMetrics().height() + 6
        if self.minimumHeight() != height:
            self.setFixedHeight(height)

    def set_ranges(self, ranges):
        self._ranges = ranges
        selections = []
        role = QPalette.ColorRole.BrightText if self._previous else QPalette.ColorRole.LinkVisited
        for start, end in ranges:
            selection = QTextEdit.ExtraSelection()
            selection.cursor = self.textCursor()
            selection.cursor.setPosition(start)
            selection.cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection.format.setForeground(self.palette().color(role))
            selection.format.setFontWeight(QFont.Weight.Bold)
            selection.format.setFontStrikeOut(self._previous)
            selection.format.setFontUnderline(not self._previous)
            selections.append(selection)
        self.setExtraSelections(selections)

    def changeEvent(self, event):  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            self.set_ranges(self._ranges)
        if event.type() == QEvent.Type.FontChange:
            self._fit()
