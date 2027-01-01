# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Commit a captured translation selection without reloading the editor on failure."""

from collections.abc import Callable, Mapping
import logging

from PyQt6.QtWidgets import QMessageBox, QWidget

from transbridge.application.contracts import ErrorCategory, OperationOutcome, OperationResult
from transbridge.application.io.identity import EntryKey
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef
from transbridge.ui.context import AppContext
from transbridge.ui.project_feedback import project_diagnostic

_LOG = logging.getLogger(__name__)
_CHANGED = "工程或翻译内容已变化，请核对后重新选择词条。"
_CHECK_VERSION = "请先确认当前工程和翻译版本，再选择词条。"
_UNAVAILABLE = "暂时无法应用修改，请先保留未提交的译文。"


def _failure_reason(result: OperationResult) -> str:
    if result.outcome is OperationOutcome.CANCELLED:
        return "操作已取消。"
    diagnostic = result.diagnostics[0]
    if diagnostic.code in {"ACTIVE_VARIANT_REQUIRED", "PROJECT_CONTEXT_MISMATCH", "VARIANT_CONTEXT_MISMATCH"}:
        return _CHECK_VERSION
    if diagnostic.category is ErrorCategory.CONFLICT:
        return _CHANGED
    if diagnostic.category is ErrorCategory.INPUT:
        return "无法应用所选词条的修改，请核对词条和翻译状态。"
    if diagnostic.code in {"PERMISSION_DENIED", "RESOURCE_NOT_FOUND", "EXTERNAL_SERVICE_ERROR"}:
        return project_diagnostic(diagnostic, _UNAVAILABLE)
    return _UNAVAILABLE


class EntryStateCommit:
    """Keep the original source and revisions across menu and confirmation events."""

    def __init__(self, context: AppContext, parent: QWidget) -> None:
        self._context = context
        self._parent = parent
        self._identity = context.active_version_identity
        self._source_key = context.active_key
        self._collection = context.collection
        self._collection_revision = None if self._collection is None else self._collection.collection_revision
        self._project_revision = context.project_revision
        self._variant_revision = context.variant_revision

    def apply(
        self,
        states: Mapping[EntryKey, tuple[str, int]],
        *,
        entries_unchanged: Callable[[], bool],
        title: str,
        unchanged: str,
    ) -> bool:
        context = self._context
        commands = context.project_commands
        runtime = context.runtime_context
        if (
            commands is None
            or runtime is None
            or self._identity is None
            or context.project_opening
            or context.project_view_failed
        ):
            QMessageBox.warning(self._parent, title, f"当前工程暂时无法编辑。{unchanged}")
            return False
        try:
            if (
                context.active_version_identity != self._identity
                or context.active_key != self._source_key
                or context.collection is not self._collection
                or self._collection is None
                or self._collection.collection_revision != self._collection_revision
                or context.project_revision != self._project_revision
                or context.variant_revision != self._variant_revision
                or not entries_unchanged()
            ):
                QMessageBox.warning(self._parent, title, _CHANGED)
                return False
            project_id, variant_id = self._identity
            result = commands.replace_entry_states(
                states,
                runtime,
                expected_project_revision=self._project_revision,
                expected_variant_revision=self._variant_revision,
                expected_variant_ref=VariantRef(VariantId(variant_id), ProjectId(project_id)),
            )
        except Exception:
            _LOG.exception("Unable to verify or apply entry states: %s", title)
            QMessageBox.warning(self._parent, title, "无法确认修改结果，请保留未提交的译文并核对当前词条。")
            return False
        if result.is_success:
            return True
        _LOG.warning("Entry state edit failed: %s (%s)", title, result.diagnostics)
        QMessageBox.warning(self._parent, title, unchanged + _failure_reason(result))
        return False
