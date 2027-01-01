# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One visible translation. Actions retain this row's real project and source."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QBoxLayout, QHBoxLayout, QMenu, QProgressBar, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ElidedLabel
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.shell.start_translation_progress import TranslationProgressBar

from .presentation import action, badge, note
from .translation_model import checked_time, source_text, version_text

if TYPE_CHECKING:
    from transbridge.application.nexus.checks import CheckRow


def _statuses(row: CheckRow) -> list[tuple[str, str]]:
    states = []
    if row.error or row.update_status == "检查失败":
        states.append(("检查失败", "error"))
    if row.update_status == "有更新":
        states.append(("原版有更新", "warning"))
    if row.release_status == "待发布":
        states.append(("待发布", "info"))
    if not states:
        if "待核实" in (row.update_status, row.release_status):
            states.append(("待核实", "warning"))
        elif row.release_status in ("已同步", "已发布"):
            states.append((row.release_status, "success"))
        elif row.update_status == "已适配":
            states.append(("已适配", "success"))
        else:
            states.append(("未确认" if row.checked_at else "未检查", "neutral"))
    return states


def _progress(row: CheckRow) -> QWidget | None:
    total, done = row.total, row.translated
    if not total or done is None or not 0 <= done <= total:
        return None
    panel = QWidget()
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
    text = f"已译 {done:,} / {total:,}"
    if row.questionable:
        text += f" · {row.questionable:,} 条存疑"
    layout.addWidget(note(text))
    if row.proofread is not None and row.questionable is not None:
        bar = TranslationProgressBar()
        bar.set_counts(total, done, row.proofread, row.questionable)
    else:
        bar = QProgressBar()
        bar.setRange(0, total)
        bar.setValue(done)
    bar.setAccessibleName(f"工程翻译进度，{text}")
    bar.setTextVisible(False)
    bar.setFixedHeight(6)
    layout.addWidget(bar)
    return panel


def _title(text: str, *, primary=False, secondary=False) -> ElidedLabel:
    label = ElidedLabel()
    if primary or secondary:
        label.setProperty("tbStartPanelHeading" if primary else "tbSecondary", True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.set_full_text(text)
    label.setToolTip(literal_tooltip(text))
    return label


def _details(row: CheckRow) -> QWidget:
    panel = QWidget()
    form = QVBoxLayout(panel)
    form.setContentsMargins(0, 4, 0, 4)
    form.setSpacing(4)
    for label, value in (
        ("工程", row.project_name),
        ("来源", source_text(row)),
        ("翻译版本", row.variant_name),
        ("译名方案", row.scheme_name),
        ("版本", version_text(row)),
    ):
        if value:
            form.addWidget(note(f"{label}　{value}"))
    if row.track:
        original = row.original_page_name or f"页面 #{row.track.page_id}"
        form.addWidget(note("原版　" + " · ".join(filter(None, (original, row.original_name, row.update_status)))))
    if row.target:
        target = row.target_page_name or f"页面 #{row.target.page_id}"
        form.addWidget(note("汉化　" + " · ".join(filter(None, (target, row.target_name, row.release_status)))))
    if row.reason and row.reason != row.error:
        form.addWidget(note(row.reason))
    if not row.cached and row.checked_at is not None:
        form.addWidget(note(f"上次检查　{checked_time(row)}"))
    return panel


class TranslationRow(QWidget):
    def __init__(
        self,
        parent,
        row: CheckRow,
        *,
        title: str,
        invoke: Callable[[str, CheckRow], None],
        online: bool,
        can_release: bool,
    ) -> None:
        super().__init__(parent)
        self.row = row
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 3, 0, 3)
        layout.setSpacing(6)
        self._body = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._body.setSpacing(8)
        layout.addLayout(self._body)
        names = QVBoxLayout()
        names.setSpacing(3)
        names.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.title = _title(title, primary=True)
        names.addWidget(self.title)
        subtitle = " · ".join(dict.fromkeys(filter(None, (source_text(row), row.scheme_name, row.target_name))))
        if subtitle:
            names.addWidget(_title(subtitle, secondary=True))
        self.versions = _title(version_text(row))
        names.addWidget(self.versions)
        if not self.versions.full_text:
            self.versions.hide()
        self._body.addLayout(names, 3)
        self.progress = _progress(row)
        if self.progress:
            self._body.addWidget(self.progress, 2)

        controls = QVBoxLayout()
        controls.setSpacing(4)
        self._badges = QHBoxLayout()
        for caption, tone in _statuses(row):
            self._badges.addWidget(badge(caption, tone))
        controls.addLayout(self._badges)
        self.menu = QMenu(self)
        self.menu.setAccessibleName(f"{title} 的操作")
        self._actions = {}
        self._commands = QHBoxLayout()
        self._commands.setSpacing(5)
        can_update = bool(online and row.track and row.update_status != "检查失败")
        if row.error and online:
            self.next_step = "check"
        elif can_update and row.update_status == "有更新":
            self.next_step = "update"
        elif can_release and online and row.release_status == "待发布":
            self.next_step = "release"
        else:
            self.next_step = "open"
        for key, text, enabled, icon in (
            ("open", "打开工程", True, "folder"),
            ("check", "重试" if row.error else "检查更新", online, "refresh"),
            ("update", "更新原版文件", can_update, "download"),
            ("release", "发布预览", can_release, "cloud-upload"),
            ("logs", "原版更新日志", online and row.track, "book"),
            ("upstream", "原版页面", row.track, "cloud"),
            ("translation", "汉化页面", row.target, "cloud"),
        ):
            if not enabled:
                continue
            callback = partial(invoke, key, row)
            if key == self.next_step:
                self.main = action(text, callback, icon=icon)
                self.main.setAccessibleName(f"{text} · {title}")
                self._actions[key] = self.main
            else:
                self._actions[key] = self.menu.addAction(text, callback)
        self.more = action("", self._show_menu, icon="dots", quiet=True)
        self.more.setAccessibleName(f"{title} 的更多操作")
        self.more.setToolTip("更多操作")
        self.expand = action("详情", self._toggle, quiet=True)
        self.expand.setCheckable(True)
        for button in (self.main, self.expand, self.more):
            self._commands.addWidget(button)
        controls.addLayout(self._commands)
        self._body.addLayout(controls, 2)
        if row.error:
            layout.addWidget(note(row.error))
        if row.cached and row.checked_at is not None:
            layout.addWidget(note(f"上次检查　{checked_time(row)}"))
        self.details = _details(row)
        self.details.hide()
        layout.addWidget(self.details)

    def _show_menu(self) -> None:
        self.menu.popup(self.more.mapToGlobal(QPoint(0, self.more.height())))

    def _toggle(self) -> None:
        expanded = self.expand.isChecked()
        self.expand.setText("收起" if expanded else "详情")
        self.details.setVisible(expanded)

    def set_busy(self, busy: bool) -> None:
        for name in ("check", "update"):
            if name in self._actions:
                self._actions[name].setEnabled(not busy)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            for button in (self.main, self.expand, self.more):
                if button.hasFocus():
                    event.accept()
                    button.click()
                    return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        narrow = event.size().width() < self.fontMetrics().horizontalAdvance("项") * 45
        self._body.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        for line in (self._badges, self._commands):
            line.setAlignment(Qt.AlignmentFlag.AlignLeft if narrow else Qt.AlignmentFlag.AlignRight)
