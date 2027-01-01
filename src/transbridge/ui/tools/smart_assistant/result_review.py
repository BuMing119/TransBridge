# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""User result review and navigation backed by persisted request evidence."""

from dataclasses import replace
import logging
from pathlib import Path
from threading import Event

from PyQt6 import sip
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.assistant_requests.result_review import read_request_review
from transbridge.converter.translation_entry import STAGE_LABELS
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import style_readonly_field

from .agent_result_view import AgentResultView
from .change_preview_view import ChangeReviewView, entry_label
from .check_evidence import CheckEvidence, evidence_page
from .operation_preview import operation_name
from .session_execution_access import execution_allowed

_STATUS = {
    "succeeded": "已完成",
    "completed": "已完成",
    "failed": "失败",
    "partial": "部分完成",
    "cancelled": "已取消",
    "aborted": "未执行",
    "outcome_unknown": "待核对",
}


logger = logging.getLogger(__name__)


class RequestReviewDialog(QDialog):
    def __init__(
        self,
        review,
        parent=None,
        *,
        failures_only=False,
        locate=None,
        open_directory=None,
        undo=None,
        findings=None,
        choose=None,
        read_page=None,
    ):
        super().__init__(parent)
        self.review = review
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("任务结果")
        self.resize(900, 650)
        layout = QVBoxLayout(self)
        goal = QLabel(review.goal)
        goal.setWordWrap(True)
        goal.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(goal)
        self.tabs = None
        self.investigations = None
        self.evidence = None
        if findings is not None:
            tabs = self.tabs = QTabWidget()
            layout.addWidget(tabs)
            self.investigations = AgentResultView(findings, edits_enabled=choose is not None)
            if choose:
                self.investigations.choose.connect(choose)
            tabs.addTab(self.investigations, "修改建议")
            sources = tuple(
                row
                for row in findings.coverage
                if row.get("request_id") == review.request_id and row.get("finding_count", 0) > 0
            )
            if sources and read_page:
                self.evidence = CheckEvidence(sources)
                self.evidence.requested.connect(read_page)
                tabs.addTab(self.evidence, "检查依据")
                tabs.currentChanged.connect(
                    lambda: self.evidence.start() if tabs.currentWidget() is self.evidence else None
                )
            receipts = QWidget()
            tabs.addTab(receipts, "操作记录")
            if failures_only:
                tabs.setCurrentWidget(receipts)
            layout = QVBoxLayout(receipts)
        self.summary = QLabel(
            f"已保存 {len(review.entry_ids)} 条词条的修改记录，{len(review.exported_files)} 个导出文件。"
        )
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.filter = QCheckBox("仅查看失败或待核对记录")
        self.filter.setChecked(failures_only)
        layout.addWidget(self.filter)
        rows = tuple(
            replace(
                row,
                detail="；".join(
                    filter(
                        None,
                        (
                            row.detail,
                            f"状态：{STAGE_LABELS.get(row.before_stage, row.before_stage)} → "
                            f"{STAGE_LABELS.get(row.after_stage, row.after_stage)}"
                            if row.before_stage != row.after_stage
                            else "",
                        ),
                    )
                ),
            )
            for row in review.changes
        )
        self.changes = ChangeReviewView(rows)
        layout.addWidget(self.changes, 1)
        self.outcomes = QPlainTextEdit()
        style_readonly_field(self.outcomes)
        self.outcomes.setMaximumHeight(160)
        self.outcomes.setAccessibleName("已保存的操作结果")
        layout.addWidget(self.outcomes)
        self.notice = QLabel("\n".join(review.notices))
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.notice)
        self.locate = QPushButton("在工作台定位第一条选中词条")
        self.locate.setVisible(
            locate is not None and bool(review.entry_ids or any(row.entry_id for row in review.failures))
        )
        self.locate.clicked.connect(lambda: locate(self._selected_ids()))
        layout.addWidget(self.locate)
        files = QHBoxLayout()
        self.files = ElidedComboBox()
        self.files.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.files.setMinimumContentsLength(8)
        ComponentStyle.apply_static(self.files, ComponentKind.INPUT)
        for path in review.exported_files:
            self.files.addItem(path)
            self.files.setItemData(self.files.count() - 1, path, Qt.ItemDataRole.ToolTipRole)
        self.files.currentTextChanged.connect(self.files.setToolTip)
        self.files.setToolTip(self.files.currentText())
        self.files.setVisible(bool(review.exported_files))
        self.open_folder = QPushButton("打开导出位置")
        self.open_folder.setVisible(bool(review.exported_files) and open_directory is not None)
        self.open_folder.clicked.connect(lambda: open_directory(self.files.currentText()))
        files.addWidget(self.files, 1)
        files.addWidget(self.open_folder)
        layout.addLayout(files)
        self.undo_summary = QLabel(review.undo_summary)
        self.undo_summary.setWordWrap(True)
        self.undo_summary.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.undo_summary)
        self.undo = QPushButton("撤销这次输入产生的修改")
        self.undo.setVisible(review.undo_available and undo is not None)
        self.undo.clicked.connect(lambda: undo())
        for button in (self.locate, self.open_folder, self.undo):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self.undo, SemanticState.ERROR)
        layout.addWidget(self.undo)
        self.changes.table.selectionModel().selectionChanged.connect(self._sync_locate)
        self.filter.toggled.connect(self._filter)
        self._filter(failures_only)

    def _selected_ids(self):
        if self.filter.isChecked():
            return tuple(dict.fromkeys(row.entry_id for row in self.review.failures if row.entry_id))
        return self.changes.selected_ids()

    def _filter(self, only_failures):
        self.changes.setVisible(not only_failures and bool(self.review.changes))
        rows = self.review.failures if only_failures else self.review.outcomes
        text = "\n\n".join(
            f"{operation_name({'tool': row.tool})} · {_STATUS.get(row.status, '待核对')}"
            + (f" · {entry_label(row.entry_id)}" if row.entry_id else "")
            + f"\n{row.message}"
            for row in rows
        )
        self.outcomes.setPlainText(
            text or "没有保存失败明细；这不代表所有词条均已成功。"
            if only_failures
            else text or "没有保存操作结果明细。"
        )
        self._sync_locate()

    def _sync_locate(self):
        self.locate.setEnabled(bool(self._selected_ids()))


class RequestResultReviewBinding:
    def __init__(self, binding, *, locate_entries=None, open_directory=None):
        self.binding = binding
        self.locate_entries = locate_entries
        self.open_directory = open_directory or self._open_directory
        self._closed = False
        self._sequence = 0
        self.dialog = None

    def _current(self, context, generation, sequence):
        return (
            not self._closed
            and not self.binding._closed
            and self.binding.context == context
            and self.binding._turn_generation == generation
            and self._sequence == sequence
        )

    def show(self, request_id, failures_only=False, *, investigation_revision=None):
        if self._closed or self.binding._closed:
            return
        self.invalidate()
        context, generation, sequence = self.binding.context, self.binding._turn_generation, self._sequence
        service = self.binding.service
        if investigation_revision is not None and not self._investigation_allowed():
            self.binding.facade.add_system_message("请先切换到此会话所属工程，再查看修改建议。")
            return

        def read():
            if investigation_revision is None:
                return read_request_review(service, context, request_id), None
            from transbridge.application.assistant_requests.agent_findings import read_agent_findings

            with service.serialized(context):
                requests = service.requests(service.state(context))
                request = next((r for r in requests if r.request_id == request_id), None)
                if request is None or request.revision != investigation_revision:
                    raise ValueError("原检查要求已变化，请重新查看建议。")
                review = read_request_review(service, context, request_id)
                return review, read_agent_findings(service, context, request_id)

        def received(result):
            if not self._current(context, generation, sequence):
                return
            review, findings = result
            if investigation_revision is not None and not self._investigation_allowed():
                return
            scope = dict(review.scope)
            target = replace(context, project_id=scope.get("project_id"), variant_id=scope.get("variant_id"))

            def action(callback, *args):
                if not self._current(context, generation, sequence):
                    self.invalidate()
                    return
                try:
                    callback(*args)
                except Exception:
                    logger.warning("Could not open the recorded result", exc_info=True)
                    if self.dialog is not None and not sip.isdeleted(self.dialog):
                        self.dialog.notice.setText("操作未完成，请核对当前工程和文件位置。")

            def undo():
                self.binding.undo.request(request_id)
                self.invalidate()

            closed = Event()

            def current():
                return (
                    not closed.is_set()
                    and self._current(context, generation, sequence)
                    and self._investigation_allowed()
                )

            def choose(refs):
                if not current():
                    self.invalidate()
                    return
                self._choose(context, generation, sequence, request_id, refs, closed)

            def read_page(run_id, version, page):
                if not current():
                    self.invalidate()
                    return

                def display_page(result):
                    if closed.is_set() or self._sequence != sequence:
                        return
                    if not current():
                        self.invalidate()
                    elif result is None:
                        dialog.evidence.unavailable()
                        dialog.investigations.unavailable()
                    else:
                        dialog.evidence.display(result)

                self.binding.background.submit(
                    lambda: evidence_page(service, context, request_id, run_id, version, page),
                    display_page,
                    context=context,
                    failed=lambda exc: display_page(None),
                )

            runtime = getattr(service, "agent_runtime", None)
            dialog = RequestReviewDialog(
                review,
                self.binding.facade,
                failures_only=failures_only,
                locate=(lambda ids: action(self.locate_entries, target, ids))
                if self.locate_entries is not None
                else None,
                open_directory=lambda path: action(self.open_directory, str(Path(path).parent)),
                undo=lambda: action(undo),
                findings=findings,
                choose=choose if getattr(runtime, "edits_enabled", False) else None,
                read_page=read_page,
            )
            dialog.finished.connect(lambda: closed.set())
            dialog.destroyed.connect(lambda: closed.set())
            self.dialog = dialog
            dialog.show()

        self.binding.background.submit(
            read,
            received,
            context=context,
            failed=lambda exc: self._failed(context, generation, sequence, exc),
        )

    def _investigation_allowed(self):
        return (
            self.binding.active and not self.binding.session_loading.preview and execution_allowed(self.binding.facade)
        )

    def _choose(self, context, generation, sequence, request_id, refs, closed):
        from transbridge.application.assistant_requests.agent_findings import choose_suggestion

        service = self.binding.service

        def work():
            if not closed.is_set() and self._current(context, generation, sequence):
                return choose_suggestion(service, context, request_id, refs)

        def display(findings):
            if self._sequence != sequence:
                return
            if not self._current(context, generation, sequence) or not self._investigation_allowed():
                self.invalidate()
                return
            if findings is not None:
                self.binding.wake()
            if closed.is_set():
                return
            if findings is None:
                self.dialog.investigations.unavailable()
                if self.dialog.evidence is not None:
                    self.dialog.evidence.unavailable()
            else:
                self.dialog.investigations.display(findings, chosen=refs)

        self.binding.background.submit(work, display, context=context, failed=lambda exc: display(None))

    def _failed(self, context, generation, sequence, exc):
        if self._current(context, generation, sequence):
            self.binding.facade.add_system_message("无法读取任务结果，请核对工程和访问权限。")

    @staticmethod
    def _open_directory(directory):
        path = Path(directory)
        if not path.is_absolute() or not path.is_dir():
            raise ValueError("已记录的导出目录不存在，请核对文件是否已移动。")
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            raise OSError("系统未能打开导出目录。")

    def invalidate(self):
        self._sequence += 1
        if self.dialog is not None and not sip.isdeleted(self.dialog):
            self.dialog.close()
        self.dialog = None

    def close(self):
        self._closed = True
        self.invalidate()
