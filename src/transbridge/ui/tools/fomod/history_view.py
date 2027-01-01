# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Open the task's retained report after its live runtime and staging directory have gone."""

from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit, QVBoxLayout

from transbridge.ui.foundation.components import configure_dialog
from transbridge.ui.foundation.components.review import style_dialog_buttons, style_readonly_field
from transbridge.ui.workers import ApiWorker

from .result_view import ResultView


class FomodHistoryView(QDialog):
    def __init__(self, history, actor, run_id, parent, *, diagnostics_only=False):
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("FOMOD 任务详情" if diagnostics_only else "FOMOD 翻译记录")
        self.resize(750, 360 if diagnostics_only else 520)
        self._diagnostics_only = diagnostics_only
        layout = QVBoxLayout(self)
        self._content = QPlainTextEdit()
        self._content.setAccessibleName(self.windowTitle())
        style_readonly_field(self._content)
        self._content.setPlainText("正在加载安装包记录…")
        layout.addWidget(self._content)
        self.results = ResultView(self)
        self.results.filter_requested.connect(self._open_rows)
        self.results.hide()
        layout.addWidget(self.results, 1)
        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self._buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        self._buttons.rejected.connect(self.reject)
        style_dialog_buttons(self._buttons)
        layout.addWidget(self._buttons)
        self._worker = ApiWorker(history.load, actor, run_id, route_http_errors=False, report_api_status=False)
        self._worker.result.connect(self._loaded)
        self._worker.error.connect(self._failed)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.start()

    def _failed(self):
        self._content.setPlainText("无法读取翻译记录。请检查记录是否已删除。")

    def _loaded(self, history):
        self._history = history
        if self._diagnostics_only:
            self._content.setPlainText("\n".join((history.summary.run_id, *history.diagnostics)))
            return
        self._content.hide()
        self.setWindowTitle(f"{history.summary.archive_name} · FOMOD 翻译记录")
        self.results.show_report(history.report, history.output_archive, archive_name=history.summary.archive_name)
        self.results.show()
        if history.report.rows:
            button = self._buttons.addButton("查看译文", QDialogButtonBox.ButtonRole.ActionRole)
            button.clicked.connect(lambda: self._open_rows(""))
        style_dialog_buttons(self._buttons)

    def _open_rows(self, source: str):
        from .review_dialog import ReviewDialog

        dialog = ReviewDialog(self._history.report, self, read_only=True, initial_filter=source)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
