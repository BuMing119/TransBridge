# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""User-facing terminology synchronization labels and content comparisons."""

from __future__ import annotations

from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.application.terminology_sync.display_text import (
    ACTION_LABELS as ACTION_LABELS,
    EFFECT_LABELS as EFFECT_LABELS,
    STATUS_LABELS as STATUS_LABELS,
    content_text as content_text,
    import_diagnostic as import_diagnostic,
    label as label,
)
from transbridge.application.terminology_sync.plan_models import TerminologySyncAction
from transbridge.application.terminology_sync.preflight import MappingStatus
from transbridge.application.terminology_sync.use_case import TerminologySyncPlanStaleError

MAPPING_ACTIONS = {
    MappingStatus.UNMAPPED: "关联当前翻译版本",
    MappingStatus.REPLACE: "确认更换关联版本",
    MappingStatus.CHANGE_MODE: "切换同步方式",
}

REASON_LABELS = {
    "local_only": "仅本地存在",
    "independent_remote": "仅远端存在",
    "unchanged_echo": "两端内容未改变",
    "safe_match_proposal": "两端内容一致，可建立关联",
    "local_changed": "本地内容已改变",
    "remote_changed": "远端内容已改变",
    "both_changed": "两端均有修改，需要复核",
    "local_deleted": "本地术语已停用或删除",
    "remote_deleted": "远端术语已删除",
    "both_deleted": "两端均已删除",
    "unknown_outcome": "上次远端结果未知，先核对再继续",
    "remote_id_missing": "关联的远端术语已不存在",
    "remote_id_reused": "远端编号对应的内容已改变",
    "duplicate_local_identity": "本地存在重复术语",
    "duplicate_remote_identity": "远端存在重复术语",
    "plugin_scope": "仅适用于特定插件的术语无法直接同步",
    "suppression_not_representable": "远端不支持本地停用状态",
    "replacement_not_representable": "远端不支持本地替换关系",
    "variant_mapping_conflict": "目标已关联另一翻译版本",
    "remote_snapshot_unstable": "读取期间远端发生变化，请重新核对",
    "baseline_unavailable": "缺少上次同步的记录",
}
INBOUND_LABELS = {
    "remote_add": "远端新增",
    "remote_update": "远端修改",
    "remote_delete": "远端删除 → 本地停用",
    "remote_conflict": "两端冲突",
}


def plan_comparison(item) -> tuple[str, str]:
    if item.action is TerminologySyncAction.DELETE_REMOTE:
        return content_text(item.remote), "删除远端术语；无法自动撤销"
    if item.action in {TerminologySyncAction.CREATE_REMOTE, TerminologySyncAction.UPDATE_REMOTE}:
        return content_text(item.remote), content_text(item.local)
    if item.action is TerminologySyncAction.PROPOSE_LOCAL_SUPPRESSION:
        return content_text(item.local), "导入草稿后停用；发布后生效"
    if item.action in {TerminologySyncAction.PROPOSE_LOCAL_ADD, TerminologySyncAction.PROPOSE_LOCAL_UPDATE}:
        return content_text(item.local), content_text(item.remote)
    return content_text(item.local), content_text(item.remote)


def target_text(target) -> str:
    if target is None:
        return "同步目标：尚未选择"
    account = target.account_user_id or "未验证"
    return f"服务：{target.endpoint} · 远端项目：{target.remote_project_id} · 账号：{account}"


def confirmation_copy(summary) -> str | None:
    if not summary.requires_confirmation or summary.blocked or summary.has_conflicts or not summary.execution_available:
        return None
    counts = dict(summary.counts)
    if counts.get("delete_remote"):
        return f"将删除 {counts['delete_remote']} 项远端术语，删除后不可自动撤销。请先核对下方变化。"
    return "请先核对下方变化。远端修改将直接生效，下载的变化仍需复核和发布。"


def impact_text(summary) -> str:
    detail = "、".join(f"{label(name, ACTION_LABELS)} {count} 项" for name, count in summary.counts) or "无变更"
    pending = sum(
        count
        for action, count in summary.counts
        if action
        in (
            TerminologySyncAction.PROPOSE_LOCAL_ADD,
            TerminologySyncAction.PROPOSE_LOCAL_UPDATE,
            TerminologySyncAction.PROPOSE_LOCAL_SUPPRESSION,
        )
    )
    if pending:
        detail += f"。同步后有 {pending} 项待复核，不会自动发布"
    if summary.blocked or summary.has_conflicts:
        detail += "。请先处理下方冲突或无法同步的术语，再重新同步"
    elif not summary.execution_available:
        detail += "。暂时无法使用此同步方式"
    return f"同步影响：{detail}。"


def error_text(error: object) -> str:
    if isinstance(error, TerminologySyncPlanStaleError):
        return "同步目标或术语已变化，请重新核对。"
    if isinstance(error, PermissionError):
        return "请核对工程和术语库的访问权限。"
    if isinstance(error, ExternalServiceError):
        if error.category in (ExternalServiceCategory.AUTHORIZATION, ExternalServiceCategory.AUTHENTICATION):
            return "请核对 ParaTranz 账号和项目访问权限。"
        if error.category is ExternalServiceCategory.NOT_FOUND:
            return "找不到远端项目，请核对工程关联的 ParaTranz 项目。"
        return "无法确认 ParaTranz 的处理结果，请先核对远端内容。"
    return "请核对当前工程、术语版本和同步目标。"
