# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit, view-lifetime sharing of individual findings between authorized requests."""

import logging
from time import monotonic

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import style_readonly_field, wrap_review_table

from .agent_project_access import ProjectReviewAccess, result_label

logger = logging.getLogger(__name__)


class _Sources(QAbstractTableModel):
    headers = ("选择", "发现序号", "来源工程", "工程版本", "结果版本", "调查目标")

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = ()
        self.checked = set()

    def display(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.checked.clear()
        self.endResetModel()

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def headerData(self, section, orientation, role):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.headers[section]

    def flags(self, index):
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsUserCheckable if index.column() == 0 else flags

    def data(self, index, role):
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            return Qt.CheckState.Checked if index.row() in self.checked else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.DisplayRole:
            row = self.rows[index.row()]
            context = row["context"]
            return ("", row["index"] + 1, context.project_id, context.variant_id, row["version"], row["goal"])[
                index.column()
            ]

    def setData(self, index, value, role):
        if role != Qt.ItemDataRole.CheckStateRole or not index.isValid() or index.column() != 0:
            return False
        if Qt.CheckState(value) == Qt.CheckState.Checked:
            self.checked.add(index.row())
        else:
            self.checked.discard(index.row())
        self.dataChanged.emit(index, index, [role])
        return True

    def selected(self):
        return tuple(self.rows[index] for index in sorted(self.checked))


def _label(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


class AgentProjectReview(QWidget):
    """No findings are read until the user checks references and confirms the destination."""

    def __init__(self, service, context, request_id, *, current, parent=None):
        super().__init__(parent)
        self._service = service
        self._context = context
        self._request_id = request_id
        self._current = current
        self._access = None
        self._pending = None
        self._sharing = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        layout = QVBoxLayout(self)
        self.target = _label(
            f"汇总到工程 {context.project_id} · 版本 {context.variant_id}\n"
            f"会话 {context.session_id} · 请求 {request_id}"
        )
        layout.addWidget(self.target)
        layout.addWidget(_label("勾选并确认后，仅在此页读取所选发现。离开此页即撤销授权。不会发送给模型或修改工程。"))
        self.table = QTableView()
        self.table.setAccessibleName("其他工程的可选调查发现")
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.model = _Sources(self)
        self.table.setModel(self.model)
        for column in (0, 1, 4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.selectionModel().currentChanged.connect(self._preview)
        self.model.dataChanged.connect(self._preview)
        layout.addWidget(wrap_review_table(self.table), 1)
        self.notice = _label("")
        layout.addWidget(self.notice)
        self.detail = QPlainTextEdit()
        style_readonly_field(self.detail)
        self.detail.setAccessibleName("待确认的来源或已授权的汇总")
        layout.addWidget(self.detail, 1)
        actions = QHBoxLayout()
        self.refresh = QPushButton("刷新来源")
        self.confirm = QPushButton("确认授权并汇总")
        for button in (self.refresh, self.confirm):
            button.setAutoDefault(False)
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            actions.addWidget(button)
        self.refresh.clicked.connect(self._load)
        self.confirm.clicked.connect(self._confirm)
        layout.addLayout(actions)
        self._clear()

    def _clear(self):
        self._sharing = False
        self._pending = None
        self.table.setEnabled(False)
        self.confirm.setEnabled(False)
        self.refresh.setText("刷新来源")
        self.detail.clear()
        self.model.display(())

    def showEvent(self, event):
        super().showEvent(event)
        if self._access is None:
            if not self._current():
                self._stop()
                return
            self._access = ProjectReviewAccess(self._service, self._context, self._request_id)
            self.destroyed.connect(self._access.close)
            self._timer.start(80)
            self._load()

    def hideEvent(self, event):
        self._stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._stop()
        super().closeEvent(event)

    def _stop(self):
        self._timer.stop()
        if self._access is not None:
            self.destroyed.disconnect(self._access.close)
            self._access.close()
            self._access = None
        self._clear()
        self.notice.setText("目标请求或权限已变化，请重新打开请求。" if self.isVisible() else "")

    def _load(self):
        if self._access is None or not self._current():
            self._stop()
            return
        self._clear()
        self.notice.setText("正在核验可用的工程和结果版本……")
        self.refresh.setEnabled(False)
        self._pending = self._access.load()

    def _preview(self):
        if self._sharing or not self.table.isEnabled():
            return
        selected = self.model.selected()
        self.confirm.setEnabled(bool(selected))
        current = self.table.currentIndex()
        if selected:
            self.notice.setText(f"已勾选 {len(selected)} 项。请核对下方来源和上方目标工程。")
            self.detail.setPlainText("\n\n".join(result_label(row) for row in selected))
        else:
            self.notice.setText("请勾选需要汇总的发现。")
            self.detail.setPlainText(result_label(self.model.rows[current.row()]) if current.isValid() else "")

    def _confirm(self):
        if not self.confirm.isEnabled() or self._access is None or self._pending or not self._current():
            return
        selected = self.model.selected()
        if not selected or self._access.changed.is_set():
            self._load()
            return
        self._sharing = True
        self.table.setEnabled(False)
        self.confirm.setEnabled(False)
        self.refresh.setText("撤销授权")
        self.notice.setText("正在逐项核验并汇总……")
        self._pending = self._access.authorize(selected)

    def _tick(self):
        if self._access is None or not self._current():
            self._stop()
            return
        if self._access.changed.is_set():
            self._load()
            return
        if self._pending is None:
            if self._sharing and monotonic() >= self._next_check:
                self._pending = self._access.recheck()
            return
        if not self._pending.done():
            return
        future, self._pending = self._pending, None
        self.refresh.setEnabled(True)
        try:
            result = future.result()
        except Exception as exc:
            logger.warning("Cannot verify cross-project review (%s)", type(exc).__name__)
            self._clear()
            self.notice.setText("无法核验工程授权或结果版本。请检查来源与目标后刷新。")
            return
        if self._sharing:
            self._next_check = monotonic() + 2
            if self.detail.toPlainText() != result:
                self.detail.setPlainText(result)
            self.notice.setText(f"已汇总 {len(self.model.checked)} 项。仅供本次查看。")
            return
        self.model.display(result)
        if result:
            self.table.setEnabled(True)
            self.table.setCurrentIndex(self.model.index(0, 0))
        else:
            self.notice.setText("暂无其他已授权工程的可用调查结果。")
