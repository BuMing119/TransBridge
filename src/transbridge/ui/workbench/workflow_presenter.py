# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt-free Workbench hierarchy, summary and contextual-action projections."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePath

from transbridge.application.projects.source_registry import select_workbench_source
from transbridge.application.workbench_statistics import StatisticsMetric, StatisticsSummary
from transbridge.converter.translation_entry import STAGE_LABELS, STAGE_QUESTIONABLE
from transbridge.ui.shell.action_catalog import IntentId


class WorkbenchContentKind(StrEnum):
    PLUGIN = "plugin"
    TRANSLATION_FILE = "translation-file"
    LOCALIZED_STRINGS = "localized-strings"
    GENERIC = "generic"


@dataclass(frozen=True, slots=True)
class WorkbenchContextIdentity:
    project_id: str
    variant_id: str
    content_id: str

    def __post_init__(self) -> None:
        if not all(value.strip() for value in (self.project_id, self.variant_id, self.content_id)):
            raise ValueError("Workbench context identity values must not be empty")


@dataclass(frozen=True, slots=True)
class WorkbenchHierarchyViewState:
    identity: WorkbenchContextIdentity | None
    project_name: str
    variant_name: str
    content_name: str
    content_kind: WorkbenchContentKind
    project_label: str
    variant_label: str
    content_label: str


@dataclass(frozen=True, slots=True)
class ContextActionViewState:
    intent_id: IntentId
    label: str
    enabled: bool
    reason: str | None = None
    secondary: bool = False

    def __post_init__(self) -> None:
        if self.enabled and self.reason is not None:
            raise ValueError("enabled Workbench action cannot carry a disabled reason")
        if not self.enabled and not (self.reason and self.reason.strip()):
            raise ValueError("disabled Workbench action requires a reason")


class WorkbenchWorkflowPresenter:
    """Build Workbench presentation state without owning application commands."""

    _TRANSLATION_FORMATS = frozenset({
        "xml.eet",
        "binary.eet",
        "xml.xt",
        "json.paratranz",
        "json.dsd",
        "json.transbridge",
        "sst.ssu8",
        "sst.ssu9",
    })
    _STRINGS_FORMATS = frozenset({"strings.strings", "strings.dlstrings", "strings.ilstrings"})

    def hierarchy(
        self,
        *,
        project_id: str | None,
        project_name: str | None,
        variant_id: str | None,
        variant_name: str | None,
        sources: Sequence[Mapping[str, object]],
        active_content_id: str | None = None,
    ) -> WorkbenchHierarchyViewState:
        project_name = (project_name or "").strip()
        variant_name = (variant_name or "").strip()
        if not project_id or not project_name or not variant_id:
            return WorkbenchHierarchyViewState(
                None,
                project_name or "无工程",
                variant_name or "无翻译版本",
                "无翻译内容",
                WorkbenchContentKind.GENERIC,
                "本地工程 · 无",
                "翻译版本 · 无",
                "翻译内容 · 无",
            )

        source = self._select_source(sources, active_content_id)
        content_id = str(
            source.get("source_id") or source.get("namespace") or source.get("location") or active_content_id or "empty"
        )
        format_id = str(source.get("format_id") or "").lower()
        location = str(source.get("location") or source.get("path") or "")
        content_name = str(source.get("display_name") or self._basename(location) or "空翻译内容")
        kind = self.content_kind(format_id)
        kind_label = {
            WorkbenchContentKind.PLUGIN: "插件",
            WorkbenchContentKind.TRANSLATION_FILE: "翻译内容",
            WorkbenchContentKind.LOCALIZED_STRINGS: "本地化字符串",
            WorkbenchContentKind.GENERIC: "翻译内容",
        }[kind]
        identity = WorkbenchContextIdentity(str(project_id), str(variant_id), content_id)
        return WorkbenchHierarchyViewState(
            identity,
            project_name,
            variant_name or str(variant_id),
            content_name,
            kind,
            f"本地工程 · {project_name}",
            f"翻译版本 · {variant_name or variant_id}",
            f"{kind_label} · {content_name}",
        )

    @staticmethod
    def actions(
        *,
        has_context: bool,
        visible_entries: int,
        needs_review: int,
        write_supported: bool,
        has_ai_content: bool | None = None,
        has_write_content: bool | None = None,
    ) -> tuple[ContextActionViewState, ...]:
        scope_ready = has_context and visible_entries > 0
        ai_ready = scope_ready if has_ai_content is None else has_ai_content
        write_ready = scope_ready if has_write_content is None else has_context and has_write_content
        no_scope = "当前翻译内容没有可操作词条"
        return (
            ContextActionViewState(
                IntentId.TRANSLATION_AI,
                "AI 翻译",
                ai_ready,
                None if ai_ready else "请先加载可翻译内容",
            ),
            ContextActionViewState(
                IntentId.TRANSLATION_REVIEW,
                "查看有疑问",
                has_context and needs_review > 0,
                None if has_context and needs_review > 0 else f"当前没有“{STAGE_LABELS[STAGE_QUESTIONABLE]}”状态的词条",
            ),
            ContextActionViewState(
                IntentId.PUBLISH_WRITE,
                "导出文件",
                write_ready and write_supported,
                None
                if write_ready and write_supported
                else (no_scope if not write_ready else "当前翻译内容不支持导出文件"),
            ),
            ContextActionViewState(
                IntentId.WORKBENCH_MANAGE,
                "更多",
                has_context,
                None if has_context else "请先打开工程",
                True,
            ),
        )

    @classmethod
    def preview_actions(cls, context, *, has_entries: bool, visible_entries: int, needs_review: int):
        return cls.actions(
            has_context=bool(getattr(context, "project_name", None) or has_entries),
            visible_entries=visible_entries,
            needs_review=needs_review,
            write_supported=cls.supports_write(cls._current_content_kind(context)),
            has_ai_content=has_entries or any(bool(slot.collection) for slot in getattr(context, "slots", {}).values()),
            has_write_content=has_entries,
        )

    @classmethod
    def _current_content_kind(cls, context) -> WorkbenchContentKind:
        sources = getattr(context, "project_sources", ())
        if sources:
            source = select_workbench_source(sources)
            format_id = str(source.get("format_id") or "").lower()
            return cls.content_kind(format_id)
        slot = getattr(context, "active_slot", None)
        if slot is not None:
            if getattr(slot, "plugin", None) is not None or getattr(slot, "esp_path", None):
                return WorkbenchContentKind.PLUGIN
            if getattr(slot, "strings_path", None):
                return WorkbenchContentKind.LOCALIZED_STRINGS
            if any(getattr(slot, name, None) for name in ("eet_path", "xt_path", "sst_path")):
                return WorkbenchContentKind.TRANSLATION_FILE
        return WorkbenchContentKind.GENERIC

    @classmethod
    def supports_write(cls, kind: WorkbenchContentKind) -> bool:
        return kind is not WorkbenchContentKind.GENERIC

    @classmethod
    def content_kind(cls, format_id: str) -> WorkbenchContentKind:
        if format_id == "plugin.sse":
            return WorkbenchContentKind.PLUGIN
        if format_id in cls._STRINGS_FORMATS:
            return WorkbenchContentKind.LOCALIZED_STRINGS
        if format_id in cls._TRANSLATION_FORMATS:
            return WorkbenchContentKind.TRANSLATION_FILE
        return WorkbenchContentKind.GENERIC

    @staticmethod
    def _select_source(
        sources: Sequence[Mapping[str, object]],
        active_content_id: str | None,
    ) -> Mapping[str, object]:
        return select_workbench_source(sources, active_source_id=active_content_id)

    @staticmethod
    def _basename(value: str) -> str:
        if not value:
            return ""
        return PurePath(value.replace("\\", "/")).name


__all__ = [
    "ContextActionViewState",
    "StatisticsMetric",
    "StatisticsSummary",
    "WorkbenchContentKind",
    "WorkbenchContextIdentity",
    "WorkbenchHierarchyViewState",
    "WorkbenchWorkflowPresenter",
]
