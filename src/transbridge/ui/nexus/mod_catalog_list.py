# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compact Nexus directory rows with native list selection and keyboard focus."""

from collections import Counter

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QSizePolicy, QWidget

from transbridge.application.nexus.catalog import TeamPage
from transbridge.ui.foundation.components import ElidedLabel
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.tabler_icons import tabler_icon

from .presentation import badge


class ModCatalogList(QListWidget):
    """A click or Return opens a page. Arrow-key navigation never queries the service."""

    requested = pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("startCenterProjectList")
        self.setAccessibleName("我的 Mod，按回车查看文件")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.itemClicked.connect(self.requested.emit)
        QApplication.instance().paletteChanged.connect(self._icons)

    def set_team(self, team: TeamPage) -> None:
        self.clear()
        names = Counter(entry.page.name for entry in team.items)
        for entry in team.items:
            page = entry.page
            owner = entry.affiliation == "owner"
            role = "我的" if owner else "协作"
            title = page.name if names[page.name] == 1 else f"#{page.page_id} · {page.name}"
            row = QWidget()
            row.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(10, 9, 10, 9)
            layout.setSpacing(9)
            icon = QLabel()
            icon.setObjectName("startCreationIcon")
            icon.setFixedSize(32, 32)
            icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(icon)
            name = ElidedLabel(title)
            name.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(name, 1)
            layout.addWidget(badge(role, "info" if owner else "neutral"))
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, page)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{title} · {role}")
            item.setSizeHint(QSize(0, row.sizeHint().height()))
            item.setToolTip(literal_tooltip(f"{page.name}\n{page.url}"))
            self.addItem(item)
            self.setItemWidget(item, row)
        self._icons(self.palette())

    def _icons(self, palette) -> None:
        icon = tabler_icon(self, "package", 18, semantic="accent", palette=palette)
        for index in range(self.count()):
            row = self.itemWidget(self.item(index))
            row.findChild(QLabel, "startCreationIcon").setPixmap(icon.pixmap(18, 18))

    def filter_rows(self, text: str) -> int:
        query = text.casefold().strip()
        shown = 0
        for index in range(self.count()):
            item = self.item(index)
            page = item.data(Qt.ItemDataRole.UserRole)
            item.setHidden(query not in f"{page.name} #{page.page_id}".casefold())
            shown += not item.isHidden()
        self.setVisible(shown > 0)
        self.updateGeometry()
        return shown

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        rows = sum(not self.item(index).isHidden() for index in range(self.count()))
        return QSize(240, 2 * self.frameWidth() + self.sizeHintForRow(0) * min(6, rows))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(140, self.sizeHint().height())

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter}:
            self.requested.emit(self.currentItem())
            event.accept()
            return
        super().keyPressEvent(event)
