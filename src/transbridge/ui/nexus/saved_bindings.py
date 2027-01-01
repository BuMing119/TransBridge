# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compact, removable project links. Names are display data, never project authority."""

from __future__ import annotations

from PyQt6 import sip
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from transbridge.application.nexus.catalog import browse_page
from transbridge.application.nexus.contracts import NexusError
from transbridge.application.projects.nexus_binding import NexusTarget, NexusTrack
from transbridge.application.tasks import TaskCancelled
from transbridge.ui.foundation.components import WrappingLabel, make_separator
from transbridge.ui.foundation.components.review import literal_tooltip

from .presentation import action, badge, note, section


def _read_pages(catalog, requests, cancelled):
    results = {}
    for page_id, mod_id in requests:
        if cancelled():
            raise TaskCancelled()
        page, files = browse_page(catalog, page_id, expected_mod_id=mod_id, verify_owner=False)
        results[page_id] = (page.name, {file.file_id: file.name for file in files})
    return results


def _details(value):
    fields = [f"页面编号 {value.page_id}"]
    if value.file_id:
        fields.append(f"文件编号 {value.file_id}")
    if isinstance(value, NexusTarget):
        fields.append(f"账号编号 {value.account_id}")
        if value.scheme_id:
            fields.append(f"方案编号 {value.scheme_id}")
    elif value.evidence:
        fields.append(f"版本编号 {value.evidence[0].version_id}")
    return "\n".join(fields)


class SavedBindings(QWidget):
    """Keep local links usable offline. Fetch display names only on explicit request."""

    remove_requested = pyqtSignal(object)
    names_changed = pyqtSignal()

    def __init__(self, *, binding, account, selection, labels):
        super().__init__()
        self._account = account
        self._labels = labels
        self._schemes = {}
        self._pages = {}
        if selection:
            names = {file.file_id: file.name for file in selection.files}
            if selection.file:
                names[selection.file.file_id] = selection.file.name
            self._pages[selection.page.page_id] = selection.page.name, names
        self._values = (*binding.tracks, *binding.targets)
        self._rows = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        self._toggle = action(f"已关联（{len(self._values)}）", None, icon="list-details", quiet=True)
        self._toggle.setCheckable(True)
        head.addWidget(self._toggle)
        head.addStretch()
        self._read = action("查页面名称", None, icon="refresh", quiet=True)
        head.addWidget(self._read)
        layout.addLayout(head)
        self._failure = note()
        self._failure.hide()
        layout.addWidget(self._failure)
        self._content = QWidget()
        rows = QVBoxLayout(self._content)
        rows.setContentsMargins(0, 0, 0, 0)
        for value in self._values:
            rows.addWidget(make_separator())
            self._add_row(value, rows)
        layout.addWidget(self._content)
        self._toggle.toggled.connect(self._expand)
        self._toggle.setChecked(selection is None)
        self._expand(self._toggle.isChecked())
        self._render()
        if not self._values:
            self.hide()

    def _add_row(self, value, rows):
        line = QHBoxLayout()
        upstream = isinstance(value, NexusTrack)
        line.addWidget(badge("原版" if upstream else "汉化", "info" if upstream else "neutral"))
        title = WrappingLabel()
        line.addWidget(title, 1)
        remove = action("解除…", lambda: self.remove_requested.emit(value), quiet=True)
        line.addWidget(remove, alignment=Qt.AlignmentFlag.AlignTop)
        rows.addLayout(line)
        detail = note()
        rows.addWidget(detail)
        self._rows[value] = title, detail, remove

    def _expand(self, expanded):
        self._content.setVisible(expanded)
        self._failure.setVisible(expanded and bool(self._failure.text()))
        self._read.setVisible(bool(expanded and self._account and self._missing()))

    def _missing(self):
        return {
            v.page_id: v.mod_id
            for v in self._values
            if v.page_id not in self._pages or (v.file_id and v.file_id not in self._pages[v.page_id][1])
        }

    def _render(self):
        for value, (title, detail, remove) in self._rows.items():
            title.setToolTip(literal_tooltip(_details(value)))
            sources = "、".join(self._labels.get(s, "文件已移除") for s in value.source_ids) or "整个工程"
            if isinstance(value, NexusTrack):
                state = f"已适配 {value.evidence[0].version}" if value.evidence else "待确认版本"
            else:
                state = self._schemes.get(value.scheme_id, "指定方案") if value.scheme_id else "默认方案"
                if self._account and value.account_id != self._account.account_id:
                    state += " · 其他账号"
            name, subtitle = self.name(value), sources
            if value.page_id not in self._pages:
                name, subtitle = subtitle, name
            title.setText(name)
            detail.setText(f"{subtitle} · {state}")
            remove.setAccessibleName(f"解除 {name} 的关联")

    def name(self, value):
        page, files = self._pages.get(value.page_id, (f"Nexus 页面 {value.page_id}", {}))
        if value.file_id is None:
            return f"{page} · 新文件"
        same_page = list(dict.fromkeys(v.file_id for v in self._values if v.page_id == value.page_id and v.file_id))
        default = "" if len(same_page) == 1 else f"文件 {same_page.index(value.file_id) + 1}"
        filename = files.get(value.file_id) or default
        return f"{page} · {filename}" if filename else page

    def describe(self, value):
        title, detail, _ = self._rows[value]
        return f"{title.text()}\n{detail.text()}"

    def removal_card(self, value):
        upstream = isinstance(value, NexusTrack)
        title = "停止跟踪这个原版？" if upstream else "解除这个汉化页面的关联？"
        card, content = section(title, icon="cloud", hero=True)
        content.addWidget(WrappingLabel(self.describe(value)))
        warning = "已发布的文件不受影响。"
        if upstream:
            warning = "检查更新时会跳过这个原版。"
            if value.evidence:
                warning += "工程中已确认的适配版本也会清除。"
        content.addWidget(note(warning))
        toggle = action("查看详情", None, quiet=True)
        toggle.setCheckable(True)
        details = note(_details(value))
        details.hide()
        toggle.toggled.connect(details.setVisible)
        toggle.toggled.connect(lambda shown: toggle.setText("收起详情" if shown else "查看详情"))
        content.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        content.addWidget(details)
        return card

    def set_schemes(self, names):
        self._schemes = names
        self._render()

    def enable_lookup(self, jobs, catalog, current):
        def start():
            requested = tuple(self._missing().items())
            expected_account = self._account.account_id
            self._read.setEnabled(False)
            self._read.setText("读取中…")
            self._failure.hide()

            def read(cancelled, progress):
                service = catalog()
                if service.account.account_id != expected_account:
                    raise NexusError("账号已切换，请重新打开。")
                return _read_pages(service, requested, cancelled)

            def loaded(pages):
                if not sip.isdeleted(self) and current():
                    self._pages.update(pages)
                    self._read.setEnabled(True)
                    self._read.setText("重试")
                    self._failure.setText("页面未列出部分已关联文件。" if self._missing() else "")
                    self._expand(self._toggle.isChecked())
                    self._render()
                    self.names_changed.emit()

            def failed(message):
                if not sip.isdeleted(self) and current():
                    self._failure.setText(message)
                    self._failure.setVisible(self._toggle.isChecked())
                    self._read.setEnabled(True)
                    self._read.setText("重试")

            jobs.submit("读取 Nexus 页面和文件名", read, loaded, failed)

        self._read.clicked.connect(start)
