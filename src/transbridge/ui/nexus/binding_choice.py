# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Show what the selected Nexus file can be used for in this project."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QRadioButton, QVBoxLayout, QWidget

from transbridge.application.nexus.contracts import NexusAccount, Selection
from transbridge.ui.foundation.components import WrappingLabel
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .presentation import action, badge, note, section


class BindingChoice(QWidget):
    changed = pyqtSignal()

    def __init__(self, selection: Selection | None, account: NexusAccount | None, *, tracked: bool, browse):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.mode = "browse"
        if not selection:
            title = "跟踪原版和发布汉化" if account else "连接 Nexus Mods"
            card, content = section(title, icon="cloud", hero=True)
            content.addWidget(
                note(
                    "选择原版文件来检查更新，或选一个汉化页面发布汉化包。"
                    if account
                    else "连接账号后就能选择原版文件和汉化页面。"
                )
            )
            layout.addWidget(card)
            return

        card, content = section(selection.page.name, icon="cloud", hero=True)
        layout.addWidget(card)
        file, version = selection.file, selection.version
        name = file.name if file else "在此页面添加新文件"
        content.addWidget(WrappingLabel(f"{name} · {version.version}" if version else name))
        links = QHBoxLayout()
        links.addWidget(action("更换页面或文件", browse, quiet=True))
        links.addStretch()
        details = action("查看详情", None, quiet=True)
        details.setCheckable(True)
        links.addWidget(details)
        content.addLayout(links)
        info = [f"天际特别版 · 页面 {selection.page.page_id}"]
        if selection.page.author:
            info.append(f"作者 {selection.page.author}")
        if file:
            info.append(f"文件编号 {file.file_id}")
        if version:
            info.append(f"版本编号 {version.version_id}")
        info.append(f"账号 {account.name}（{account.account_id}）")
        self._details = note("\n".join(info))
        self._details.hide()
        details.toggled.connect(self._details.setVisible)
        details.toggled.connect(lambda shown: details.setText("收起详情" if shown else "查看详情"))
        content.addWidget(self._details)

        options = {}
        if file:
            options["track"] = "跟踪原版"
        if selection.page.can_publish:
            options["target"] = "用作汉化页面"
        if tracked and version:
            options["adapt"] = "确认适配"
        self.mode = next(reversed(options), "target")
        if len(options) > 1:
            modes = FilterFlowLayout()
            modes.setSpacing(12)
            for key, text in options.items():
                button = QRadioButton(text)
                modes.addWidget(button)
                button.setChecked(self.mode == key)
                button.toggled.connect(lambda checked, mode=key: self._choose(mode) if checked else None)
            content.addLayout(modes)
        elif options:
            content.addWidget(badge("原版" if file else "汉化页面", "info"))

    def _choose(self, mode):
        self.mode = mode
        self.changed.emit()
