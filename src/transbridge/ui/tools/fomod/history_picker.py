# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose explicit, language-compatible evidence without activating a project."""

from datetime import datetime

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from transbridge.application.fomod.review import ReviewRow
from transbridge.application.tasks import TASKS_MANAGE_PERMISSION, OwnerRef
from transbridge.config.text_encoding import TextEncodingDefaults
from transbridge.ui.foundation.components import configure_dialog
from transbridge.ui.foundation.components.review import literal_tooltip, style_dialog_buttons, wrap_review_table
from transbridge.ui.foundation.tabler_icons import tabler_icon
from transbridge.ui.workers import ApiWorker


def choose_history(ctx, parent, target_locale: str) -> tuple[ReviewRow, ...] | None:
    store = getattr(ctx, "task_store", None)
    if store is None:
        QMessageBox.information(parent, "翻译记录", "无法读取以前的翻译。")
        return None
    dialog = HistoryPicker(store.fomod(), getattr(ctx, "text_encoding_defaults", None), target_locale, parent)
    try:
        return dialog.selected if dialog.exec() == QDialog.DialogCode.Accepted else None
    finally:
        dialog.deleteLater()


def _read_summaries(history, actor, defaults, target_locale):
    encoding = (defaults or TextEncodingDefaults()).load()
    return history.list(actor, game="skyrimse", source_locale=encoding.source_language, target_locale=target_locale)


class HistoryPicker(QDialog):
    def __init__(self, history, defaults, target_locale, parent=None):
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("选择以前的翻译")
        self.resize(690, 400)
        self.selected = None
        self._history = history
        # Like the desktop task center, the desktop picker can see local tasks across projects.
        self._actor = OwnerRef("gui:main-window", "gui", permissions=frozenset({TASKS_MANAGE_PERMISSION}))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(12)
        heading = QLabel("选择这个 MOD 以前的版本")
        heading.setProperty("tbStartPanelHeading", True)
        layout.addWidget(heading)
        self._message = QLabel("正在查找以前的翻译…")
        self._message.setProperty("tbSecondary", True)
        self._message.setWordWrap(True)
        layout.addWidget(self._message)
        self._list = QTreeWidget()
        self._list.setRootIsDecorated(False)
        self._list.setAccessibleName("同语言的翻译记录")
        self._list.setHeaderLabels(["MOD 文件", "翻译时间", "可沿用"])
        self._list.header().setStretchLastSection(False)
        self._list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            self._list.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self._table = wrap_review_table(self._list, self)
        layout.addWidget(self._table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._use = buttons.button(QDialogButtonBox.StandardButton.Ok)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self._use.setText("使用这些译文")
        self._use.setEnabled(False)
        style_dialog_buttons(buttons, primary=QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self._select)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._list.itemSelectionChanged.connect(self._selection_changed)
        self._list.itemDoubleClicked.connect(self._select)
        self._read(self._populate, _read_summaries, history, self._actor, defaults, target_locale)

    def _read(self, receive, fn, *args):
        self._worker = ApiWorker(fn, *args, route_http_errors=False, report_api_status=False)
        self._worker.result.connect(receive)
        self._worker.error.connect(self._failed)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.start()

    def _failed(self):
        self._message.show()
        self._message.setText("无法读取翻译记录。请检查记录是否已删除。")
        self._list.setEnabled(True)
        self._selection_changed()

    def _populate(self, summaries):
        for item in summaries:
            time = datetime.fromisoformat(item.created_at).astimezone().strftime("%Y-%m-%d %H:%M")
            row = QTreeWidgetItem([item.archive_name, time, f"{item.reusable_count:,} 条"])
            row.setIcon(0, tabler_icon(self._list, "package", 16, semantic="accent"))
            row.setToolTip(0, literal_tooltip(item.archive_name))
            row.setSizeHint(0, QSize(0, self._list.fontMetrics().height() + 16))
            row.setData(0, Qt.ItemDataRole.UserRole, item.run_id)
            self._list.addTopLevelItem(row)
            row.setDisabled(not item.reusable_count)
        if any(item.reusable_count for item in summaries):
            self._message.hide()
        else:
            self._message.setText("没有可沿用的译文。也可以从以前的汉化包导入。")
            if not summaries:
                self._table.hide()
                self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.layout().setStretchFactor(self._message, 1)

    def _selection_changed(self):
        self._use.setEnabled(
            self._list.isEnabled() and any(not item.isDisabled() for item in self._list.selectedItems())
        )

    def _select(self):
        if not self._use.isEnabled():
            return
        selected = self._list.selectedItems()[0]
        self._use.setEnabled(False)
        self._list.setEnabled(False)
        self._message.show()
        self._message.setText("正在读取译文…")
        self._read(self._loaded, self._history.load, self._actor, selected.data(0, Qt.ItemDataRole.UserRole))

    def _loaded(self, history):
        self.selected = history.baseline
        self.accept()
