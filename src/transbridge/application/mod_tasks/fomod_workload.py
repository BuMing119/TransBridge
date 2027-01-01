# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind the active mod task to the existing FOMOD preflight and pipeline."""

from collections.abc import Callable
from dataclasses import replace

from transbridge.application.contracts import OperationOutcome
from transbridge.application.fomod import (
    FomodTaskDraft,
    FomodTaskPreflightService,
    PipelineResult,
    StageEvent,
    StageEventType,
)
from transbridge.application.tasks import TaskCancelled
from transbridge.config.language_profiles import LanguageProfileError, load_language_profile
from transbridge.config.llm import LLMConfig
from transbridge.config.text_encoding import TextEncodingDefaults
from transbridge.fileops.filter_rules import DEFAULT_PRESET, FilterRules
from transbridge.fomod.pipeline import FomodPipeline

from .types import TaskError

_STAGES = {
    "discover": "检查安装包",
    "extract": "解压安装包",
    "diff": "对比文件变化",
    "migrate": "核对旧译和新版插件",
    "translate": "处理插件词条",
    "xml": "处理安装界面",
    "filter": "检查打包内容",
    "build": "生成汉化包",
    "publish": "保存汉化包",
}

_ERRORS = {
    "FOMOD_OUTPUT_FORMAT_UNSUPPORTED": "汉化包路径请以 .zip 或 .7z 结尾。",
    "FOMOD_OUTPUT_UNWRITABLE": "请检查汉化包保存目录是否存在且可写。",
    "FOMOD_OUTPUT_IS_INPUT": "汉化包不能覆盖输入文件，请换一个保存位置。",
    "FOMOD_OVERWRITE_CONFIRMATION_REQUIRED": "已有同名文件，请换一个保存位置或明确允许替换。",
    "FOMOD_REVIEW_STALE": "输入安装包或语言已变化，请重新分析后再继续。",
    "FOMOD_XML_TRANSLATION_INVALID": "安装界面译文中的文件名、换行或格式标记与原文不符，请检查后再试。",
    "TARGET_FINGERPRINT_CONFLICT": "保存位置的文件已变化，请核对后重新生成汉化包。",
}


class _TaskSignal:
    def __init__(self, run):
        self._run = run
        self.rejection: TaskError | None = None

    def is_set(self) -> bool:
        return self._run.cancelled()

    def commit(self, run_id: str, mutation: Callable[[], None]) -> bool:
        # The publisher interprets a rejected commit as cancellation and any exception as an I/O failure.
        try:
            self._run.commit(mutation)
        except TaskError as exc:
            self.rejection = exc
            return False
        return True

    def publish(self, event: StageEvent) -> None:
        if event.event_type is StageEventType.STARTED:
            self._run.progress(_STAGES[event.stage.value])


def _preflight(draft: FomodTaskDraft):
    try:
        load_language_profile(draft.target_locale)
    except LanguageProfileError as exc:
        raise TaskError("FOMOD_LANGUAGE_INVALID", "无法读取目标语言，请指定已安装的语言代码。") from exc
    checked = FomodTaskPreflightService().preflight(draft)
    if not checked.ready:
        code = checked.diagnostics[0]
        for prefix, label in (("NEW", "新版 MOD"), ("OLD_ORIGINAL", "旧原版 MOD"), ("OLD", "旧汉化包")):
            if code.startswith(f"FOMOD_{prefix}_ARCHIVE_"):
                raise TaskError(code, f"无法读取{label}，请检查压缩包路径、内容和格式。")
        raise TaskError(code, _ERRORS.get(code, "请检查安装包和输出设置。"))
    return checked


def _pipeline(run, draft: FomodTaskDraft, signal: _TaskSignal, *, include_scripts: bool) -> FomodPipeline:
    scope = draft.options.scope
    preset = {"plugins": "仅插件（最小）", "xml": "仅安装界面"}.get(
        scope, "含脚本 mod" if include_scripts else DEFAULT_PRESET
    )
    dictionary, game = run.ui(
        lambda ctx: (getattr(ctx, "dictionary_base_dir", None), getattr(ctx, "game_profile", None))
    )
    defaults = (
        run.use_cases.resolve("text_encoding_defaults")
        if "text_encoding_defaults" in run.use_cases.names()
        else TextEncodingDefaults()
    )
    return FomodPipeline(
        rules=FilterRules.from_preset(preset),
        llm_config=LLMConfig.load_from_file() if draft.ai_enabled else None,
        dictionary_base_dir=dictionary,
        game=game or "skyrimse",
        source_locale=defaults.load().source_language,
        stage_event_sink=signal,
    )


def run_pipeline(run, draft: FomodTaskDraft, *, include_scripts: bool) -> PipelineResult:
    run.progress("检查安装包和保存位置")
    checked = _preflight(draft)
    run.check()
    signal = _TaskSignal(run)
    pipeline = _pipeline(run, draft, signal, include_scripts=include_scripts)
    options = draft.options
    if not options.inputs:
        # A first run must also reject files replaced between preflight and extraction.
        options = replace(
            options,
            inputs=(
                checked.new_archive_hash,
                checked.old_archive_hash or "",
                checked.old_original_archive_hash or "",
                draft.target_locale,
                options.scope,
            ),
        )
    revision = checked.target_revision
    run.check()
    try:
        pipeline.run(
            draft.new_archive,
            draft.output_archive,
            old_archive=draft.old_archive,
            old_original_archive=draft.old_original_archive,
            target_lang=draft.target_locale,
            fmt=draft.output_format,
            ai_enabled=draft.ai_enabled,
            options=options,
            expected_output_hash=None if revision in ("missing", "not-requested") else revision,
            expected_output_missing=revision == "missing",
            stop_event=signal,
            commit_guard=signal,
        )
    except TaskCancelled as exc:
        if signal.rejection:
            raise signal.rejection from exc
        run.check()
        raise TaskError("FOMOD_CANCELLED", "安装包任务已取消。") from exc
    except RuntimeError as exc:
        report = pipeline.last_report
        if report is None or report.outcome != OperationOutcome.FAILED:
            raise
        failed = next((stage for stage in report.stages if stage.outcome is OperationOutcome.FAILED), None)
        code = failed.diagnostics[0].code if failed else "FOMOD_FAILED"
        stage = _STAGES[failed.stage.value] if failed else "处理安装包"
        raise TaskError(code, _ERRORS.get(code, f"{stage}失败，请检查输入文件和审校选项。")) from exc
    if pipeline.last_report is None:
        raise TaskError("FOMOD_REPORT_MISSING", "未能读取安装包任务结果，请检查保存位置。")
    return pipeline.last_report
