# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable, task-language projections for the terminology workbench."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum


class TerminologyArea(StrEnum):
    OVERVIEW = "overview"
    TERMS = "terms"
    # Kept as a compatibility route. Selection now lives in the shared project
    # context instead of occupying a top-level page.
    SCHEMES = "schemes"
    VERSIONS = "versions"
    REPORTS = "reports"


TERMINOLOGY_AREAS = (
    (TerminologyArea.TERMS, "术语", "language"),
    (TerminologyArea.VERSIONS, "版本", "clock-hour-3"),
    (TerminologyArea.REPORTS, "报告", "list-details"),
)


@dataclass(frozen=True, slots=True)
class TechnicalDetail:
    label: str
    value: str


@dataclass(frozen=True, slots=True)
class SourceScopeViewState:
    source_id: str
    name: str
    format_label: str
    technical_details: tuple[TechnicalDetail, ...] = ()


@dataclass(frozen=True, slots=True)
class TerminologyPreflightViewState:
    ready: bool
    title: str
    message: str
    project_label: str = ""
    variant_label: str = ""
    scope_label: str = ""
    current_version_label: str = ""
    project_display_name: str = ""
    variant_display_name: str = ""
    current_version_value: str = ""
    expected_scale_label: str = "构建后显示准确规模"
    sources: tuple[SourceScopeViewState, ...] = ()
    diagnostic_code: str | None = None
    technical_details: tuple[TechnicalDetail, ...] = ()
    action_label: str = "创建术语库"
    source_count: int | None = None
    extraction_label: str = ""

    @classmethod
    def unavailable(
        cls, message: str, *, diagnostic_code: str = "TERMINOLOGY_UI_UNAVAILABLE"
    ) -> TerminologyPreflightViewState:
        return cls(False, "暂时不能构建术语库", message, diagnostic_code=diagnostic_code)


@dataclass(frozen=True, slots=True)
class TerminologySummaryViewState:
    title: str
    result: str
    decisions: str
    impact: str
    next_action: str
    is_partial: bool = False
    is_stale: bool = False
    technical_details: tuple[TechnicalDetail, ...] = ()
    term_count: int | None = None
    attention_count: int | None = None
    llm_status: str = ""


@dataclass(frozen=True, slots=True)
class TerminologyNotice:
    title: str
    message: str
    impact: str
    recovery: str
    retry_label: str | None = None
    technical_details: tuple[TechnicalDetail, ...] = ()


_PHASE_LABELS = {
    "capture": "检查工程和来源",
    "parse": "读取已登记来源",
    "assemble": "整理双语内容",
    "extract": "提取术语",
    "reduce": "归并并检查异译",
    "persist": "保存构建结果",
    "validate": "检查发布条件",
    "publish": "发布术语库新版",
    "render": "生成报告文件",
    "finalize": "完成最后检查",
}


def phase_label(value: str) -> str:
    """Translate stable runtime phases without exposing their wire values."""

    return _PHASE_LABELS.get(value, value or "准备中")


def business_diagnostic(code: str, message: str = "") -> TerminologyNotice:
    """Project technical outcomes into impact-first, recoverable user language."""

    notice = _business_notice(code.upper())
    details = (TechnicalDetail("诊断代码", code),)
    if message:
        details += (TechnicalDetail("诊断信息", message),)
    return replace(notice, technical_details=details)


def _business_notice(normalized: str) -> TerminologyNotice:
    if normalized in {"TERMINOLOGY_PROJECT_CONTEXT_MISMATCH", "TERMINOLOGY_VARIANT_CONTEXT_MISMATCH"}:
        return TerminologyNotice(
            "工程或翻译版本已变化", "本次操作针对原来的翻译版本。", "未继续操作。", "请切回原版本并重新打开项目术语。"
        )
    if normalized in {"REVISION_CONFLICT", "REPOSITORY_CONFLICT"}:
        return TerminologyNotice(
            "操作未完成", "术语内容已变化。", "未覆盖较新的调整。", "请核对最新的草稿和版本后重试。"
        )
    if normalized == "PUBLISH_GUARD_REJECTED":
        return TerminologyNotice(
            "操作未完成", "当前术语与发布前的预览不一致。", "未发布新版本。", "请重新检查发布影响。"
        )
    if normalized == "ACTIVE_DRAFT_EXISTS":
        return TerminologyNotice(
            "已有草稿", "当前翻译版本已有待处理的术语。", "原草稿已保留。", "请先核对草稿并决定是否发布。"
        )
    if normalized == "TERMINOLOGY_SOURCE_CHANGED_DURING_CAPTURE":
        return TerminologyNotice(
            "来源已变化", "检查期间来源内容已变化。", "本次未提取术语。", "请确认来源文件保存完毕后重新检查。"
        )
    if normalized == "TERMINOLOGY_SOURCE_CAPABILITY_UNAVAILABLE":
        return TerminologyNotice(
            "无法读取来源", "部分来源的格式暂不支持读取。", "本次未提取术语。", "请核对项目来源的文件格式。"
        )
    if normalized == "TERMINOLOGY_LLM_CONFIG_INVALID":
        return TerminologyNotice(
            "LLM 抽取尚未就绪",
            "当前模型配置无法用于提取术语。",
            "本次未提取术语。",
            "请在设置 → AI 服务中检查模型与连接配置，或切换为“仅规则整理”后重试。",
        )
    if normalized in {
        "TERMINOLOGY_PREFLIGHT_FAILED",
        "TERMINOLOGY_BUILD_INPUT_CAPTURE_FAILED",
        "TERMINOLOGY_SOURCE_READ_FAILED",
    }:
        return TerminologyNotice(
            "暂时无法从项目提取术语", "无法读取提取术语所需的来源。", "本次未提取术语。", "请检查项目来源后重试。"
        )
    if normalized == "BUILD_FAILED":
        return TerminologyNotice(
            "术语提取未完成", "未能整理出完整的术语结果。", "本次未发布新版本。", "请核对来源和提取设置后重试。"
        )
    if normalized == "PUBLISH_FAILED":
        return TerminologyNotice(
            "术语发布未完成", "无法确认本次发布结果。", "请先核对当前生效的版本。", "如未发布，请重新检查发布影响。"
        )
    if normalized == "REPORT_RENDER_FAILED":
        return TerminologyNotice(
            "未能生成质量报告", "报告文件尚不可用。", "不影响术语库。", "请检查保存位置和写入权限后重试。"
        )
    if normalized == "HISTORY_COMPARE_FAILED":
        return TerminologyNotice(
            "版本比较未完成", "无法显示两个版本的差异。", "不影响已有版本。", "请核对所选历史版本后重试。"
        )
    if normalized in {"TERMINOLOGY_PROJECT_REQUIRED", "PROJECT_REQUIRED"}:
        return TerminologyNotice("需要先打开工程", "术语库按工程管理。", "尚未开始任何构建。", "打开工程后重试。")
    if normalized in {"TERMINOLOGY_VARIANT_REQUIRED", "VARIANT_REQUIRED"}:
        return TerminologyNotice(
            "需要选择翻译版本", "术语库会绑定当前翻译版本。", "尚未开始任何构建。", "选择版本后重试。"
        )
    if normalized in {"TERMINOLOGY_SOURCE_REQUIRED", "SOURCE_REQUIRED"}:
        return TerminologyNotice(
            "没有可用来源",
            "当前工程没有已启用的术语构建来源。",
            "不会生成空术语库，也不会影响已有历史。",
            "登记并启用来源后重新检查。",
        )
    if "RELATION" in normalized:
        return TerminologyNotice(
            "来源关系需要确认",
            "部分来源不能确定应与哪个原文来源配对。",
            "构建尚未开始，已有术语库和历史保持不变。",
            "在工程来源设置中完成关联后重试。",
        )
    if "CURSOR_STALE" in normalized:
        return TerminologyNotice(
            "列表内容已经更新",
            "正在按最新结果重新载入首屏。",
            "旧页面不会与新结果混合。",
            "请稍候。",
        )
    if "STALE" in normalized:
        return TerminologyNotice(
            "构建结果已不是当前状态",
            "工程、来源或翻译版本在构建后发生了变化。",
            "该结果只能查看，不能发布为当前术语库。历史与已有版本保持不变。",
            "按当前工程状态重新构建。",
        )
    if "PARTIAL" in normalized:
        return TerminologyNotice(
            "只完成了部分来源",
            "可查看已完成部分并导出质量报告。",
            "默认不能发布为当前完整术语库，已有版本保持不变。",
            "修复未读取来源后重新构建。",
        )
    if "CHANGELOG" in normalized:
        return TerminologyNotice(
            "更新日志生成失败",
            "发布记录已保留。",
            "不影响术语库。",
            "请在报告页重试，无需重新发布。",
            retry_label="重试生成更新日志",
        )
    if "SUPPRESS" in normalized:
        return TerminologyNotice(
            "此术语将不再使用",
            "术语证据和人工调整历史仍会保留。",
            "后续翻译不再优先采用它。",
            "可在人工调整中重新启用。",
        )
    if "NO_EVIDENCE" in normalized:
        return TerminologyNotice(
            "当前项目中暂未找到使用位置",
            "人工决定仍被保留，便于后续来源恢复时继续使用。",
            "不会删除历史证据或发布记录。",
            "确认不再需要时可选择“不再使用”。",
        )
    return TerminologyNotice(
        "操作未完成",
        "无法确认本次术语操作的结果。",
        "请先核对当前术语和草稿。",
        "如未生效，请重试。",
    )


__all__ = [
    "TERMINOLOGY_AREAS",
    "SourceScopeViewState",
    "TechnicalDetail",
    "TerminologyNotice",
    "TerminologyPreflightViewState",
    "TerminologySummaryViewState",
    "TerminologyArea",
    "business_diagnostic",
    "phase_label",
]
