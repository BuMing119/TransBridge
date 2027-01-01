# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared labels and field formatting for assistant and desktop synchronization reports."""

from __future__ import annotations

from .execution_models import TerminologySyncItemStatus
from .preflight import MappingStatus

MAPPING_MESSAGES = {
    MappingStatus.NO_PROJECT: "请先打开要同步的工程。",
    MappingStatus.NO_VARIANT: "请先选择要同步的翻译版本，再打开术语窗口。",
    MappingStatus.NO_TARGET: "请先将当前工程关联到已验证的 ParaTranz 项目。",
    MappingStatus.NO_CREDENTIALS: "请在设置中登录 ParaTranz 后再同步。",
    MappingStatus.ACCOUNT_CHANGED: "请核对 ParaTranz 服务器和账号，确保与工程关联的信息一致。",
    MappingStatus.NO_VERSION: "请先为当前翻译版本发布一份术语表。",
    MappingStatus.STORAGE_UNAVAILABLE: "无法写入本地术语库，请检查文件和写入权限。",
    MappingStatus.UNMAPPED: "请将当前翻译版本关联到下方项目。关联后会先列出同步影响。",
    MappingStatus.REPLACE: "下方项目已关联其他翻译版本。更换后，原版本将不再与该项目同步。",
    MappingStatus.CHANGE_MODE: "当前关联使用了不同的同步方式。切换后会先列出同步影响。",
}

ACTION_LABELS = {
    "create_remote": "新增远端术语",
    "update_remote": "更新远端术语",
    "delete_remote": "删除远端术语",
    "propose_local_add": "建议新增本地术语",
    "propose_local_update": "建议更新本地术语",
    "propose_local_suppression": "建议停用本地术语",
    "adopt_link": "关联已有远端术语",
    "skip": "无需变更",
    "lossy_mapping": "存在无法同步的属性",
    "conflict": "需要解决冲突",
    "blocked": "无法执行",
}
STATUS_LABELS = {
    "succeeded": "成功",
    "failed": "失败",
    "skipped": "跳过",
    "unknown": "远端结果未知",
    "cancelled": "已停止",
    "reconciled": "已核对",
    "queued": "等待执行",
    "running": "执行中",
    "paused": "已暂停",
    "cancelling": "正在停止",
    "completed": "已完成",
}
EFFECT_LABELS = {
    "add": "新增到草稿",
    "update": "更新草稿",
    "suppress": "停用术语",
    "reject": "拒绝变化",
    "conflict": "阻断，需处理",
    "no_change": "无需修改",
}
_IMPORT_DIAGNOSTICS = {
    "remote conflict requires edit or rejection": "两端均已修改：请选择“编辑”确认译名，或“拒绝”保留本地内容。",
    "local term for remote deletion no longer exists": "本地术语已不存在：拒绝此项，或重新同步后复核。",
    "local term changed after remote deletion was planned": "本地术语已改变：拒绝删除，或重新同步后复核。",
    "inbound item has no committable terminology content": "此项没有可导入内容，请拒绝或重新同步。",
    "remote attributes are not representable in local decisions": (
        "远端大小写或词性属性无法导入：请拒绝此项并调整远端属性后重新同步。"
    ),
    "local term changed after inbound update was planned": (
        "本地术语已改变：请选择“编辑”确认译名，或“拒绝”保留本地内容。"
    ),
    "normalized original conflicts with an existing draft term": "草稿中已有同名术语：请拒绝此项并在草稿中解决重名。",
}


_OUTCOME_REASONS = {
    "ALREADY_CONFIRMED": "此前已完成，无需重复同步",
    "NO_REMOTE_WRITE": "未修改远端术语",
    "ABORTED_AFTER_FATAL_REMOTE_ERROR": "此前的请求失败，此项未提交",
    "REMOTE_AUTHENTICATION": "请重新登录 ParaTranz",
    "REMOTE_AUTHORIZATION": "请核对项目写入权限",
    "REMOTE_NOT_FOUND": "请核对远端项目和术语是否存在",
    "REMOTE_CONFLICT": "远端内容有冲突，请先核对",
    "REMOTE_RATE_LIMITED": "请求过于频繁，请稍后再试",
    "REMOTE_UNAVAILABLE": "ParaTranz 暂时不可用",
}


def outcome_reason(item) -> str:
    if item.status is TerminologySyncItemStatus.UNKNOWN:
        return "请先核对远端内容，避免重复写入"
    if item.status is TerminologySyncItemStatus.FAILED:
        return _OUTCOME_REASONS.get(item.code, "请查看技术详情，核对失败原因")
    return _OUTCOME_REASONS.get(item.code, "—")


def label(value, labels) -> str:
    key = str(getattr(value, "value", value))
    return labels.get(key, key)


def import_diagnostic(message: str | None) -> str:
    return _IMPORT_DIAGNOSTICS.get(message, message or "")


def content_text(content) -> str:
    if content is None:
        return "—"
    scope = getattr(content, "scope", "project")
    scope = getattr(scope, "canonical_key", scope)
    values = [f"{content.original} → {content.translation or '（无译名）'}"]
    if getattr(content, "suppressed", False):
        values.append("停用")
    if str(scope).startswith("plugin:"):
        values.append(f"插件：{str(scope)[7:]}")
    else:
        values.append("范围：当前项目")
    if getattr(content, "variants", ()):
        values.append("别名：" + "、".join(content.variants))
    note = getattr(content, "note", getattr(content, "notes", ""))
    if note:
        values.append("备注：" + note)
    if getattr(content, "case_sensitive", False):
        values.append("区分大小写")
    if getattr(content, "part_of_speech", ""):
        values.append("词性：" + content.part_of_speech)
    if str(getattr(content, "status", "")) == "review_required":
        values.append("待复核，尚不能发布")
    return "\n".join(values)
