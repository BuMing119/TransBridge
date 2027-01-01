# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt-free orchestration and projection for the terminology workbench."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import logging
from threading import RLock
from typing import Any, Protocol

from transbridge.application.contracts import JobRef, OperationOutcome, RequestContext
from transbridge.application.tasks import OwnerRef, TaskRuntime
from transbridge.application.terminology import BuildResult, PageRequest, TerminologyQueryPort
from transbridge.application.terminology.browse_queries import TerminologyBrowsePort
from transbridge.application.terminology.conflict_queries import ConflictQuery
from transbridge.application.terminology.conflict_review import TerminologyConflictDetails, TerminologyReviewCounts
from transbridge.application.terminology.conflicts import ConflictResolutionOperation
from transbridge.application.terminology.decisions import DecisionOperation
from transbridge.application.terminology.input_capture import BuildInputSnapshot, TerminologyBuildInputPort
from transbridge.application.terminology.models import DraftRef, TerminologyDraft
from transbridge.application.terminology.publication_review import TerminologyPublishPreview
from transbridge.application.terminology.query_control import QueryCancelled

from .build_projection import project_build
from .preflight_presentation import preflight_failed, preflight_ready
from .task_adapter import TerminologyTaskAdapter, TerminologyTaskViewState
from .term_editing import TermEditingCommands
from .view_models import (
    TerminologyNotice,
    TerminologyPreflightViewState,
    business_diagnostic,
    phase_label,
)

logger = logging.getLogger(__name__)


class TerminologyCommandPort(Protocol):
    """Narrow UI command boundary; application owns request construction."""

    def start_build(self, snapshot: BuildInputSnapshot, context: RequestContext) -> JobRef: ...

    def publish(self, context: RequestContext) -> JobRef: ...

    def preview_publish(self, context: RequestContext, config=None) -> TerminologyPublishPreview: ...

    def publish_preview(self, preview: TerminologyPublishPreview, context: RequestContext) -> JobRef: ...

    def active_draft(self, context: RequestContext) -> TerminologyDraft | None: ...

    def prepare_draft(self, context: RequestContext, *, config=None) -> TerminologyDraft | None: ...

    def edit_term(self, term_id: str, context: RequestContext, **values) -> TerminologyDraft: ...

    def batch_terms(
        self, term_ids: tuple[str, ...], operation: str, context: RequestContext, **values
    ) -> TerminologyDraft: ...

    def discard_draft(self, expected_ref: DraftRef, context: RequestContext) -> None: ...

    def clear_extraction_cache(self, context: RequestContext) -> int: ...

    def review_counts(self, context: RequestContext) -> TerminologyReviewCounts: ...

    def conflict_details(
        self, conflict, context: RequestContext, *, cancellation=None
    ) -> TerminologyConflictDetails: ...

    def resolve_review(self, details: TerminologyConflictDetails, operation, context: RequestContext, **values): ...

    def undo_review(
        self, details_before: TerminologyConflictDetails, expected_ref: DraftRef, context: RequestContext
    ): ...

    def task_failure(self, run_id: str, context: RequestContext) -> str | None: ...

    def task_result(self, run_id: str, context: RequestContext): ...

    def render_report(self, context: RequestContext, *, config=None) -> JobRef: ...

    def render_changelog(self, context: RequestContext, *, config=None) -> JobRef: ...

    def apply_decision(self, operation: DecisionOperation, context: RequestContext, **values): ...

    def resolve_conflict(self, conflict, operation: ConflictResolutionOperation, context: RequestContext, **values): ...

    def compare(self, version_ref, context: RequestContext, *, config=None) -> JobRef: ...

    def restore(self, version_ref, context: RequestContext) -> JobRef: ...

    def latest_build_result(self, project_id: str, variant_id: str) -> BuildResult | None: ...


class TerminologyPreflightError(RuntimeError):
    """Retain the failed capture projection when a build cannot be submitted."""

    def __init__(self, state: TerminologyPreflightViewState) -> None:
        super().__init__(state.message)
        self.state = state
        self.code = state.diagnostic_code or "TERMINOLOGY_PREFLIGHT_FAILED"


@dataclass(frozen=True, slots=True)
class TerminologyUiServices:
    build_inputs: TerminologyBuildInputPort | None = None
    queries: TerminologyQueryPort | None = None
    commands: TerminologyCommandPort | None = None
    runtime: TaskRuntime | None = None
    sync: object | None = None
    browsing: TerminologyBrowsePort | None = None

    @classmethod
    def from_runtime(cls, runtime: object, context: RequestContext | None = None) -> TerminologyUiServices:
        use_cases = getattr(runtime, "use_cases", None)
        names = set(use_cases.names()) if use_cases is not None else set()

        def optional(*candidates: str) -> object | None:
            for name in candidates:
                if name in names:
                    return use_cases.resolve(name)
            return None

        supplied = optional("terminology_ui_services")
        if isinstance(supplied, cls):
            return supplied
        factory = optional("terminology_ui_services_factory")
        services_for = getattr(factory, "services_for", None)
        if context is not None and callable(services_for):
            supplied = services_for(context)
            if not isinstance(supplied, cls):
                raise TypeError("terminology UI services factory returned an invalid bundle")
            return supplied
        return cls(
            build_inputs=optional("terminology_build_input", "terminology_build_inputs"),  # type: ignore[arg-type]
            queries=optional("terminology_queries", "terminology_query"),  # type: ignore[arg-type]
            commands=optional("terminology_ui_commands", "terminology_commands"),  # type: ignore[arg-type]
            runtime=getattr(runtime, "tasks", None),
            browsing=optional("terminology_browsing"),  # type: ignore[arg-type]
        )


class TerminologyPresenter:
    """Expose application use cases in user task language without business recomputation."""

    def __init__(self, services: TerminologyUiServices, context: RequestContext) -> None:
        self.services = services
        self.context = context
        self._snapshot: BuildInputSnapshot | None = None
        self._build_config: dict[str, Any] = {}
        self._build_config_revision = 0
        self._build_config_lock = RLock()
        self._task_adapter: TerminologyTaskAdapter | None = None
        self._closed = False
        self.term_editing = TermEditingCommands(self._short_command, context, lambda: deepcopy(self._build_config))

    @property
    def snapshot(self) -> BuildInputSnapshot | None:
        return self._snapshot

    @property
    def closed(self) -> bool:
        return self._closed

    def preflight(
        self, *, config: dict[str, Any] | None = None, config_revision: int | None = None
    ) -> TerminologyPreflightViewState:
        state, _snapshot = self._capture_preflight(config=config, config_revision=config_revision)
        return state

    def configure_build(self, config: dict[str, Any]) -> int:
        """Record UI choices before scheduling I/O; older captures cannot restore them."""
        self._require_open()
        with self._build_config_lock:
            self._build_config.update(deepcopy(config))
            self._build_config_revision += 1
            self._snapshot = None
            return self._build_config_revision

    def set_source_scope(self, source_ids) -> None:
        """Keep the explicitly repaired operation scope through build and publication."""
        self.configure_build({"source_ids": list(source_ids)})

    def _capture_preflight(
        self, *, config: dict[str, Any] | None = None, config_revision: int | None = None
    ) -> tuple[TerminologyPreflightViewState, BuildInputSnapshot | None]:
        self._require_open()
        if config is not None:
            config_revision = self.configure_build(config)
        with self._build_config_lock:
            revision = self._build_config_revision if config_revision is None else config_revision
            if revision != self._build_config_revision:
                raise QueryCancelled("术语提取设置已变化，已丢弃旧检查。")
            captured_config = deepcopy(self._build_config)
            self._snapshot = None
        if self.services.build_inputs is None:
            logger.warning("Terminology build inputs unavailable")
            return preflight_failed(self.context, message="当前无法从工程来源提取术语。"), None
        result = self.services.build_inputs.capture_build_input(self.context, config=captured_config)
        with self._build_config_lock:
            if revision != self._build_config_revision or self._closed:
                raise QueryCancelled("术语提取设置已变化，已丢弃旧检查。")
            if result.outcome is OperationOutcome.COMPLETED:
                self._snapshot = result.value
        if result.outcome is not OperationOutcome.COMPLETED or result.value is None:
            diagnostic = result.diagnostics[0] if result.diagnostics else None
            return preflight_failed(self.context, diagnostic), None
        snapshot = result.value
        return preflight_ready(snapshot, self.context), snapshot

    def start_build(self, *, config: dict[str, Any] | None = None, config_revision: int | None = None) -> JobRef:
        state, snapshot = self._capture_preflight(config=config, config_revision=config_revision)
        if not state.ready:
            raise TerminologyPreflightError(state)
        assert snapshot is not None
        return self._command("start_build", snapshot, self.context)

    def publish(self) -> JobRef:
        if callable(getattr(self._commands(), "preview_publish", None)):
            return self.publish_preview(self.preview_publish())
        return self._command("publish", self.context)

    def preview_publish(self):
        return self._short_command("preview_publish", self.context, config=deepcopy(self._build_config))

    def publish_preview(self, preview) -> JobRef:
        return self._command("publish_preview", preview, self.context)

    def active_draft(self):
        return self._short_command("active_draft", self.context)

    def review_counts(self):
        return self._short_command("review_counts", self.context)

    def discard_draft(self, expected_ref) -> None:
        self._short_command("discard_draft", expected_ref, self.context)

    def clear_extraction_cache(self) -> int:
        return self._short_command("clear_extraction_cache", self.context)

    def conflict_details(self, conflict, *, cancellation=None):
        if cancellation is None:
            return self._short_command("conflict_details", conflict, self.context)
        return self._short_command("conflict_details", conflict, self.context, cancellation=cancellation)

    def undo_review(self, details, expected_ref):
        return self._short_command("undo_review", details, expected_ref, self.context)

    def resolve_review(self, details, operation, *, translation=None, plugin_id=None):
        return self._short_command(
            "resolve_review", details, operation, self.context, translation=translation, plugin_id=plugin_id
        )

    def task_failure(self, run_id: str) -> str | None:
        return self._short_command("task_failure", run_id, self.context)

    def task_result(self, run_id: str):
        return self._short_command("task_result", run_id, self.context)

    def render_report(self) -> JobRef:
        if self._build_config:
            return self._command("render_report", self.context, config=deepcopy(self._build_config))
        return self._command("render_report", self.context)

    def render_changelog(self) -> JobRef:
        if self._build_config:
            return self._command("render_changelog", self.context, config=deepcopy(self._build_config))
        return self._command("render_changelog", self.context)

    def retry_changelog(self) -> JobRef:
        commands = self._commands()
        method = getattr(commands, "retry_changelog", None)
        if callable(method):
            if self._build_config:
                return method(self.context, config=deepcopy(self._build_config))
            return method(self.context)
        return self.render_changelog()

    def add_term(self, original: str, translation: str, *, notes: str = "", scope=None, variants=()):
        return self.term_editing.add_term(original, translation, scope=scope, variants=variants, notes=notes)

    def change_translation(self, term_id: str, translation: str):
        return self.term_editing.change_translation(term_id, translation)

    def set_suppressed(self, term_id: str, *, suppressed: bool):
        return self.term_editing.set_suppressed(term_id, suppressed=suppressed)

    def resolve_conflict(
        self,
        conflict,
        operation: ConflictResolutionOperation,
        *,
        translation: str | None = None,
        plugin_id: str | None = None,
    ):
        return self._short_command(
            "resolve_conflict",
            conflict,
            operation,
            self.context,
            translation=translation,
            plugin_id=plugin_id,
        )

    def compare(self, version_ref) -> JobRef:
        if self._build_config:
            return self._command("compare", version_ref, self.context, config=deepcopy(self._build_config))
        return self._command("compare", version_ref, self.context)

    def restore(self, version_ref) -> JobRef:
        if self._build_config:
            return self._command("restore", version_ref, self.context, config=deepcopy(self._build_config))
        return self._command("restore", version_ref, self.context)

    def bind_tasks(self, on_change) -> TerminologyTaskAdapter | None:
        self._require_open()
        if self.services.runtime is None or self.context.project_id is None or self.context.variant_id is None:
            return None
        if self._task_adapter is not None:
            self._task_adapter.close()
        metadata = dict(self.context.metadata)
        owner = OwnerRef(
            self.context.owner_id,
            metadata.get("entrypoint", "gui"),
            project_id=self.context.project_id,
            variant_id=self.context.variant_id,
            permissions=self.context.permissions,
        )
        self._task_adapter = TerminologyTaskAdapter(self.services.runtime, owner, on_change)
        self._task_adapter.start()
        return self._task_adapter

    def cancel_task(self, ref: JobRef) -> bool:
        return self._task_adapter is not None and self._task_adapter.cancel(ref)

    project_build = staticmethod(project_build)

    @staticmethod
    def project_task(state: TerminologyTaskViewState) -> tuple[str, str]:
        total = f"{state.completed}/{state.total}" if state.total else str(state.completed)
        current = f" · {state.current_object}" if state.current_object else ""
        return state.message, f"{phase_label(state.phase)} · {total}{current}"

    @staticmethod
    def notice(code: str, message: str = "") -> TerminologyNotice:
        return business_diagnostic(code, message)

    def page_loader(self, name: str):
        if name in {"list_effective_terms", "list_browsable_draft_terms"}:
            if self.services.browsing is None:
                raise RuntimeError("当前无法读取术语列表。")
            method = getattr(self.services.browsing, name)
            return lambda query, request=PageRequest(): method(query, request)
        queries = self.services.queries
        if queries is None:
            raise RuntimeError("当前无法读取这页术语记录。")
        method = getattr(queries, name)
        if name == "list_versions":
            return lambda ref, request=PageRequest(): method(ref[0], ref[1], request)
        if name == "list_conflicts":
            method = getattr(queries, "list_review_conflicts", method)
            return lambda ref, request=PageRequest(): (
                method(ref.build_ref, request, filters=ref.filters)
                if isinstance(ref, ConflictQuery)
                else method(ref, request)
            )
        return lambda ref, request=PageRequest(): method(ref, request)

    def close(self) -> None:
        if self._closed:
            return
        with self._build_config_lock:
            self._closed = True
            self._snapshot = None
        if self._task_adapter is not None:
            self._task_adapter.close()
            self._task_adapter = None

    def _commands(self) -> TerminologyCommandPort:
        self._require_open()
        if self.services.commands is None:
            raise RuntimeError("当前无法执行这项术语操作。")
        return self.services.commands

    def _command(self, name: str, *args: object, **kwargs: object) -> JobRef:
        result = self._short_command(name, *args, **kwargs)
        if hasattr(result, "ref"):
            result = result.ref
        if not isinstance(result, JobRef):
            logger.error("Unexpected result from terminology command %s: %s", name, type(result).__name__)
            raise TypeError("无法确认术语任务是否已开始，请先查看任务中心。")
        return result

    def _short_command(self, name: str, *args: object, **kwargs: object):
        method = getattr(self._commands(), name, None)
        if not callable(method):
            logger.error("Terminology command unavailable: %s", name)
            raise RuntimeError("当前无法执行这项术语操作。")
        return method(*args, **kwargs)

    def _require_open(self) -> None:
        if self._closed:
            raise RuntimeError("terminology presenter is closed")


__all__ = ["TerminologyCommandPort", "TerminologyPreflightError", "TerminologyPresenter", "TerminologyUiServices"]
