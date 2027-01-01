# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""历史报告查看对话框。

扫描 data/ai_translator/*/reports/ 目录下的所有 .xlsx 报告文件，支持查看、打开、删除。
"""

from __future__ import annotations

import logging
import os

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from transbridge.ai_translator.report_history import list_exported_reports
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.components import ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import wrap_review_table

from ._theme_support import AiThemeBinding
from .task_widget_style import configure_task_button, configure_task_host

logger = logging.getLogger(__name__)


def _format_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    elif size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


class _ReportHistoryDialog(QDialog):
    """历史报告查看对话框。"""

    def __init__(self, parent=None, *, theme_view: ThemeView | None = None):
        super().__init__(parent)
        configure_task_host(self)
        self.setWindowTitle("历史报告")
        self.resize(750, 480)
        self._reports: list[dict] = []

        layout = QVBoxLayout(self)

        # 表格
        headers = ["文件名", "类型", "插件名", "生成时间", "文件大小"]
        self._table = QTableWidget()
        self._table.setColumnCount(len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.cellDoubleClicked.connect(self._on_double_click)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_context_menu)
        self._table_surface = wrap_review_table(self._table, self)
        layout.addWidget(self._table_surface)

        # 空状态提示
        self._empty_label = QLabel("暂无历史报告")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setAccessibleName("历史报告空状态")
        self._empty_label.hide()
        layout.addWidget(self._empty_label)

        # 底部按钮
        bar = QHBoxLayout()
        self._btn_delete = QPushButton("删除选中")
        configure_task_button(self._btn_delete)
        ComponentStyle.apply_state(self._btn_delete, SemanticState.ERROR)
        self._btn_delete.setAutoDefault(False)
        self._btn_delete.clicked.connect(self._on_delete_selected)
        self._btn_delete.setEnabled(False)
        bar.addWidget(self._btn_delete)
        bar.addStretch()
        btn_close = QPushButton("关闭")
        configure_task_button(btn_close)
        btn_close.setDefault(True)
        btn_close.clicked.connect(self.accept)
        bar.addWidget(btn_close)
        layout.addLayout(bar)

        self._populate()

        # 选择变化时更新删除按钮
        self._table.itemSelectionChanged.connect(
            lambda: self._btn_delete.setEnabled(len(self._table.selectedItems()) > 0)
        )
        self._theme_binding = AiThemeBinding(self, theme_view)

    @property
    def theme_revision(self) -> int:
        return self._theme_binding.revision

    def _populate(self):
        selected_paths = {
            self._reports[item.row()]["path"] for item in self._table.selectedItems() if item.row() < len(self._reports)
        }
        try:
            reports = list_exported_reports()
        except OSError:
            logger.exception("Could not list exported AI reports")
            QMessageBox.warning(self, "无法读取报告列表", "请检查报告目录的访问权限，再重新打开历史报告。")
            return
        self._reports = reports
        self._table.setRowCount(0)
        self._btn_delete.setEnabled(False)
        if not self._reports:
            self._table_surface.hide()
            self._empty_label.show()
            return

        self._empty_label.hide()
        self._table_surface.show()
        self._table.setRowCount(len(self._reports))
        for i, r in enumerate(self._reports):
            self._table.setItem(i, 0, QTableWidgetItem(r["filename"]))
            self._table.setItem(i, 1, QTableWidgetItem(r["mode"]))
            self._table.setItem(i, 2, QTableWidgetItem(r["esp_stem"]))
            ts_str = r["timestamp"].strftime("%Y-%m-%d %H:%M:%S") if r["timestamp"] else "?"
            self._table.setItem(i, 3, QTableWidgetItem(ts_str))
            self._table.setItem(i, 4, QTableWidgetItem(_format_size(r["size"])))
            for column in range(self._table.columnCount()):
                item = self._table.item(i, column)
                item.setToolTip(f"{item.text()}\n{r['path']}" if column == 0 else item.text())
                item.setSelected(r["path"] in selected_paths)

        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._btn_delete.setEnabled(bool(self._table.selectedItems()))

    def _on_double_click(self, row: int, col: int):
        if 0 <= row < len(self._reports):
            self._open_report(self._reports[row])

    def _open_report(self, report, *, directory=False):
        path = report["path"]
        target = "报告目录" if directory else "报告"
        try:
            os.startfile(os.path.dirname(path) if directory else path)
        except FileNotFoundError:
            logger.exception("Exported AI report or directory no longer exists")
            self._populate()
            QMessageBox.warning(self, f"找不到{target}", "请检查文件是否已移动或删除。")
        except OSError:
            logger.exception("Cannot open exported AI report or directory")
            message = "请检查目录访问权限。" if directory else "请检查文件访问权限和打开电子表格的默认应用。"
            QMessageBox.warning(self, f"无法打开{target}", message)

    def _on_context_menu(self, pos):
        row = self._table.currentRow()
        if not 0 <= row < len(self._reports):
            return
        menu = QMenu(self)
        open_action = menu.addAction("打开")
        open_dir_action = menu.addAction("打开所在目录")
        menu.addSeparator()
        delete_action = menu.addAction("删除")

        action = menu.exec(self._table.viewport().mapToGlobal(pos))
        if action == open_action:
            self._on_double_click(row, 0)
        elif action == open_dir_action:
            self._open_report(self._reports[row], directory=True)
        elif action == delete_action:
            self._delete_row(row)

    def _on_delete_selected(self):
        """删除所有选中的行。"""
        rows = sorted({item.row() for item in self._table.selectedItems() if item.row() < len(self._reports)})
        reports = [self._reports[row] for row in rows]
        if not reports:
            return
        reply = QMessageBox.question(
            self,
            "删除报告",
            f"确定要删除 {len(rows)} 份报告吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._delete_reports(reports)

    def _delete_row(self, row: int, confirm: bool = True):
        if not 0 <= row < len(self._reports):
            return
        report = self._reports[row]
        if confirm:
            reply = QMessageBox.question(
                self,
                "删除报告",
                f"确定要删除报告「{report['filename']}」吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self._delete_reports([report])

    def _delete_reports(self, reports):
        failed = missing = 0
        for report in reports:
            try:
                os.remove(report["path"])
            except FileNotFoundError:
                missing += 1
                logger.info("Exported AI report already removed: %s", report["filename"])
            except OSError:
                failed += 1
                logger.exception("Could not delete exported AI report %s", report["filename"])
        self._populate()
        if failed:
            deleted = len(reports) - failed - missing
            message = f"已删除 {deleted} 份报告，{failed} 份未能删除。"
            if missing:
                message += f"另有 {missing} 份文件已不存在。"
            QMessageBox.warning(self, "报告未全部删除", message + "请关闭占用报告的程序，检查写入权限后重试。")
