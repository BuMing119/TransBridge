# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workspace-style navigation for reviewing one translation or its files."""

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton

from transbridge.ui.foundation.tabler_icons import tabler_icon


class ReviewNavigation(QFrame):
    def __init__(self, pages, *, has_installer, notice_count):
        super().__init__()
        self.setObjectName("shellModeSelector")
        self.setAccessibleName("翻译视图")
        self._pages = pages
        self._group = QButtonGroup(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        for i, (text, icon) in enumerate((
            ("翻译内容", "language"),
            ("安装预览", "layout-dashboard"),
            ("打包文件", "package"),
            (f"提醒 {notice_count}", "alert-triangle"),
        )):
            if (i == 1 and not has_installer) or (i == 3 and not notice_count):
                continue
            button = QPushButton(text)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setProperty("iconName", icon)
            self._group.addButton(button, i)
            layout.addWidget(button)
        self._group.button(0).setChecked(True)
        self._group.idClicked.connect(pages.setCurrentIndex)
        pages.currentChanged.connect(self._sync)
        self._refresh_icons()
        for sequence, step in (("Ctrl+Tab", 1), ("Ctrl+Shift+Tab", -1)):
            key = QShortcut(QKeySequence(sequence), pages.parentWidget())
            key.setContext(Qt.ShortcutContext.WindowShortcut)
            key.activated.connect(lambda offset=step: self._step(offset))

    def _sync(self, index):
        if button := self._group.button(index):
            button.setChecked(True)

    def _step(self, step):
        buttons = self._group.buttons()
        active = buttons.index(self._group.checkedButton())
        buttons[(active + step) % len(buttons)].click()

    def changeEvent(self, event):  # noqa: N802 - Qt
        super().changeEvent(event)
        if event.type() in {QEvent.Type.PaletteChange, QEvent.Type.DevicePixelRatioChange}:
            self._refresh_icons()

    def _refresh_icons(self):
        for button in self._group.buttons():
            button.setIcon(tabler_icon(self, button.property("iconName"), 16))
