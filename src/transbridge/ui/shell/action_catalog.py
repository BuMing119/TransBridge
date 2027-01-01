# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stable user-intent metadata shared by shell action surfaces.

The catalog describes discoverability and presentation only.  It deliberately
does not own callbacks, enabled state, or application commands.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class ActionSection(StrEnum):
    FILE = "file"
    PROJECT = "project"
    TRANSLATION = "translation"
    SYNC_PUBLISH = "sync-publish"
    NEXUS = "nexus"
    VIEW = "view"
    SETTINGS = "settings"
    HELP = "help"


class IntentPlacement(StrEnum):
    PRIMARY = "primary"
    SECONDARY = "secondary"
    CONTEXTUAL = "contextual"


class DangerLevel(StrEnum):
    SAFE = "safe"
    CAUTION = "caution"
    DESTRUCTIVE = "destructive"


class IntentId(StrEnum):
    PROJECT_CREATE = "project.create"
    PROJECT_OPEN = "project.open"
    PROJECT_SAVE = "project.save"
    PROJECT_REFRESH = "project.refresh"
    PROJECT_RENAME = "project.rename"
    PROJECT_SOURCE_UPDATE = "project.source-update"
    PROJECT_TEXT_ENCODING = "project.text-encoding"
    PROJECT_PROPERTIES = "project.properties"
    PROJECT_DELETE = "project.delete"
    PROJECT_VARIANT_MANAGE = "project.variant.manage"
    PROJECT_VARIANT_CREATE = "project.variant.create"
    PROJECT_VARIANT_COPY = "project.variant.copy"
    PROJECT_SNAPSHOT_SAVE = "project.snapshot.save"
    PROJECT_SNAPSHOT_LOAD = "project.snapshot.load"
    PROJECT_SNAPSHOT_DELETE = "project.snapshot.delete"
    PROJECT_SNAPSHOT_MANAGE = "project.snapshot.manage"
    PROJECT_EXPORT = "project.export-transbridge"
    PROJECT_IMPORT = "project.import-transbridge"
    SOURCE_MIGRATE = "source.apply-migration"
    TRANSLATION_AI = "translation.ai-run"
    TRANSLATION_AI_BATCH = "translation.ai-batch"
    TRANSLATION_DICTIONARY = "translation.dictionary"
    TRANSLATION_DICTIONARY_SAVE = "translation.dictionary.save"
    TRANSLATION_DICTIONARY_SAVE_BATCH = "translation.dictionary.save-batch"
    TRANSLATION_DICTIONARY_APPLY = "translation.dictionary.apply"
    TRANSLATION_HISTORY_SEARCH = "translation.history-search"
    TRANSLATION_REVIEW = "translation.review"
    TERMINOLOGY_WORKBENCH = "terminology.workbench"
    WORKBENCH_MANAGE = "workbench.manage"
    WORKBENCH_CONTENT_PREPARE = "workbench.content.prepare"
    SYNC_UPLOAD = "sync.upload"
    SYNC_DOWNLOAD = "sync.download"
    SYNC_DOWNLOAD_BATCH = "sync.download-batch"
    PUBLISH_WRITE = "publish.write"
    PUBLISH_WRITE_BATCH = "publish.write-batch"
    PUBLISH_FOMOD = "publish.fomod"
    NEXUS_MODS = "nexus.mods"
    NEXUS_RELEASE = "nexus.release"
    NEXUS_HISTORY = "nexus.history"
    NEXUS_TRANSLATIONS = "nexus.translations"
    NEXUS_BIND = "nexus.bind"
    NEXUS_CHECK = "nexus.check"
    NEXUS_SOURCE_UPDATE = "nexus.source-update"
    NEXUS_PACKAGE = "nexus.package"
    VIEW_SMART_ASSISTANT = "view.smart-assistant"
    SETTINGS_APPEARANCE = "settings.appearance"
    SETTINGS_SERVICES = "settings.services"
    SETTINGS_NEXUS = "settings.nexus"
    SETTINGS_DICTIONARY = "settings.dictionary"
    SETTINGS_TERMINOLOGY_ALIGNMENT = "settings.terminology-alignment"
    SETTINGS_ALIGNMENT_CACHE_CLEAR = "settings.alignment-cache-clear"
    SETTINGS_ACCOUNT = "settings.account"
    SETTINGS_MESSAGES = "settings.messages"
    HELP_CONTEXT = "help.context"
    HELP_OPEN_LOG_FOLDER = "help.open-log-folder"
    HELP_ABOUT = "help.about"
    HELP_CHECK_UPDATE = "help.check-update"
    APP_EXIT = "app.exit"
    TASK_OPEN_ACTIVITY = "task.open-activity"
    TASK_RETRY = "task.retry"

    # Public vocabulary aliases used by state-driven guidance.  Aliases are
    # the same enum objects, so every surface reaches one catalog intent.
    TRANSLATION_IMPORT_SOURCE = "source.apply-migration"
    TRANSLATION_AI_RUN = "translation.ai-run"
    SYNC_PARATRANZ_UPLOAD = "sync.upload"


@dataclass(frozen=True, slots=True)
class ActionDescriptor:
    intent_id: IntentId
    label: str
    section: ActionSection
    placement: IntentPlacement = IntentPlacement.SECONDARY
    danger: DangerLevel = DangerLevel.SAFE
    shortcut: str | None = None
    checkable: bool = False
    aliases: tuple[str, ...] = ()
    status_tip: str = ""

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise ValueError("action label must not be empty")
        if any(not alias.strip() for alias in self.aliases):
            raise ValueError("action aliases must not contain empty values")


@dataclass(frozen=True, slots=True)
class ActionAvailability:
    """One presentation state; the reason is mandatory while disabled."""

    descriptor: ActionDescriptor
    enabled: bool
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.enabled and self.reason is not None:
            raise ValueError("enabled action cannot carry a disabled reason")
        if not self.enabled and not (self.reason and self.reason.strip()):
            raise ValueError("disabled action requires a user-facing reason")


class ActionCatalog:
    def __init__(self, descriptors: Iterable[ActionDescriptor]) -> None:
        values = tuple(descriptors)
        by_id = {item.intent_id: item for item in values}
        if len(by_id) != len(values):
            raise ValueError("action intent IDs must be unique")
        shortcuts = [item.shortcut.casefold() for item in values if item.shortcut]
        if len(set(shortcuts)) != len(shortcuts):
            raise ValueError("action shortcuts must be unique")
        self._values = values
        self._by_id: Mapping[IntentId, ActionDescriptor] = MappingProxyType(by_id)

    def get(self, intent_id: IntentId) -> ActionDescriptor:
        if intent_id is IntentId.SYNC_DOWNLOAD_BATCH and intent_id not in self._by_id:
            intent_id = IntentId.SYNC_DOWNLOAD
        return self._by_id[intent_id]

    def all(self) -> tuple[ActionDescriptor, ...]:
        return self._values

    def in_section(self, section: ActionSection) -> tuple[ActionDescriptor, ...]:
        return tuple(item for item in self._values if item.section is section)

    def availability(
        self,
        intent_id: IntentId,
        *,
        enabled: bool,
        reason: str | None = None,
    ) -> ActionAvailability:
        return ActionAvailability(self.get(intent_id), enabled, reason)


DEFAULT_ACTION_CATALOG = ActionCatalog((
    ActionDescriptor(
        IntentId.PROJECT_CREATE,
        "新建工程…",
        ActionSection.PROJECT,
        aliases=("新建本地翻译工程", "选择插件", "创建插件工程", "ESP", "ESM", "ESL"),
    ),
    ActionDescriptor(IntentId.PROJECT_OPEN, "打开工程…", ActionSection.PROJECT, aliases=("打开本地翻译工程",)),
    ActionDescriptor(
        IntentId.PROJECT_SAVE, "保存工程", ActionSection.PROJECT, shortcut="Ctrl+S", aliases=("保存当前工程",)
    ),
    ActionDescriptor(IntentId.PROJECT_RENAME, "重命名当前工程…", ActionSection.PROJECT),
    ActionDescriptor(IntentId.PROJECT_SOURCE_UPDATE, "更新源文件…", ActionSection.PROJECT),
    ActionDescriptor(IntentId.PROJECT_TEXT_ENCODING, "文本编码…", ActionSection.PROJECT),
    ActionDescriptor(
        IntentId.PROJECT_PROPERTIES,
        "工程属性…",
        ActionSection.PROJECT,
        status_tip="查看工程名称，管理文本编码和 Nexus Mods 关联",
    ),
    ActionDescriptor(
        IntentId.PROJECT_DELETE,
        "删除工程…",
        ActionSection.PROJECT,
        danger=DangerLevel.DESTRUCTIVE,
        aliases=("删除本地工程",),
    ),
    ActionDescriptor(
        IntentId.PROJECT_REFRESH,
        "刷新项目列表",
        ActionSection.SYNC_PUBLISH,
        placement=IntentPlacement.CONTEXTUAL,
        shortcut="Ctrl+R",
        aliases=("刷新工程列表", "刷新 ParaTranz 项目列表"),
        status_tip="刷新 ParaTranz 云端项目列表",
    ),
    ActionDescriptor(IntentId.PROJECT_VARIANT_MANAGE, "管理翻译版本…", ActionSection.PROJECT),
    ActionDescriptor(IntentId.PROJECT_VARIANT_CREATE, "新建翻译版本…", ActionSection.PROJECT),
    ActionDescriptor(IntentId.PROJECT_VARIANT_COPY, "复制当前翻译版本…", ActionSection.PROJECT),
    ActionDescriptor(IntentId.PROJECT_SNAPSHOT_SAVE, "创建历史还原点…", ActionSection.PROJECT),
    ActionDescriptor(
        IntentId.PROJECT_SNAPSHOT_LOAD,
        "载入历史还原点…",
        ActionSection.PROJECT,
        danger=DangerLevel.CAUTION,
    ),
    ActionDescriptor(
        IntentId.PROJECT_SNAPSHOT_DELETE,
        "删除历史还原点…",
        ActionSection.PROJECT,
        danger=DangerLevel.DESTRUCTIVE,
    ),
    ActionDescriptor(IntentId.PROJECT_SNAPSHOT_MANAGE, "历史还原…", ActionSection.PROJECT, aliases=("快照",)),
    ActionDescriptor(IntentId.PROJECT_EXPORT, "导出工程包…", ActionSection.PROJECT, aliases=("导出 .transbridge",)),
    ActionDescriptor(
        IntentId.PROJECT_IMPORT,
        "导入工程包…",
        ActionSection.PROJECT,
        danger=DangerLevel.CAUTION,
        aliases=("导入 .transbridge",),
    ),
    ActionDescriptor(
        IntentId.SOURCE_MIGRATE,
        "导入译文…",
        ActionSection.TRANSLATION,
        aliases=("导入已有译文", "迁移源", "EET", "XT", "SST", "DSD JSON", "ParaTranz JSON", "Strings"),
        status_tip="从文件导入译文到当前内容；保留或替换已有译文，不添加新的来源文件",
    ),
    ActionDescriptor(
        IntentId.TRANSLATION_AI,
        "AI 翻译…",
        ActionSection.TRANSLATION,
        placement=IntentPlacement.PRIMARY,
        aliases=("批量翻译插件", "批量翻译 ESP", "ESP AI 翻译"),
        status_tip="选择一个或多个翻译内容，使用统一的 AI 翻译任务",
    ),
    ActionDescriptor(
        IntentId.TRANSLATION_DICTIONARY,
        "词典与历史搜索…",
        ActionSection.TRANSLATION,
        aliases=("词典查询", "翻译词典", "查词", "搜索历史翻译与术语", "翻译历史", "术语", "词库"),
        status_tip="打开统一搜索窗口，检索当前词典及全部本地历史译文与术语",
    ),
    ActionDescriptor(
        IntentId.TRANSLATION_DICTIONARY_SAVE,
        "存入当前文件",
        ActionSection.TRANSLATION,
        aliases=("存入词典", "存为词典"),
        status_tip="将当前文件的双语词条存入词典",
    ),
    ActionDescriptor(
        IntentId.TRANSLATION_DICTIONARY_SAVE_BATCH,
        "批量存入词典…",
        ActionSection.TRANSLATION,
        aliases=("批量转换词典", "批量存入个人库"),
        status_tip="配对原文插件与译文文件，批量存入个人库",
    ),
    ActionDescriptor(
        IntentId.TRANSLATION_DICTIONARY_APPLY,
        "套用词典",
        ActionSection.TRANSLATION,
        status_tip="用词典补全当前文件的空白译文",
    ),
    ActionDescriptor(
        IntentId.TRANSLATION_HISTORY_SEARCH,
        "搜索历史翻译与术语…",
        ActionSection.TRANSLATION,
        aliases=("搜索译文", "翻译历史", "查找术语"),
        status_tip="按原文或译文搜索所有已保存的本地翻译与术语",
    ),
    ActionDescriptor(
        IntentId.TRANSLATION_REVIEW,
        "查看有疑问词条",
        ActionSection.TRANSLATION,
        placement=IntentPlacement.CONTEXTUAL,
    ),
    ActionDescriptor(
        IntentId.TERMINOLOGY_WORKBENCH,
        "构建术语库…",
        ActionSection.TRANSLATION,
        placement=IntentPlacement.PRIMARY,
        aliases=("术语工作台", "检查异译", "术语历史", "术语报告"),
        status_tip="构建、检查、调整并发布当前工程的项目术语库",
    ),
    ActionDescriptor(
        IntentId.WORKBENCH_MANAGE,
        "管理当前翻译内容",
        ActionSection.PROJECT,
        placement=IntentPlacement.CONTEXTUAL,
        danger=DangerLevel.CAUTION,
    ),
    ActionDescriptor(
        IntentId.WORKBENCH_CONTENT_PREPARE,
        "添加翻译文件…",
        ActionSection.PROJECT,
        placement=IntentPlacement.CONTEXTUAL,
        aliases=(
            "打开翻译文件",
            "当前工程加载插件",
            "添加新插件",
            "解析插件",
            "打开文件",
            "EET",
            "SST",
            "DSD JSON",
            "ParaTranz JSON",
        ),
        status_tip="打开文件作为当前工程的新翻译内容；可同时导入一份已有译文",
    ),
    ActionDescriptor(
        IntentId.SYNC_UPLOAD,
        "上传…",
        ActionSection.SYNC_PUBLISH,
        danger=DangerLevel.CAUTION,
        aliases=("上传当前内容", "上传当前内容至 ParaTranz", "批量上传", "批量上传至 ParaTranz"),
    ),
    ActionDescriptor(
        IntentId.SYNC_DOWNLOAD,
        "下载并合并…",
        ActionSection.SYNC_PUBLISH,
        danger=DangerLevel.CAUTION,
        aliases=("从paratranz上同步", "下载更新", "下载", "批量下载", "下载合并", "ParaTranz"),
        status_tip="从 ParaTranz 下载译文，审阅后合并到本地翻译内容",
    ),
    ActionDescriptor(
        IntentId.PUBLISH_WRITE,
        "导出当前文件…",
        ActionSection.TRANSLATION,
        placement=IntentPlacement.PRIMARY,
        danger=DangerLevel.CAUTION,
        aliases=("导出文件", "写回当前文件", "DSD JSON", "ParaTranz JSON"),
        status_tip="选择当前文件的输出格式和保存位置，自动检查后导出",
    ),
    ActionDescriptor(
        IntentId.PUBLISH_WRITE_BATCH,
        "批量导出文件…",
        ActionSection.TRANSLATION,
        danger=DangerLevel.CAUTION,
        aliases=("批量写回文件",),
    ),
    ActionDescriptor(
        IntentId.PUBLISH_FOMOD,
        "翻译 FOMOD 安装包…",
        ActionSection.TRANSLATION,
        danger=DangerLevel.CAUTION,
    ),
    ActionDescriptor(IntentId.NEXUS_MODS, "我的 Mod", ActionSection.NEXUS, aliases=("Nexus Mods", "N 网")),
    ActionDescriptor(IntentId.NEXUS_RELEASE, "发布中心", ActionSection.NEXUS, aliases=("Nexus 发布汉化",)),
    ActionDescriptor(IntentId.NEXUS_HISTORY, "发布记录", ActionSection.NEXUS, aliases=("Nexus 发布历史",)),
    ActionDescriptor(IntentId.NEXUS_TRANSLATIONS, "汉化管理", ActionSection.NEXUS, aliases=("Nexus 检查全部",)),
    ActionDescriptor(IntentId.NEXUS_BIND, "关联当前工程…", ActionSection.NEXUS, aliases=("Nexus 关联",)),
    ActionDescriptor(IntentId.NEXUS_CHECK, "检查原版更新", ActionSection.NEXUS, aliases=("Nexus 更新",)),
    ActionDescriptor(IntentId.NEXUS_SOURCE_UPDATE, "更新原版文件…", ActionSection.NEXUS, aliases=("Nexus 迁移",)),
    ActionDescriptor(IntentId.NEXUS_PACKAGE, "打包汉化…", ActionSection.NEXUS, aliases=("离线打包", "ZIP", "7z")),
    ActionDescriptor(IntentId.SETTINGS_NEXUS, "Nexus Mods 设置…", ActionSection.NEXUS, aliases=("N 网账号",)),
    ActionDescriptor(
        IntentId.VIEW_SMART_ASSISTANT,
        "智能助手",
        ActionSection.VIEW,
        shortcut="Ctrl+Shift+I",
        checkable=True,
        aliases=("智能助手面板", "聊天", "助手"),
    ),
    ActionDescriptor(
        IntentId.SETTINGS_APPEARANCE,
        "通用设置…",
        ActionSection.SETTINGS,
        aliases=("通用设置", "主题", "浅色", "深色", "语言", "无障碍", "AI 设置", "Embedding 设置", "ParaTranz 设置"),
        status_tip="管理外观、AI 服务、Embedding、ParaTranz 与默认参数",
    ),
    ActionDescriptor(
        IntentId.SETTINGS_SERVICES,
        "AI 服务与 API…",
        ActionSection.SETTINGS,
        aliases=("服务与 API 配置",),
        status_tip="打开统一设置中的 AI 服务页面，管理 API 与模型",
    ),
    ActionDescriptor(
        IntentId.SETTINGS_DICTIONARY,
        "翻译词典设置…",
        ActionSection.SETTINGS,
        aliases=("词典设置", "主库管理", "导入主库"),
        status_tip="管理翻译词典自动存入、套用与主库",
    ),
    ActionDescriptor(
        IntentId.SETTINGS_TERMINOLOGY_ALIGNMENT,
        "AI 术语定位偏好…",
        ActionSection.SETTINGS,
        aliases=("AI 术语位置判断",),
        status_tip="更改自动 AI 术语位置判断及启动询问偏好",
    ),
    ActionDescriptor(
        IntentId.SETTINGS_ALIGNMENT_CACHE_CLEAR,
        "清除当前版本定位缓存",
        ActionSection.PROJECT,
        status_tip="清除当前翻译版本的定位判断，不修改译文或其他版本的缓存",
    ),
    ActionDescriptor(
        IntentId.SETTINGS_ACCOUNT, "账户信息…", ActionSection.SYNC_PUBLISH, aliases=("ParaTranz 账户信息",)
    ),
    ActionDescriptor(IntentId.SETTINGS_MESSAGES, "私信…", ActionSection.SYNC_PUBLISH, aliases=("ParaTranz 私信",)),
    ActionDescriptor(
        IntentId.HELP_CONTEXT,
        "功能与术语帮助",
        ActionSection.HELP,
        shortcut="F1",
        aliases=("帮助", "术语", "使用指南", "快捷键"),
        status_tip="打开功能与术语帮助，浏览或搜索使用说明",
    ),
    ActionDescriptor(
        IntentId.HELP_OPEN_LOG_FOLDER,
        "打开日志文件夹",
        ActionSection.HELP,
        aliases=("排障", "运行日志"),
        status_tip="在本机查看日志，打开文件夹不会发送日志",
    ),
    ActionDescriptor(
        IntentId.HELP_ABOUT,
        "关于 TransBridge",
        ActionSection.HELP,
        aliases=("版本", "许可", "开源协议", "关于"),
        status_tip="查看 TransBridge 版本、致谢、开源许可与环境信息",
    ),
    ActionDescriptor(
        IntentId.HELP_CHECK_UPDATE,
        "检查更新",
        ActionSection.HELP,
        aliases=("更新", "新版本", "软件更新"),
        status_tip="检查 GitHub 发布的 TransBridge 新版本",
    ),
    ActionDescriptor(IntentId.APP_EXIT, "退出", ActionSection.PROJECT, shortcut="Ctrl+Q"),
    ActionDescriptor(
        IntentId.TASK_OPEN_ACTIVITY,
        "任务与结果…",
        ActionSection.VIEW,
        placement=IntentPlacement.CONTEXTUAL,
        aliases=("查看任务与结果",),
    ),
    ActionDescriptor(
        IntentId.TASK_RETRY,
        "重新检查并重试任务",
        ActionSection.VIEW,
        placement=IntentPlacement.CONTEXTUAL,
        danger=DangerLevel.CAUTION,
    ),
))


__all__ = [
    "ActionAvailability",
    "ActionCatalog",
    "ActionDescriptor",
    "ActionSection",
    "DEFAULT_ACTION_CATALOG",
    "DangerLevel",
    "IntentId",
    "IntentPlacement",
]
