# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Production composition facade for all destructive operation plans.

The facade is the one public UI port wired into ``MainWindow``.  Feature
adapters retain their application request and use-case ownership; this module
only composes the shared plan/preflight/confirmation presentation with the
process ``TaskRuntime`` identity.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
import json
from threading import RLock
from typing import Protocol

from transbridge.application.contracts import JobRef, OperationResult, RequestContext
from transbridge.application.tasks import OwnerRef, TaskRuntime
from transbridge.bootstrap.runtime import AppRuntime
from transbridge.ui.presentation.task_projection import TaskProjectionBinding
from transbridge.ui.source_input_state import SourceInputScope, ensure_source_input

from .coordinator import OperationPlanCoordinator
from .plan_dialog import OperationPlanDialog
from .plan_presenter import OperationPlanMapper, OperationPlanPresenter
from .plan_view import OperationKind
from .preflight_view import OperationPreflightResult


class OperationPlanFeature(Protocol):
    """Feature-owned bridge behind the common operation presentation."""

    kind: OperationKind
    mapper: OperationPlanMapper

    def supports(self, context: object, batch: bool) -> bool: ...

    def create_draft(self, context: object, batch: bool, values: dict[str, object]) -> object: ...

    def edit_draft(self, draft: object, fields: tuple[tuple[str, str], ...]) -> object: ...

    def discard_draft(self, draft: object) -> None: ...

    def submit(
        self,
        draft: object,
        preflight: OperationPreflightResult,
        owner: OwnerRef,
        runtime: TaskRuntime,
    ) -> object: ...


@dataclass(frozen=True, slots=True)
class OperationFeatureAdapter:
    """Concrete adapter for an existing application use case.

    ``submit_task`` must submit to the supplied ``TaskRuntime`` (or an
    entrypoint already constructed from that exact runtime).  It must never
    perform the operation synchronously on the GUI thread.
    """

    kind: OperationKind
    mapper: OperationPlanMapper
    draft_factory: Callable[[object, bool, dict[str, object]], object]
    task_submitter: Callable[[object, OperationPreflightResult, OwnerRef, TaskRuntime], object]
    draft_editor: Callable[[object, tuple[tuple[str, str], ...]], object] = lambda draft, _fields: draft
    capability: Callable[[object, bool], bool] = lambda _context, _batch: True
    draft_discarder: Callable[[object], None] = lambda _draft: None

    def __post_init__(self) -> None:
        if self.mapper.kind is not self.kind:
            raise ValueError("operation feature mapper kind does not match its feature kind")

    def create_draft(self, context: object, batch: bool, values: dict[str, object]) -> object:
        return self.draft_factory(context, batch, values)

    def supports(self, context: object, batch: bool) -> bool:
        return bool(self.capability(context, batch))

    def edit_draft(self, draft: object, fields: tuple[tuple[str, str], ...]) -> object:
        return self.draft_editor(draft, fields)

    def discard_draft(self, draft: object) -> None:
        self.draft_discarder(draft)

    def submit(
        self,
        draft: object,
        preflight: OperationPreflightResult,
        owner: OwnerRef,
        runtime: TaskRuntime,
    ) -> object:
        return self.task_submitter(draft, preflight, owner, runtime)


RuntimeContextFactory = Callable[[object], RequestContext]


class OperationPlanFacade:
    """Real upload/download/write/FOMOD intent facade.

    Upload and download always use their feature launchers. Write and FOMOD
    use shared preflight and request-bound confirmation.
    """

    def __init__(
        self,
        runtime: AppRuntime,
        runtime_context: RuntimeContextFactory,
        features: tuple[OperationPlanFeature, ...],
        *,
        upload_launcher: Callable,
        download_launcher: Callable,
        dialog_factory=OperationPlanDialog,
        dialog_factories: Mapping[OperationKind, Callable[[object, object, object | None], object]] | None = None,
        execution_result_reader: Callable[[JobRef, OwnerRef], OperationResult | None] | None = None,
        operation_tasks=None,
        result_action=None,
        parent=None,
        write_encodings=None,
    ) -> None:
        self._runtime = runtime
        self._runtime_context = runtime_context
        self._execution_result_reader = execution_result_reader
        self._operation_tasks = operation_tasks
        self._result_action = result_action
        self._retry_windows = {}
        self._dialog_parent = parent
        self._write_encodings = write_encodings
        self._upload_launcher = upload_launcher
        self._upload_windows = {}
        self._download_launcher = download_launcher
        self._download_windows = {}
        self._pending_results: dict[str, Callable[[], None]] = {}
        self._features = {feature.kind: feature for feature in features}
        if not callable(upload_launcher) or not callable(download_launcher):
            raise TypeError("upload and download launchers are required")
        required = frozenset((OperationKind.WRITE, OperationKind.FOMOD))
        registered = frozenset(self._features)
        if registered != required or len(features) != len(required):
            missing = ", ".join(sorted(item.value for item in required - registered)) or "none"
            extra = ", ".join(sorted(item.value for item in registered - required)) or "none"
            raise ValueError(f"operation facade requires one adapter per kind (missing={missing}; extra={extra})")
        self._owners: dict[str, OwnerRef] = {}
        self._owner_order: list[str] = []
        self._lock = RLock()
        presenter = OperationPlanPresenter(tuple(feature.mapper for feature in features), self)
        self._coordinator = OperationPlanCoordinator(
            presenter,
            {kind: feature.create_draft for kind, feature in self._features.items()},
            owner_id=self._bind_owner,
            edit_factories={kind: feature.edit_draft for kind, feature in self._features.items()},
            discard_factories={kind: feature.discard_draft for kind, feature in self._features.items()},
            dialog_factory=dialog_factory,
            dialog_factories=dialog_factories,
            execution_observer=self._observe_execution,
            parent=parent,
        )

    @property
    def tasks(self) -> TaskRuntime:
        """Expose the exact process runtime used by every feature adapter."""
        return self._runtime.tasks

    @property
    def active_plan_count(self) -> int:
        return self._coordinator.active_window_count + len(self._upload_windows) + len(self._download_windows)

    def begin_upload(self, context, *, batch: bool | None = False, **values):
        """Open the source selector for the GUI, or a caller's explicit fixed scope."""
        owner = getattr(context, "context", context)
        keys = tuple(getattr(context, "slots", {})) if batch else (getattr(context, "active_key", None),)
        scope = SourceInputScope(owner, keys) if hasattr(context, "slots") else context
        if not ensure_source_input(
            owner,
            "originals",
            source_keys=tuple(getattr(scope, "slots", {})),
            resume=lambda: self.begin_upload(scope, batch=batch, **values),
        ):
            return None
        window = self._upload_launcher(owner if batch is None else scope, batch=batch, **values)
        if window is not None:
            key = id(window)
            self._upload_windows[key] = window
            window.destroyed.connect(lambda: self._upload_windows.pop(key, None))
        return window

    def begin_download(self, context, *, batch: bool = False, **values):
        window = self._download_launcher(context, **values)
        if window is not None:
            key = id(window)
            self._download_windows[key] = window
            window.destroyed.connect(lambda: self._download_windows.pop(key, None))
        return window

    def begin_write(self, context, *, batch: bool = False, **values):
        from transbridge.application.io.json_export import JSON_EXPORT_FORMATS
        from transbridge.ui.coordinators.write_input_coordinator import requires_write_inputs

        owner = getattr(context, "context", context)
        slots = getattr(context, "slots", {})
        keys = tuple(slots) if batch else tuple(key for key, slot in slots.items() if slot is context.active_slot)
        scope = SourceInputScope(owner, keys) if hasattr(context, "slots") else context
        if isinstance(context, SourceInputScope):
            scope = replace(context, source_keys=keys)
        if isinstance(scope, SourceInputScope) and scope.text_encodings is None and self._write_encodings is not None:
            scope = replace(scope, text_encodings=self._write_encodings(self._runtime_context(scope)))
        output_format = values.get("output_format")
        if output_format in JSON_EXPORT_FORMATS:
            return self._coordinator.begin_write(scope, batch=batch, **values)
        if isinstance(scope, SourceInputScope) and requires_write_inputs(scope, output_format):
            coordinator = getattr(owner, "source_input_coordinator", None)
            if coordinator is not None:
                if output_format is None:
                    return self._coordinator.begin_write(
                        scope, batch=batch, prepare_inputs=self._prepare_export_inputs(scope, coordinator), **values
                    )
                coordinator.select_write_inputs(
                    scope,
                    lambda ready: self._coordinator.begin_write(ready, batch=batch, **values),
                    output_format=output_format,
                    select_plugins=batch or not str(values.get("plugin_path") or "").strip(),
                    parent=self._dialog_parent,
                )
            return None
        destination = values.get("output_directory") if batch else values.get("target_path")
        operation_label = "本次批量写回" if batch else "本次写回"
        operation_label += f" → {destination}" if destination else " · 下一步选择输出位置"
        if not ensure_source_input(
            owner,
            "template",
            source_keys=tuple(scope.slots) if batch else keys,
            resume=lambda: self.begin_write(scope, batch=batch, **values),
            on_scope_ready=lambda selected: self.begin_write(
                replace(scope, source_keys=selected), batch=batch, **values
            ),
            allow_partial=batch,
            operation_label=operation_label,
        ):
            return None
        return self._coordinator.begin_write(scope, batch=batch, **values)

    @staticmethod
    def _prepare_export_inputs(scope, coordinator):
        from transbridge.application.io.json_export import JSON_EXPORT_FORMATS
        from transbridge.ui.coordinators.write_input_coordinator import requires_write_inputs

        owner = scope.context
        identity = owner.active_version_identity, owner.project_revision, owner.variant_revision
        prepared = None

        def prepare(fields, ready, unavailable, is_current, *, parent=None):
            nonlocal prepared
            previous, prepared = prepared, None
            if (owner.active_version_identity, owner.project_revision, owner.variant_revision) != identity:
                unavailable("工程版本已变化，请重新发起导出。")
                return
            output_format = fields.get("output_format")
            if output_format in JSON_EXPORT_FORMATS or not requires_write_inputs(scope, output_format):
                ready(None)
                return
            plugin_path = fields.get("plugin_path", "").strip()
            overwrite = fields.get("overwrite_confirmed") == "true"
            inputs = (
                output_format,
                plugin_path,
                fields.get("destination_mode"),
                fields.get("target_path"),
                fields.get("output_directory"),
                fields.get("scheme_directory"),
            )
            if overwrite and previous is not None and previous[0] == inputs:
                ready(previous[1])
                return

            def bound(ready_scope):
                nonlocal prepared
                if not overwrite:
                    prepared = inputs, ready_scope
                ready(ready_scope)

            coordinator.select_write_inputs(
                scope,
                bound,
                output_format=output_format,
                select_plugins=not plugin_path,
                on_unavailable=unavailable,
                is_current=is_current,
                parent=parent,
            )

        return prepare

    def begin_fomod(self, context, *, batch: bool = False, parent=None, **values):
        return self._coordinator.begin_fomod(context, batch=batch, parent=parent, **values)

    def supports(self, kind: OperationKind | str, context: object, *, batch: bool = False) -> bool:
        """Return whether this facade can preserve parity for the requested scope."""
        if OperationKind(kind) is OperationKind.UPLOAD:
            return True
        if OperationKind(kind) is OperationKind.DOWNLOAD:
            return True
        feature = self._features.get(OperationKind(kind))
        return feature is not None and feature.supports(context, batch)

    def read_task_result(self, ref: JobRef, actor: OwnerRef) -> OperationResult | None:
        """Read a retained receipt after its execution window has closed."""
        self._runtime.tasks.get(ref, actor)
        if self._execution_result_reader is None:
            return None
        return self._execution_result_reader(ref, actor)

    def can_retry_write(self, ref: JobRef, actor: OwnerRef) -> bool:
        if self._operation_tasks is None or ref.run_id in self._retry_windows:
            return False
        state = self._operation_tasks.result_state(ref, actor)
        return state is not None and state.kind is OperationKind.WRITE and state.retry_failed_enabled

    def result_action(self, ref: JobRef, actor: OwnerRef):
        if self._result_action is not None:
            return self._result_action(ref, actor)
        return None

    def retry_write(self, ref: JobRef, actor: OwnerRef):
        if not self.can_retry_write(ref, actor):
            return None
        draft = self._operation_tasks.prepare_failed_subset(ref, actor)
        scope = replace(draft.write_scope, previous=ref)
        dialog = self._coordinator.begin_retry(scope.context, replace(draft, write_scope=scope))
        self._retry_windows[ref.run_id] = dialog

        def release(*_args):
            if self._retry_windows.get(ref.run_id) is dialog:
                self._retry_windows.pop(ref.run_id, None)

        dialog.finished.connect(release)
        dialog.destroyed.connect(release)
        dialog.start_retry()
        return dialog

    def submit(
        self,
        kind: OperationKind,
        draft: object,
        preflight: OperationPreflightResult,
        owner_id: str,
    ) -> object:
        feature = self._features[OperationKind(kind)]
        with self._lock:
            owner = self._owners.get(owner_id)
        if owner is None:
            raise PermissionError("operation owner scope expired before task submission")
        return feature.submit(draft, preflight, owner, self._runtime.tasks)

    def _bind_owner(self, ui_context: object) -> str:
        context = self._runtime_context(ui_context)
        owner = OwnerRef(
            owner_id=context.owner_id,
            entrypoint="gui.operation-plan",
            project_id=context.project_id,
            variant_id=context.variant_id,
            session_id=context.session_id,
            permissions=context.permissions,
        )
        scope_key = json.dumps(
            (
                owner.owner_id,
                owner.entrypoint,
                owner.project_id,
                owner.variant_id,
                owner.session_id,
                tuple(sorted(owner.permissions)),
            ),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        with self._lock:
            self._owners[scope_key] = owner
            if scope_key in self._owner_order:
                self._owner_order.remove(scope_key)
            self._owner_order.append(scope_key)
            while len(self._owner_order) > 100:
                expired = self._owner_order.pop(0)
                self._owners.pop(expired, None)
        return scope_key

    def notify_result_ready(self, run_id: str) -> None:
        """Deliver a finalized receipt after a final mutation has won cancellation."""
        with self._lock:
            refresh = self._pending_results.pop(run_id, None)
        if refresh is not None:
            refresh()

    def _observe_execution(self, ref, owner_id: str, dialog) -> None:
        with self._lock:
            owner = self._owners[owner_id]
        if hasattr(dialog, "bind_write_actions"):
            dialog.bind_write_actions(self, ref, owner)
        run_id = ref.run_id or ref.job_id
        metadata = dict(self._runtime.tasks.get(ref, owner).specification.metadata)
        await_receipt = metadata.get("await_result_receipt") == "true"
        closed = False

        def on_change(activity) -> None:
            with self._lock:
                if closed or activity.run_id != run_id:
                    return
                result_signal = getattr(dialog, "execution_result_changed", None)
                if result_signal is not None:
                    result = None
                    if activity.is_terminal and self._execution_result_reader is not None:
                        result = self._execution_result_reader(ref, owner)
                        if await_receipt and result is None:
                            self._pending_results[run_id] = lambda: on_change(activity)
                            return
                    self._pending_results.pop(run_id, None)
                    result_signal.emit(activity, result)
                else:
                    dialog.execution_changed.emit(activity)

        binding = TaskProjectionBinding(self._runtime.tasks, owner, on_change)

        def close_binding(*_args):
            nonlocal closed
            with self._lock:
                closed = True
                self._pending_results.pop(run_id, None)
            binding.close()

        dialog.execution_finished.connect(close_binding)
        dialog.finished.connect(close_binding)
        dialog.destroyed.connect(close_binding)
        binding.start()


__all__ = [
    "OperationFeatureAdapter",
    "OperationPlanFacade",
    "OperationPlanFeature",
    "RuntimeContextFactory",
]
