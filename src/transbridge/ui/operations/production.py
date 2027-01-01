# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Concrete production feature adapters for the operation-plan facade."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import cache, partial
import hashlib
import logging
from pathlib import Path
import sqlite3
from threading import RLock

from transbridge.application.contracts import RequestContext
from transbridge.application.fomod import (
    FomodTaskDraft,
    FomodTaskEntrypoint,
    FomodTaskPreflightService,
    PipelineEngine,
)
from transbridge.application.fomod.review import ReviewReport
from transbridge.application.io.operation_write import (
    HydratedWritePreflightService,
    HydratedWriteWorkload as HydratedWriteWorkload,
)
from transbridge.application.tasks import JobState, OwnerRef, TaskRuntime
from transbridge.application.terminology_profiles import TerminologyProfileWriteProjectionSource
from transbridge.bootstrap.runtime import AppRuntime
from transbridge.config.language_profiles import discover_language_profiles
from transbridge.config.text_encoding import TextEncodingDefaults
from transbridge.ui.text_encoding import effective_text_encodings

from .batch_download_session import open_batch_download
from .categorized_upload_bridge import open_file_upload
from .errors import OperationCompositionError
from .execution_dialog import FomodPlanDialog
from .facade import OperationFeatureAdapter, OperationPlanFacade, RuntimeContextFactory
from .fomod_result import fomod_check_message, fomod_operation_result
from .mappers import (
    FomodOperationMapper,
    OperationPlanDraft,
)
from .plan_dialog import OperationPlanDialog
from .plan_view import EditableControl, EditableFieldState, OperationKind
from .preflight_view import PreflightCheckState, PreflightCheckStatus
from .production_support import (
    blocked as _blocked,
    context_factory as _context_factory,
    operation_request as _operation_request,
    trim_cache as _trim_cache,
)
from .runtime_adapter import OperationTaskAdapter
from .write_dialog import WritePlanDialog
from .write_feature import build_write_feature

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _FomodRequest:
    draft: FomodTaskDraft
    rules: object


def build_operation_plan_facade(
    runtime: AppRuntime,
    runtime_context: RequestContext | RuntimeContextFactory,
    *,
    dialog_factory=OperationPlanDialog,
    parent=None,
) -> OperationPlanFacade:
    """Compose current transfer launchers and write/FOMOD plan adapters.

    This constructor performs no remote or formal-file side effect.
    """

    context_factory = _context_factory(runtime_context)
    operation_tasks = OperationTaskAdapter(runtime.tasks)
    fomod_cache: dict[int, object] = {}
    retained_results: dict[str, object] = {}
    pending_reviews: dict[str, ReviewReport] = {}
    cache_lock = RLock()
    facade = None
    profile_projection = None
    use_cases = getattr(runtime, "use_cases", None)
    names = () if use_cases is None else use_cases.names()
    task_store = use_cases.resolve("task_store") if "task_store" in names else None
    encoding_service = use_cases.resolve("project_text_encodings") if "project_text_encodings" in names else None
    encoding_defaults = use_cases.resolve("text_encoding_defaults") if "text_encoding_defaults" in names else None
    runtime_settings = getattr(runtime, "settings", None)
    dictionary_base_dir = (
        runtime_settings.get("translation_memory_root") if isinstance(runtime_settings, Mapping) else None
    )

    def write_encodings(request):
        try:
            return effective_text_encodings(request, encoding_service, encoding_defaults)
        except (OSError, RuntimeError, ValueError) as exc:
            raise OperationCompositionError("无法读取文本编码设置，请核对当前工程和编码设置后重新导出。") from exc

    if use_cases is not None and "terminology_profile_service_factory" in use_cases.names():
        profile_services = use_cases.resolve("terminology_profile_service_factory")
        profile_projection = TerminologyProfileWriteProjectionSource(
            profile_services.profile_service_for,
            base_snapshot_for=profile_services.base_terminology_snapshot,
        )
    write_preflights = HydratedWritePreflightService(entry_projection=profile_projection)
    fomod_preflights = FomodTaskPreflightService()

    def retain_result(run_id, result, review):
        with cache_lock:
            if review is not None and result.value is not None:
                # Large binary previews live only until the dialog has received the terminal event.
                pending_reviews[run_id] = review
                while len(pending_reviews) > 8:
                    pending_reviews.pop(next(iter(pending_reviews)))
            retained_results[run_id] = result
            while len(retained_results) > 100:
                retained_results.pop(next(iter(retained_results)))
        if facade is not None:
            facade.notify_result_ready(run_id)

    def take_review(run_id):
        with cache_lock:
            return pending_reviews.pop(run_id, None)

    def fomod_checks(value: object) -> tuple[PreflightCheckState, ...]:
        if not isinstance(value, _FomodRequest):
            return (_blocked("FOMOD_REQUEST_INVALID", "FOMOD 请求无效"),)
        checked = fomod_preflights.preflight(value.draft)
        with cache_lock:
            fomod_cache[id(value)] = checked
            _trim_cache(fomod_cache)
        checks = [
            PreflightCheckState(code, "安装包", PreflightCheckStatus.BLOCKED, fomod_check_message(code))
            for code in checked.diagnostics
        ]
        if checked.ready:
            checks.append(PreflightCheckState("FOMOD_TYPED_PREFLIGHT", "安装包", PreflightCheckStatus.PASSED))
        checks.extend(
            PreflightCheckState(warning, "输出提示", PreflightCheckStatus.WARNING, warning)
            for warning in checked.warnings
        )
        return tuple(checks)

    def create_fomod(_context, _batch: bool, values):
        draft = values.get("draft")
        rules = values.get("rules")
        if not isinstance(draft, FomodTaskDraft) or rules is None:
            raise OperationCompositionError("请重新选择要翻译的 MOD。")
        request = _FomodRequest(draft, rules)
        return _fomod_plan(request)

    def edit_fomod(draft, fields):
        request = _operation_request(draft, _FomodRequest)
        edits = dict(fields)
        edited = replace(
            request.draft,
            output_archive=edits.get("output_archive", request.draft.output_archive).strip(),
            overwrite_confirmed=edits.get("overwrite_confirmed", "false").strip().casefold()
            in {"1", "true", "yes", "是"},
        )
        return _fomod_plan(_FomodRequest(edited, request.rules))

    def discard_fomod(draft):
        request = _operation_request(draft, _FomodRequest)
        with cache_lock:
            fomod_cache.pop(id(request), None)

    def submit_fomod(draft, _preflight, owner: OwnerRef, tasks: TaskRuntime):
        request = _operation_request(draft, _FomodRequest)
        with cache_lock:
            checked = fomod_cache.pop(id(request), None)
        if checked is None or not checked.ready:
            raise OperationCompositionError("请重新检查输入归档和输出位置，再确认构建。")

        @cache
        def run_encodings():
            # Load once in the worker. A settings change during translation cannot reclassify its history.
            return (encoding_defaults or TextEncodingDefaults()).load()

        def on_report(report):
            review = getattr(report, "review", None)
            history_failed = False
            if review is not None and task_store is not None:
                try:
                    task_store.fomod().save(
                        owner,
                        report,
                        new_archive=request.draft.new_archive,
                        game="skyrimse",
                        source_locale=run_encodings().source_language,
                    )
                except (OSError, sqlite3.Error, RuntimeError, ValueError):
                    _LOG.warning("FOMOD 审校记录保存失败，任务 %s", report.run_id, exc_info=True)
                    history_failed = True
            retain_result(report.run_id, fomod_operation_result(report, history_failed=history_failed), review)

        entrypoint = FomodTaskEntrypoint(
            tasks,
            _fomod_engine_factory(
                request.rules,
                dictionary_base_dir=dictionary_base_dir,
                encoding_defaults=run_encodings,
            ),
        )
        try:
            return entrypoint.submit(checked, owner, on_report=on_report, defer_input_check=True)
        except (OSError, ValueError) as exc:
            raise OperationCompositionError("安装包或输出文件可能已变化，请重新检查。") from exc

    def read_result(ref, owner):
        snapshot = runtime.tasks.get(ref, owner)
        if snapshot.specification.job_type == "operation.fomod":
            with cache_lock:
                return retained_results.get(ref.run_id)
        return operation_tasks.result(ref, owner)

    def result_action(ref, owner):
        coordinator = getattr(parent, "nexus_coordinator", None)
        if coordinator is None or runtime.tasks.get(ref, owner).state is not JobState.COMPLETED:
            return None
        from transbridge.ui.nexus.package_receipt import package_action

        return package_action(
            read_result(ref, owner),
            current=lambda: operation_tasks.export_current(ref, owner),
            package=coordinator.package,
            open_archive=coordinator.open_archive,
        )

    features = (
        build_write_feature(context_factory, operation_tasks, write_preflights, text_encodings=write_encodings),
        OperationFeatureAdapter(
            OperationKind.FOMOD,
            FomodOperationMapper(fomod_checks),
            create_fomod,
            submit_fomod,
            edit_fomod,
            lambda _context, batch: not batch,
            discard_fomod,
        ),
    )
    dialog_factories = None
    if dialog_factory is OperationPlanDialog:
        dialog_factories = {
            OperationKind.WRITE: WritePlanDialog,
            OperationKind.FOMOD: partial(FomodPlanDialog, take_review=take_review),
        }
    facade = OperationPlanFacade(
        runtime,
        context_factory,
        features,
        dialog_factory=dialog_factory,
        dialog_factories=dialog_factories,
        parent=parent,
        write_encodings=write_encodings,
        execution_result_reader=read_result,
        operation_tasks=operation_tasks,
        result_action=result_action,
        upload_launcher=open_file_upload if parent is None else partial(open_file_upload, parent=parent),
        download_launcher=(
            lambda context, **values: open_batch_download(context, runtime, **({"values": values} if values else {}))
        ),
    )
    return facade


def _fomod_plan(request: _FomodRequest) -> OperationPlanDraft:
    analyze = request.draft.options.analyze_only
    target = None if analyze else Path(request.draft.output_archive)
    exists = target is not None and target.exists()
    locale = request.draft.target_locale
    language = next((item.display_name for item in discover_language_profiles() if item.locale == locale), locale)
    archives = ["要翻译的 MOD"]
    if request.draft.old_archive:
        archives.append("以前的汉化包")
    if request.draft.old_original_archive:
        archives.append("以前的原版 MOD")
    inputs = (request.draft.new_archive, request.draft.old_archive or "", request.draft.old_original_archive or "")
    return OperationPlanDraft(
        request=request,
        target="预览翻译内容" if analyze else str(target),
        target_revision="not-requested" if analyze else "existing" if exists else "missing",
        input_fingerprint=hashlib.sha256("\0".join(inputs).encode()).hexdigest(),
        scope_summary=" + ".join(archives),
        mode_summary=f"预览 · {language}" if analyze else f"生成 {request.draft.output_format.upper()} · {language}",
        conflict_summary="不写入文件"
        if analyze
        else "覆盖已确认"
        if request.draft.overwrite_confirmed
        else "遇到同名文件时询问",
        backup_summary="无需备份" if analyze else "替换前先备份",
        estimated_impact=(("archives", len(archives)), ("files", int(not analyze))),
        editable_fields=()
        if analyze
        else (
            EditableFieldState("output_archive", "保存为", request.draft.output_archive, required=True),
            EditableFieldState(
                "overwrite_confirmed",
                "同名文件",
                "true" if request.draft.overwrite_confirmed else "false",
                control=EditableControl.BOOLEAN,
            ),
        ),
        overwrite_risk=exists,
        overwrite_confirmed=request.draft.overwrite_confirmed,
        backup_required=exists,
        backup_enabled=True,
        expected_side_effects=() if analyze else ("保存汉化包和文件清单",),
    )


def _fomod_engine_factory(rules, *, dictionary_base_dir=None, encoding_defaults):
    def build(spec, run_guard, commit_guard):
        from transbridge.config.llm import LLMConfig
        from transbridge.fomod.pipeline import FomodPipeline, _LegacyPluginPort, _LegacyXmlPort
        from transbridge.fomod.stages import default_stages

        pipeline = FomodPipeline(
            rules=rules,
            llm_config=LLMConfig.load_from_file() if spec.ai_enabled else None,
            dictionary_base_dir=dictionary_base_dir,
            source_locale=encoding_defaults().source_language,
        )
        return PipelineEngine(
            default_stages(
                rules=rules,
                plugin_port=_LegacyPluginPort(pipeline, None),
                xml_port=_LegacyXmlPort(pipeline),
            ),
            event_sink=run_guard,
            run_guard=run_guard,
            commit_guard=commit_guard,
        )

    return build


__all__ = ["OperationCompositionError", "build_operation_plan_facade"]
