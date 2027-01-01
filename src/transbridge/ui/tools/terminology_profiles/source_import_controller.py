# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Background source read and naming-scheme creation flow."""

from __future__ import annotations

from collections.abc import Callable
import logging

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal
from PyQt6.QtWidgets import QDialog, QMessageBox, QWidget

from transbridge.application.terminology_profiles import TerminologyProfileImportPolicy

logger = logging.getLogger(__name__)


class _ReadSignals(QObject):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)


class SourceReadTask(QRunnable):
    def __init__(self, reader_factory: Callable[[], object], request: object) -> None:
        super().__init__()
        self.signals = _ReadSignals()
        self._reader_factory = reader_factory
        self._request = request

    def run(self) -> None:
        try:
            snapshot = self._reader_factory().read(self._request)
        except Exception:  # noqa: BLE001 - worker boundary returns an actionable UI error
            logger.exception("Could not read the selected terminology source")
            self.signals.failed.emit(
                "请检查网络连接和 ParaTranz 项目访问权限，再重新导入。"
                if getattr(self._request, "source_id", None) == "paratranz"
                else "请确认术语文件可读取，并检查原文和译名列。"
            )
        else:
            self.signals.succeeded.emit(snapshot)


class TerminologySourceImportController(QObject):
    """Keep slow I/O outside Qt while all profile mutations stay on the UI thread."""

    busy_changed = pyqtSignal(bool)

    def __init__(
        self,
        parent: QWidget,
        button,
        profile_controller,
        reader_factory: Callable[[], object],
        *,
        idle_button_text: str = "从外部来源创建译名方案…",
        select_after_create: bool = False,
    ) -> None:
        super().__init__(parent)
        self._parent = parent
        self._button = button
        self._profiles = profile_controller
        self._reader_factory = reader_factory
        self._idle_button_text = idle_button_text
        self._select_after_create = select_after_create
        self._active_task: SourceReadTask | None = None
        self._default_name = ""
        self._policy = TerminologyProfileImportPolicy.KEEP_EXISTING
        self._expected_identity: tuple[str, str] | None = None
        self._closed = False
        self._target_profile_id = None

    def dispose(self) -> None:
        self._closed = True

    @property
    def busy(self) -> bool:
        return self._active_task is not None

    def start(self, request, *, default_name: str, policy=TerminologyProfileImportPolicy.KEEP_EXISTING) -> None:
        self.start_with_reader(request, default_name=default_name, policy=policy)

    def start_with_reader(
        self,
        request,
        *,
        default_name: str,
        reader_factory: Callable[[], object] | None = None,
        policy=TerminologyProfileImportPolicy.KEEP_EXISTING,
        target_profile_id=None,
    ) -> None:
        if self._closed or self._active_task is not None:
            return
        if self._profiles is None:
            QMessageBox.warning(self._parent, "无法创建译名方案", "请先打开一个已保存的工程翻译版本。")
            return
        self._expected_identity = self._profiles.identity
        if self._expected_identity is None:
            QMessageBox.warning(self._parent, "无法创建译名方案", "请先打开一个已保存的工程翻译版本。")
            return
        self._default_name = default_name
        self._target_profile_id = target_profile_id
        self._policy = TerminologyProfileImportPolicy(policy)
        self._button.setEnabled(False)
        self._button.setText("正在读取外部来源…")
        task = SourceReadTask(reader_factory or self._reader_factory, request)
        task.signals.succeeded.connect(self._source_ready)
        task.signals.failed.connect(self._source_failed)
        self._active_task = task
        self.busy_changed.emit(True)
        QThreadPool.globalInstance().start(task)

    def _source_ready(self, source) -> None:
        if self._closed:
            return
        try:
            self._complete_import(source)
        finally:
            self._reset_button()

    def _complete_import(self, source) -> None:
        if self._profiles.identity != self._expected_identity:
            QMessageBox.warning(self._parent, "工程已变化", "读取期间工程或翻译版本发生了变化，请重新操作。")
            return
        try:
            options = {} if self._target_profile_id is None else {"target_profile_id": self._target_profile_id}
            preview = self._profiles.preview_source_import(source, policy=self._policy, **options)
        except Exception:  # noqa: BLE001 - application error belongs in the user flow
            logger.exception("Could not preview terminology import")
            QMessageBox.warning(self._parent, "无法预览术语", "请核对所选术语来源和当前译名方案。")
            return
        from .import_dialog import TerminologySourceImportDialog

        dialog = TerminologySourceImportDialog(
            preview, self._default_name, self._parent, select_after_create=self._select_after_create
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if self._closed:
            return
        if self._profiles.identity != self._expected_identity:
            QMessageBox.warning(self._parent, "工程已变化", "预览期间工程或翻译版本发生了变化，请重新操作。")
            return
        try:
            result = self._profiles.create_from_source_import(
                dialog.profile_name,
                preview,
                select=dialog.select_after_create,
            )
        except Exception:  # noqa: BLE001 - persistence failures remain visible and recoverable
            logger.exception("Could not save terminology import")
            QMessageBox.warning(self._parent, "导入术语未完成", "请先查看当前方案的内容并检查术语库写入权限。")
            return
        kept = preview.kept_mapping_count
        if self._target_profile_id is not None:
            QMessageBox.information(
                self._parent,
                "术语已导入",
                f"已导入到“{result.profile.name}”：新增 {preview.source_only_term_count} 条，"
                f"覆盖 {preview.overwritten_mapping_count} 条，保留 {kept} 条。可在“编辑当前方案”中查看。",
            )
            return
        suffix = "，并已用于当前翻译版本" if result.selection is not None else "，现在可在译名方案中选择"
        QMessageBox.information(
            self._parent,
            "译名方案已创建",
            f"已创建“{result.profile.name}”（新增 {preview.source_only_term_count} 条术语，"
            f"覆盖已有译名 {preview.overwritten_mapping_count} 条，保留已有译名 {kept} 条）{suffix}。",
        )

    def _source_failed(self, message: str) -> None:
        if self._closed:
            return
        self._reset_button()
        QMessageBox.warning(self._parent, "外部来源读取失败", message)

    def _reset_button(self) -> None:
        self._active_task = None
        self._button.setText(self._idle_button_text)
        self._button.setEnabled(self._profiles is not None)
        self.busy_changed.emit(False)


__all__ = ["TerminologySourceImportController"]
