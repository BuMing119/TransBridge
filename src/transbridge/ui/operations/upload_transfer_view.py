# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compact progress and receipt views for a ParaTranz file upload."""

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QToolButton, QVBoxLayout, QWidget

from transbridge.paratranz.project_upload import UploadReceipt
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState, WrappingLabel
from transbridge.ui.foundation.components.task_details_text import TaskDetailsText


class UploadTransferView(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.heading = QLabel(self)
        heading_font = self.heading.font()
        heading_font.setBold(True)
        self.heading.setFont(heading_font)
        layout.addWidget(self.heading)
        self.heading.hide()
        progress_header = QHBoxLayout()
        self.status = WrappingLabel("", self)
        ComponentStyle.apply_static(self.status, ComponentKind.LABEL)
        self._status_state = None
        progress_header.addWidget(self.status, 1)
        self.count = QLabel(self)
        self.count.hide()
        progress_header.addWidget(self.count)
        layout.addLayout(progress_header)
        self.progress = QProgressBar(self)
        self.progress.setAccessibleName("上传进度")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        ComponentStyle.apply_static(self.progress, ComponentKind.PROGRESS)
        layout.addWidget(self.progress)
        self.toggle = QToolButton(self)
        self.toggle.setText("查看详情")
        self.toggle.setCheckable(True)
        layout.addWidget(self.toggle)
        self.details = TaskDetailsText(self)
        self.details.setAccessibleName("上传结果详情")
        layout.addWidget(self.details)
        self.toggle.toggled.connect(self._toggle_details)
        self.toggle.hide()
        self.details.hide()
        self.progress.hide()

    def set_status(self, text: str, state: SemanticState) -> None:
        if self.status.text() != text:
            self.status.setText(text)
        visible = bool(text)
        if self.status.isHidden() == visible:
            self.status.setVisible(visible)
        if state != self._status_state:
            self._status_state = state
            ComponentStyle.apply_state(self.status, state)

    def start(self, status: str) -> None:
        self.heading.hide()
        self.show_details(())
        self.progress.setRange(0, 0)
        self.progress.setFormat("处理中…")
        self.progress.setToolTip("")
        self.count.hide()
        self.progress.show()
        self.set_status(status, SemanticState.INFO)

    def show_progress(self, current: int, total: int, message: str) -> None:
        self.progress.setRange(0, max(total, 0))
        self.progress.setValue(max(0, min(current, total)))
        self.progress.setFormat("已处理 %v/%m 个文件（%p%）" if total > 0 else "处理中…")
        self.progress.setToolTip(message)
        self.count.setText(self.progress.text())
        self.count.setVisible(total > 0)

    def finish_progress(self):
        self.progress.hide()
        self.count.hide()

    def show_failure(self, title: str, message: str) -> None:
        self.heading.setText(title)
        self.heading.show()
        self.set_status("", SemanticState.ERROR)
        self.show_details((message,))

    def show_receipt(self, receipt: UploadReceipt, cancelled: bool, action: str) -> bool:
        if receipt.cancelled_count or (cancelled and not receipt.success_count and not receipt.failed_count):
            title = f"{action}已取消"
        elif receipt.failed_count or receipt.pending_count or receipt.retry_count:
            title = f"{action}未全部完成"
        else:
            title = f"{action}完成"
        self.heading.setText(title)
        self.heading.show()
        counts = (
            ("已更新", receipt.updated_count),
            ("无变化", receipt.unchanged_count),
            ("失败或待核实", receipt.failed_count),
            ("已取消", receipt.cancelled_count),
            ("待处理", receipt.pending_count),
        )
        summary = " · ".join(f"{label} {count:,} 个文件" for label, count in counts if count)
        self.set_status(
            summary or "已处理 0 个文件", SemanticState.SUCCESS if title == f"{action}完成" else SemanticState.WARNING
        )
        self.show_details(receipt.details)
        return title == f"{action}完成"

    def show_details(self, details: tuple[str, ...]) -> None:
        parts, remaining, remaining_lines, consumed = [], 32_000, 200, 0
        for detail in details:
            if not remaining or not remaining_lines:
                break
            lines = detail[:remaining].splitlines() or [""]
            parts.extend(lines[:remaining_lines])
            if len(detail) > remaining or len(lines) > remaining_lines:
                break
            remaining = max(0, remaining - len(detail) - 1)
            remaining_lines -= len(lines)
            consumed += 1
        if consumed < len(details):
            parts.append("…详情过多，已截断显示；统计包含全部结果。")
        self.toggle.setChecked(False)
        self.details.reserve_space(bool(parts))
        self.details.setPlainText("\n".join(parts))
        self.toggle.setVisible(bool(parts))

    def _toggle_details(self, expanded: bool) -> None:
        self.toggle.setText("收起详情" if expanded else "查看详情")
        self.details.setVisible(expanded)
