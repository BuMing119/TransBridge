# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Keep Nexus views alive when navigating or returning from simple mode."""

from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QKeyEvent, QShowEvent
from PyQt6.QtWidgets import QFrame, QScrollArea, QTabWidget, QWidget

from transbridge.ui.foundation.tabler_icons import tabler_icon
from transbridge.ui.shell.action_catalog import DEFAULT_ACTION_CATALOG
from transbridge.ui.shell.nexus_actions import NEXUS_PAGES

_ICONS = {"mods": "cloud", "release": "cloud-upload", "history": "clock-hour-3", "translations": "language"}


class NexusWidget(QTabWidget):
    page_changed = pyqtSignal(str)
    back_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("nexusWorkspace")
        self.setAccessibleName("Nexus Mods")
        self.setDocumentMode(True)
        self.setUsesScrollButtons(True)
        self.tabBar().setObjectName("nexusNavigation")
        self.tabBar().setExpanding(False)
        self.tabBar().setDrawBase(False)
        self.tabBar().setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tabBar().setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(18, 18))
        self._compact = False
        self.tabBar().setAccessibleName("Nexus Mods 功能分类")
        self._pages: dict[str, QScrollArea] = {}
        for intent, key in NEXUS_PAGES.items():
            label = DEFAULT_ACTION_CATALOG.get(intent).label
            area = QScrollArea(self)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setAccessibleName(label)
            area.setWidgetResizable(True)
            area.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self._pages[key] = area
            self.addTab(area, label)
        self._refresh_icons()
        self.currentChanged.connect(self._notify_visible_page)

    def _refresh_icons(self) -> None:
        for index, key in enumerate(self._pages):
            icon = QIcon() if self._compact else tabler_icon(self, _ICONS[key], self.iconSize().width())
            self.setTabIcon(index, icon)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        metrics = self.tabBar().fontMetrics()
        normal_width = sum(metrics.horizontalAdvance(self.tabText(i)) + 68 for i in range(self.count()))
        compact = event.size().width() < normal_width
        if self._compact != compact:
            self._compact = compact
            bar = self.tabBar()
            bar.setProperty("tbNexusCompact", compact)
            bar.style().unpolish(bar)
            bar.style().polish(bar)
            self._refresh_icons()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.DevicePixelRatioChange) and hasattr(self, "_pages"):
            self._refresh_icons()

    def set_page(self, key: str, page: QWidget) -> None:
        self._pages[key].setWidget(page)

    def show_page(self, key: str) -> None:
        self.setCurrentWidget(self._pages[key])

    @property
    def current_page(self) -> str:
        return next(key for key, area in self._pages.items() if area is self.currentWidget())

    def _notify_visible_page(self) -> None:
        if self.isVisible():
            self.page_changed.emit(self.current_page)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._notify_visible_page()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self.back_requested.emit()
            return
        super().keyPressEvent(event)
