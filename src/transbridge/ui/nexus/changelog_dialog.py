# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Page changelogs are reference material, never file-chain evidence."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QDialog, QFrame, QScrollArea, QVBoxLayout, QWidget

from transbridge.application.nexus.contracts import ModPage
from transbridge.ui.foundation.components import WrappingLabel, configure_dialog, make_separator
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .presentation import action, heading, note, section

if TYPE_CHECKING:
    from transbridge.application.nexus.catalog import Changelog
    from transbridge.application.nexus.checks import CheckRow
    from transbridge.application.projects.nexus_binding import NexusTarget, NexusTrack


def open_official_page(item: NexusTrack | NexusTarget) -> bool:
    return QDesktopServices.openUrl(QUrl(ModPage(item.page_id, item.mod_id, "").url))


class ChangelogDialog(QDialog):
    """Keep the request bound to the selected track even if the list refreshes."""

    def __init__(self, parent, *, row: CheckRow, jobs, catalog) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("原版更新日志")
        self.resize(540, 460)
        self._active = True
        self.finished.connect(self._close_view)
        self._jobs = jobs
        self._catalog = catalog
        self._track = row.track
        self._version = row.latest.version if row.latest else None
        self._logs = ()
        self._shown = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setAccessibleName("原版页面更新日志")
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(heading(row.original_page_name or row.project_name))
        if self._version:
            column.addWidget(note(f"文件版本 {self._version}"))
        panel, content = section()
        self.status = note()
        content.addWidget(self.status)
        self.entries = QVBoxLayout()
        content.addLayout(self.entries)
        self.more = action("显示更多", self._append, quiet=True)
        self.more.hide()
        content.addWidget(self.more)
        column.addWidget(panel)
        column.addStretch()
        area.setWidget(body)
        layout.addWidget(area, 1)
        buttons = FilterFlowLayout()
        buttons.setSpacing(6)
        self.retry = action("重试", self._read, icon="refresh")
        buttons.addWidget(self.retry)
        buttons.addWidget(action("原版页面", self._browse, icon="cloud", quiet=True))
        buttons.addWidget(action("关闭", self.reject))
        layout.addLayout(buttons)
        self._read()

    def _read(self) -> None:
        self.retry.hide()
        self.status.setText("正在读取更新日志…")
        catalog, mod_id = self._catalog, self._track.mod_id

        def failed(message: str) -> None:
            if self._active:
                self.status.setText(message)
                self.retry.show()

        self._jobs.submit("读取原版更新日志", lambda *_: catalog().changelogs(mod_id), self._display, failed)

    def _display(self, logs: tuple[Changelog, ...]) -> None:
        if not self._active:
            return
        self._logs = logs
        if not logs:
            self.status.setText("原版页面尚无更新日志。")
        elif self._version and not any(log.version == self._version for log in logs):
            self.status.setText("没有与所选文件版本同名的日志。")
        else:
            self.status.hide()
        self._append()

    def _append(self) -> None:
        for log in self._logs[self._shown : self._shown + 10]:
            if self._shown:
                self.entries.addWidget(make_separator(self))
            self.entries.addWidget(heading(f"页面版本 {log.version}"))
            entries = "\n".join(f"• {entry}" for entry in log.entries)
            self.entries.addWidget(WrappingLabel(entries or "没有记录"))
            self._shown += 1
        self.more.setVisible(self._shown < len(self._logs))

    def _browse(self) -> None:
        if not open_official_page(self._track):
            self.status.setText("无法打开网页，请检查默认浏览器设置。")
            self.status.show()

    def _close_view(self) -> None:
        self._active = False
        self.deleteLater()
