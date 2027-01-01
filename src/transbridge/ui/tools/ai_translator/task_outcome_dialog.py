# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Terminal actions for a completed AI attempt."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMessageBox

from transbridge.ui.windowing import show_and_activate

from .task_widget_style import configure_task_button


class TaskOutcomeDialog(QMessageBox):
    def __init__(self, window, notice):
        super().__init__(window)
        run = window.run
        self.setWindowTitle(notice["title"])
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(notice["text"])
        self.setInformativeText(window.activity_panel.elapsed_text())
        self.setIcon(self.Icon.Warning if notice["error"] or run.can_retry else self.Icon.Information)

        close = self.addButton(
            "关闭" if run.session.can_save or run.can_retry or notice["error"] else "完成", self.ButtonRole.RejectRole
        )
        self.setEscapeButton(close)
        primary = close

        def action(label, callback, *, resume=False):
            button = self.addButton(label, self.ButtonRole.ActionRole)
            if resume:
                button.clicked.connect(lambda: show_and_activate(window))
            button.clicked.connect(callback)
            return button

        if run.records.record is not None:
            action("查看结果", window._open_report)
        if run.completion.has_record_error:
            primary = action("重试保存", run.completion.retry_record)
            primary.setToolTip("仅补存任务记录，不会再次合并译文或调用模型。")
        if run.can_retry:
            primary = action(f"重试这 {len(run.entries.failed_keys):,} 条", run.retry, resume=True)
        if run.can_apply_success:
            primary = action("应用成功结果", window._confirm, resume=True)
        if run.session.can_save:
            label = "重试保存" if run.completion.save_error else "保存项目"
            if run.completion.save_error and run.completion.has_record_error:
                label = "重试保存项目"
            primary = action(label, run.save)
        configure_task_button(primary, primary=True)
        self.setDefaultButton(primary)
