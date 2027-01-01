# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Render application diagnostics for local project operations."""

import logging

from transbridge.application.contracts import DiagnosticSeverity, ErrorCategory
from transbridge.application.projects.management import INVALID_PROJECT_NAME
from transbridge.application.projects.snapshots import SnapshotAdvice

_LOG = logging.getLogger(__name__)

# Use this only after checking the actual save receipt, never on a diagnostic code alone.
INCOMPLETE_SAVE_NOTICE = "译文已保存，来源待补充"

_NAME_TAKEN = "已存在同名工程。请更改工程名称，或返回开始页打开已有工程。"
_SAVE_FIRST = "当前工程有未保存的修改，请先保存或放弃修改。"
_REOPEN = "工程内容已变化，请重新打开工程后再试。"
_CHECK_VERSION = "当前翻译版本已变化，请重新选择并确认目标版本。"
_REVIEW_PREVIEW = "生成预览后内容已变化，请重新预览并核对译文。"
_SAVE_SOURCES = "请先保存工程中的来源变更，再操作历史还原点。"

_PROJECT_MESSAGES = {
    "PERMISSION_DENIED": "没有访问工程文件的权限，请检查文件夹权限。",
    "RESOURCE_NOT_FOUND": "找不到所需文件，请检查文件位置。",
    "INVALID_INPUT": "请检查所选工程和文件是否正确。",
    "PROJECT_FORMAT_UNSUPPORTED": "无法读取所选工程，请检查文件是否完整、格式是否受支持。",
    "OPERATION_CANCELLED": "操作已取消。",
    "EXTERNAL_SERVICE_ERROR": "暂时无法连接所需服务，请检查连接后再试。",
    "PROJECTION_AUTHORITY_DIVERGED": "工作台中有尚未提交的修改，请先核对译文并保存。",
    "ACTIVE_PROJECT_REQUIRED": "请先打开一个本地工程。",
    "ACTIVE_VARIANT_REQUIRED": "请先打开工程并选择翻译版本。",
    "ACTIVE_SAVE_IN_PROGRESS": "工程正在保存，请等待保存完成后再试。",
    "ACTIVE_SAVE_REQUIRED": _SAVE_FIRST,
    "DIRTY_DECISION_REQUIRED": _SAVE_FIRST,
    "PROJECT_RENAME_FAILED": "无法确认重命名结果。请重新打开本地工程列表，核对工程名称。",
    "PROJECT_DELETE_FAILED": "无法确认删除结果。请重新打开本地工程列表，核对工程名称和内容。",
    "PROJECT_NAME_EXISTS": _NAME_TAKEN,
    "PROJECT_NAME_ALREADY_EXISTS": _NAME_TAKEN,
    "PROJECT_NAME_CONFLICT": _NAME_TAKEN,
    "PROJECT_VIEW_INSTALL_FAILED": "工程已创建，但暂时无法显示内容。请重新打开工程。",
    "PROJECT_RECORD_OUTSIDE_REPOSITORY": "请选择当前数据目录下的工程。其他目录的工程可通过工程包导入。",
    "PROJECT_RECORD_UNAVAILABLE": "找不到工程记录，请重新查看本地工程列表。",
    "PROJECT_CATALOG_WRITER_BUSY": "本地工程列表正在更新，请稍后重试。",
    "PROJECT_ACTIVE_PREFERENCE_INVALID": "无法确定上次打开的工程，请从列表中选择。",
    "PROJECT_CATALOG_RECORD_UNAVAILABLE": "部分工程无法读取，请检查工程文件是否完整、格式是否受支持。",
    "PROJECT_CATALOG_IDENTITY_MISMATCH": "部分工程与所在目录不匹配，未在列表中显示。",
    "PROJECT_CONTEXT_MISMATCH": "当前工程已切换，请确认工程后再试。",
    "PROJECT_CATALOG_STALE": _REOPEN,
    "PROJECT_UPDATE_STALE": _REOPEN,
    "PREPARED_TRANSITION_STALE": _REOPEN,
    "PROJECT_PROVISIONING_STALE": "当前工程已变化，请重新核对建项信息后再试。",
    "PROJECT_SOURCE_PARSE_FAILED": "无法解析来源文件，请检查文件是否完整、格式是否正确。",
    "PROJECT_SOURCE_NAME_DUPLICATE": "来源文件重名。请移除重复项，或为来源文件使用不同的名称。",
    "PROJECT_SOURCE_PATH_DUPLICATE": "同一来源文件被选择了多次，请移除重复项。",
    "PROJECT_SOURCE_IDENTITY_DUPLICATE": "所选来源重复，请检查来源文件并移除重复项。",
    "PROJECT_SOURCE_NOT_FOUND": "找不到要移除的来源，请核对来源列表。",
    "PROJECT_SOURCE_AMBIGUOUS": "有多个来源与所选文件匹配，请核对来源列表。",
    "PROJECT_SOURCE_BASELINE_AMBIGUOUS": "无法确定此来源对应的译文，请核对当前版本的来源。",
    "PROJECT_SOURCE_DEPENDENCY_AMBIGUOUS": "此来源仍有关联文件，请先核对原版与汉化来源的配对关系。",
    "PROJECT_SOURCE_MULTI_VARIANT_MIGRATION_REQUIRED": "移除来源会影响其他翻译版本，请先完成所有版本的迁移。",
    "PROJECT_SOURCE_BASELINE_REQUIRED": "移除后其他来源将无法用于翻译，请先核对来源之间的关联。",
    "SOURCE_UPDATE_STALE": "来源已变化，请重新选择源文件并核对更新内容。",
    "SOURCE_BASELINE_REQUIRED": "来源内容缺失。仍可编辑和保存译文，需要原文时请补充来源文件。",
    "PROJECT_SOURCE_FINGERPRINT_MISMATCH": "源文件内容与工程记录不一致，请核对所选文件。",
    "VARIANT_NOT_FOUND": "找不到所选翻译版本，请重新选择。",
    "LAST_VARIANT_REQUIRED": "工程至少要保留一个翻译版本。",
    "VARIANT_CONTEXT_MISMATCH": _CHECK_VERSION,
    "TARGET_VARIANT_REVISION_REQUIRED": _CHECK_VERSION,
    "TARGET_VARIANT_REVISION_CHANGED": _CHECK_VERSION,
    "TARGET_PROFILE_CHANGED": _CHECK_VERSION,
    "BASE_TERMINOLOGY_CHANGED": _REVIEW_PREVIEW,
    "SOURCE_PROFILE_CHANGED": _REVIEW_PREVIEW,
    "SOURCE_VARIANT_OVERWRITE_REFUSED": "不能覆盖当前翻译版本，请另存为新版本。",
    "SNAPSHOT_SOURCE_SAVE_REQUIRED": _SAVE_SOURCES,
    "SNAPSHOT_SOURCE_MISMATCH": _SAVE_SOURCES,
    "SNAPSHOT_PROJECT_CHANGED": _REOPEN,
    "SNAPSHOT_RESTORE_FAILED": "无法确认恢复结果，请核对当前翻译版本的内容和所选历史还原点。",
    "SNAPSHOT_DELETE_FAILED": "无法确认删除结果，请重新打开历史还原点列表核对。",
    "TEXT_ENCODING_UNSAVED_CHANGES": "请先保存工程设置。",
    "TEXT_ENCODING_CANCELLED": "已取消保存编码设置。",
    "TEXT_ENCODING_PREVIEW_STALE": "工程设置已变化，请重新打开设置。",
    "TEXT_ENCODING_ENTRY_MAPPING_UNSAFE": "更改编码后无法逐条对应译文，请核对源文件和编码。",
    "PROJECT_ACTIVE_PREFERENCE_WRITE_FAILED": "工程数据已保存，但下次启动时可能需要手动打开工程。",
    "PROJECTION_EVENT_FAILED": "工作台可能未显示最新内容，请核对后重新打开工程。",
    "OLD_LIFECYCLE_LEASE_RELEASE_FAILED": "上一个工程可能仍被占用，请稍后再试。",
    "CLOSE_LIFECYCLE_LEASE_RELEASE_FAILED": "工程已关闭，部分文件可能仍被占用。",
}


def project_diagnostic(diagnostic, fallback: str) -> str:
    """Only reviewed messages and the caller's action belong on the desktop."""
    if getattr(diagnostic, "category", None) == ErrorCategory.INTERNAL:
        return fallback
    code = getattr(diagnostic, "code", None)
    if code in {"PROJECT_RENAME_FAILED", "SNAPSHOT_RESTORE_FAILED", "SNAPSHOT_DELETE_FAILED"}:
        reason = dict(getattr(diagnostic, "details", ())).get("reason")
        if code == "PROJECT_RENAME_FAILED":
            if reason == "INVALID_NAME":
                return INVALID_PROJECT_NAME
        elif isinstance(reason, str) and reason in SnapshotAdvice.__members__:
            return SnapshotAdvice[reason].value
    return _PROJECT_MESSAGES.get(code, fallback)


def project_messages(diagnostics, fallback: str) -> tuple[str, ...]:
    messages = []
    for item in diagnostics:
        _LOG.warning("Project diagnostic %s: %s", getattr(item, "code", None), getattr(item, "message", ""))
        messages.append(project_diagnostic(item, fallback))
    return tuple(dict.fromkeys(messages))


def project_warnings(result, fallback: str) -> tuple[str, ...]:
    return project_messages((d for d in result.diagnostics if d.severity == DiagnosticSeverity.WARNING), fallback)


def project_failure(result, fallback: str) -> str:
    return "\n".join(project_messages(result.diagnostics, fallback)) or fallback
