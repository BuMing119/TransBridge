# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""User-facing terminology synchronization labels and content comparisons."""

from __future__ import annotations

from transbridge.application.terminology_sync.display_text import (
    ACTION_LABELS as ACTION_LABELS,
    EFFECT_LABELS as EFFECT_LABELS,
    STATUS_LABELS as STATUS_LABELS,
    content_text as content_text,
    import_diagnostic as import_diagnostic,
    label as label,
)
from transbridge.application.terminology_sync.plan_models import TerminologySyncAction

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
    "plugin_scope": "插件作用域无法直接同步",
    "suppression_not_representable": "远端不支持本地停用状态",
    "replacement_not_representable": "远端不支持本地替换关系",
    "variant_mapping_conflict": "目标已关联另一翻译版本",
    "remote_snapshot_unstable": "读取期间远端发生变化，请重新生成计划",
    "baseline_unavailable": "缺少共同基线",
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


def target_text(target, fallback: str = "") -> str:
    if target is None:
        return "同步目标：" + (fallback or "尚未选择")
    return f"服务：{target.endpoint} · 远端项目：{target.remote_project_id} · 账号：{target.account_user_id}"
