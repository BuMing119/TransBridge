# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Concrete production feature adapters for the operation-plan facade."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import partial
import hashlib
from pathlib import Path
from threading import RLock

from transbridge.application.contracts import RequestContext
from transbridge.application.fomod import (
    FomodTaskDraft,
    FomodTaskEntrypoint,
    FomodTaskPreflightService,
    PipelineEngine,
)
from transbridge.application.io.operation_write import (
    HydratedWritePreflightService,
    HydratedWriteWorkload as HydratedWriteWorkload,
)
from transbridge.application.tasks import OwnerRef, TaskRuntime
from transbridge.application.terminology_profiles import TerminologyProfileWriteProjectionSource
from transbridge.bootstrap.runtime import AppRuntime
from transbridge.config.language_profiles import discover_language_profiles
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
    cache_lock = RLock()
    facade = None
    profile_projection = None
    use_cases = getattr(runtime, "use_cases", None)
    names = () if use_cases is None else use_cases.names()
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

    def retain_result(run_id, result):
        with cache_lock:
            retained_results[run_id] = result
            while len(retained_results) > 100:
                retained_results.pop(next(iter(retained_results)))
        if facade is not None:
            facade.notify_result_ready(run_id)

    def fomod_checks(value: object) -> tuple[PreflightCheckState, ...]:
        if not isinstance(value, _FomodRequest):
            return (_blocked("FOMOD_REQUEST_INVALID", "FOMOD 请求无效"),)
        checked = fomod_preflights.preflight(value.draft)
        with cache_lock:
            fomod_cache[id(value)] = checked
            _trim_cache(fomod_cache)
        checks = [
            PreflightCheckState(code, "归档与输出位置", PreflightCheckStatus.BLOCKED, fomod_check_message(code))
            for code in checked.diagnostics
        ]
        if checked.ready:
            checks.append(PreflightCheckState("FOMOD_TYPED_PREFLIGHT", "归档与输出位置", PreflightCheckStatus.PASSED))
        checks.extend(
            PreflightCheckState(warning, "输出提示", PreflightCheckStatus.WARNING, warning)
            for warning in checked.warnings
        )
        return tuple(checks)

    def create_fomod(_context, _batch: bool, values):
        draft = values.get("draft")
        rules = values.get("rules")
        if not isinstance(draft, FomodTaskDraft) or rules is None:
            raise OperationCompositionError("FOMOD 构建选项不完整，请重新打开构建窗口。")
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

    def submit_fomod(draft, _preflight, owner: OwnerRef, tasks: TaskRuntime):
        request = _operation_request(draft, _FomodRequest)
        with cache_lock:
            checked = fomod_cache.pop(id(request), None)
        if checked is None or not checked.ready:
            raise OperationCompositionError("请重新检查输入归档和输出位置，再确认构建。")

        def on_report(report):
            retain_result(report.run_id, fomod_operation_result(report))

        entrypoint = FomodTaskEntrypoint(
            tasks,
            _fomod_engine_factory(
                request.rules,
                dictionary_base_dir=dictionary_base_dir,
                encoding_defaults=encoding_defaults,
            ),
        )
        try:
            return entrypoint.submit(checked, owner, on_report=on_report)
        except (OSError, ValueError) as exc:
            raise OperationCompositionError(
                "无法核对输入归档或输出文件，文件可能已变化。请重新检查文件，再确认构建。"
            ) from exc

    def read_result(ref, owner):
        snapshot = runtime.tasks.get(ref, owner)
        if snapshot.specification.job_type == "operation.fomod":
            with cache_lock:
                return retained_results.get(ref.run_id)
        return operation_tasks.result(ref, owner)

    features = (
        build_write_feature(context_factory, operation_tasks, write_preflights, text_encodings=write_encodings),
        OperationFeatureAdapter(
            OperationKind.FOMOD,
            FomodOperationMapper(fomod_checks),
            create_fomod,
            submit_fomod,
            edit_fomod,
            lambda _context, batch: not batch,
        ),
    )
    dialog_factories = None
    if dialog_factory is OperationPlanDialog:
        dialog_factories = {
            OperationKind.WRITE: WritePlanDialog,
            OperationKind.FOMOD: FomodPlanDialog,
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
        upload_launcher=open_file_upload if parent is None else partial(open_file_upload, parent=parent),
        download_launcher=(
            lambda context, **values: open_batch_download(context, runtime, **({"values": values} if values else {}))
        ),
    )
    return facade


def _fomod_plan(request: _FomodRequest) -> OperationPlanDraft:
    target = Path(request.draft.output_archive)
    locale = request.draft.target_locale
    language = next((item.display_name for item in discover_language_profiles() if item.locale == locale), locale)
    return OperationPlanDraft(
        request=request,
        target=str(target),
        target_revision="existing" if target.exists() else "missing",
        input_fingerprint=hashlib.sha256(request.draft.new_archive.encode()).hexdigest(),
        scope_summary="新版归档" + (" + 旧版归档" if request.draft.old_archive else ""),
        mode_summary=f"生成 {request.draft.output_format.upper()} · {language}",
        conflict_summary="覆盖已确认" if request.draft.overwrite_confirmed else "目标存在时停止",
        backup_summary="覆盖时创建校验备份",
        estimated_impact=(("archives", 1 + int(request.draft.old_archive is not None)), ("files", 1)),
        editable_fields=(
            EditableFieldState("output_archive", "输出归档", request.draft.output_archive, required=True),
            EditableFieldState(
                "overwrite_confirmed",
                "覆盖确认",
                "true" if request.draft.overwrite_confirmed else "false",
                control=EditableControl.BOOLEAN,
            ),
        ),
        overwrite_risk=target.exists(),
        overwrite_confirmed=request.draft.overwrite_confirmed,
        backup_required=target.exists(),
        backup_enabled=True,
        expected_side_effects=("生成经校验的 FOMOD 归档和发布清单",),
    )


def _fomod_engine_factory(rules, *, dictionary_base_dir=None, encoding_defaults=None):
    def build(spec, run_guard, commit_guard):
        del spec
        from transbridge.config.llm import LLMConfig
        from transbridge.fomod.pipeline import FomodPipeline, _LegacyPluginPort, _LegacyXmlPort
        from transbridge.fomod.stages import default_stages

        source_locale = None
        if encoding_defaults is not None:
            try:
                source_locale = encoding_defaults.load().source_language
            except (OSError, RuntimeError, ValueError):
                source_locale = None
        pipeline = FomodPipeline(
            rules=rules,
            llm_config=LLMConfig.load_from_file(),
            dictionary_base_dir=dictionary_base_dir,
            source_locale=source_locale,
        )
        return PipelineEngine(
            default_stages(
                rules=rules,
                plugin_port=_LegacyPluginPort(pipeline, None),
                xml_port=_LegacyXmlPort(pipeline),
            ),
            run_guard=run_guard,
            commit_guard=commit_guard,
        )

    return build


__all__ = ["OperationCompositionError", "build_operation_plan_facade"]
