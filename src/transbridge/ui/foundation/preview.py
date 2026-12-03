# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Isolated theme preview widgets that never mutate application state."""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .components import ComponentKind, ComponentStyle, SemanticState, StatusBadge, ThemedCard, make_primary_button
from .components.review import wrap_review_table
from .theme_service import ThemeSnapshot
from .visual_style import compile_application_stylesheet

_PALETTE_ROLES = {role.name.lower(): role for role in QPalette.ColorRole}


def _preview_stylesheet(snapshot: ThemeSnapshot) -> str:
    # Qt resolves QSS palette(...) against QApplication, even on a widget with a local palette.
    # Use the same component rules, resolving only their colour roles for this isolated subtree.
    def candidate_color(match: re.Match[str]) -> str:
        role = _PALETTE_ROLES[match[1].replace("-", "")]
        return snapshot.palette.color(role).name(QColor.NameFormat.HexArgb)

    return re.sub(r"palette\(([a-z-]+)\)", candidate_color, compile_application_stylesheet(snapshot))


class ThemePreviewWidget(ThemedCard):
    """Render a small component matrix under a candidate root palette."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("theme-preview")
        self.setAutoFillBackground(True)
        self.setAccessibleName("主题预览")
        self._snapshot: ThemeSnapshot | None = None
        self._fingerprint: str | None = None
        self._apply_count = 0
        self._disposed = False
        self._build_ui()

    @property
    def snapshot(self) -> ThemeSnapshot | None:
        return self._snapshot

    @property
    def apply_count(self) -> int:
        return self._apply_count

    @property
    def disposed(self) -> bool:
        return self._disposed

    def show_snapshot(self, snapshot: ThemeSnapshot) -> bool:
        if self._disposed:
            raise RuntimeError("theme_preview_disposed")
        if snapshot.fingerprint == self._fingerprint:
            return False
        self._snapshot = snapshot
        self._fingerprint = snapshot.fingerprint
        self._apply_count += 1
        self.setPalette(QPalette(snapshot.palette))
        self.setStyleSheet(_preview_stylesheet(snapshot))
        self.update()
        return True

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        self._snapshot = None
        self._fingerprint = None
        self.setUpdatesEnabled(False)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        title = QLabel("标题与正文")
        title.setAccessibleName("主题预览标题")
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)

        grid = QGridLayout()
        grid.addWidget(QLabel("控件状态"), 0, 0, 1, 2)
        grid.addWidget(QLabel("输入"), 1, 0)
        self._input = QLineEdit("示例内容")
        self._input.setAccessibleName("预览输入框")
        ComponentStyle.apply_static(self._input, ComponentKind.INPUT)
        grid.addWidget(self._input, 1, 1)
        grid.addWidget(make_primary_button("主要操作"), 2, 0)
        disabled = QPushButton("已禁用")
        ComponentStyle.apply_static(disabled, ComponentKind.BUTTON)
        disabled.setEnabled(False)
        grid.addWidget(disabled, 2, 1)
        layout.addLayout(grid)

        status_row = QWidget(self)
        status_layout = QGridLayout(status_row)
        status_layout.setContentsMargins(0, 0, 0, 0)
        for column, (text, state) in enumerate((
            ("✓ 成功", SemanticState.SUCCESS),
            ("! 警告", SemanticState.WARNING),
            ("× 错误", SemanticState.ERROR),
        )):
            label = StatusBadge(text, state)
            label.setProperty("tbStageBadge", True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            status_layout.addWidget(label, 0, column)
        layout.addWidget(status_row)

        self._table = QTableWidget(2, 2, self)
        self._table.setAccessibleName("主题预览表格")
        self._table.setTabKeyNavigation(False)
        self._table.setHorizontalHeaderLabels(("状态", "说明"))
        self._table.setItem(0, 0, QTableWidgetItem("已选择"))
        self._table.setItem(0, 1, QTableWidgetItem("当前行"))
        self._table.setItem(1, 0, QTableWidgetItem("普通"))
        self._table.setItem(1, 1, QTableWidgetItem("另一行"))
        self._table.selectRow(0)
        self._table.setMaximumHeight(105)
        layout.addWidget(wrap_review_table(self._table, self))


__all__ = ["ThemePreviewWidget"]
