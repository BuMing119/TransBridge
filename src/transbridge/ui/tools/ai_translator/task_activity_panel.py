# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Elapsed time and an opt-in, bounded task history."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import time

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from transbridge.ai_translator.activity import ActivityKind, ActivityMessage
from transbridge.ui.foundation.components.task_details_text import TaskDetailsText

from .task_activity import ActivityBatch, concise_event, event_text
from .task_widget_style import configure_task_button

_KINDS = {
    ActivityKind.STAGE: "进展",
    ActivityKind.RETRY: "重试",
    ActivityKind.WARNING: "提醒",
    ActivityKind.ERROR: "需关注",
}


@dataclass
class _ActivityRow:
    source: str
    event: ActivityMessage
    repeats: int = 1

    @property
    def identity(self):
        return self.source, self.event.batch, self.event.kind, str(self.event)

    def text(self):
        source = f"{self.source} · " if self.source else ""
        repeats = f"（连续 {self.repeats} 次）" if self.repeats > 1 else ""
        prefix = f"{self.event.occurred_at:%H:%M:%S} [{_KINDS[self.event.kind]}] "
        return prefix + source + event_text(self.event) + repeats


class TaskActivityPanel(QWidget):
    """All mutations happen on the GUI thread; one delivery can contain many events."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = deque(maxlen=500)
        self._started = time.monotonic()
        self._clock = time.monotonic
        self._elapsed = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.header = QHBoxLayout()
        self.toggle = QPushButton("任务记录")
        self.toggle.setCheckable(True)
        configure_task_button(self.toggle)
        self.toggle.toggled.connect(self._toggle)
        self.header.addWidget(self.toggle)
        self.header.addStretch()
        self.timing = QLabel()
        self.header.addWidget(self.timing)
        layout.addLayout(self.header)
        self.logs = TaskDetailsText()
        self.logs.reserve_space(True)
        self.logs.document().setMaximumBlockCount(500)
        self.logs.hide()
        layout.addWidget(self.logs)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)

    def append(self, value):
        events = value.events if isinstance(value, ActivityBatch) else (("", value),)
        scrollbar = self.logs.verticalScrollBar()
        follow = scrollbar.value() >= scrollbar.maximum()
        old_scroll = scrollbar.value()
        for source, value in events:
            event = concise_event(value)
            if event is None:
                continue
            row = _ActivityRow(source, event)
            if self._rows and self._rows[-1].identity == row.identity:
                row.repeats = self._rows[-1].repeats + 1
                self._rows[-1] = row
                cursor = QTextCursor(self.logs.document())
                cursor.movePosition(QTextCursor.MoveOperation.End)
                cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
                cursor.insertText(row.text())
            else:
                self._rows.append(row)
                self.logs.appendPlainText(row.text())
        scrollbar.setValue(scrollbar.maximum() if follow else old_scroll)

    def observe(self, run):
        if run.running and not run.completion_received:
            if not self.timer.isActive():
                self.timer.start()
            self._tick()
        elif self.timer.isActive():
            self._tick()
            self.timer.stop()

    def _tick(self):
        self._elapsed = max(0, int(self._clock() - self._started))
        self.timing.setText(self.elapsed_text())

    def elapsed_text(self):
        return f"用时 {self._elapsed // 60} 分 {self._elapsed % 60} 秒"

    def _toggle(self, expanded):
        self.logs.setVisible(expanded)
        self.toggle.setText("收起记录" if expanded else "任务记录")
