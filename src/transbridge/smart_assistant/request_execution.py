# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Request admission adapter at the existing common tool/commit boundary."""

from __future__ import annotations

from dataclasses import dataclass, replace
import json
from uuid import uuid4

from transbridge.application.assistant_requests.admission import (
    activate_effect,
    bind_job,
    get_effect,
    prepare_effect,
    record_effect_outcome,
    validate_effect,
    validate_turn,
)
from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    EffectStatus,
    ExecutionDispatch,
    ItemKind,
    RequestError,
    digest,
)
from transbridge.application.assistant_requests.reducer import require_open
from transbridge.application.assistant_requests.resource_admission import ResourceAdmission
from transbridge.application.assistant_requests.step_execution import (
    StepReceiptWriter,
    finish_attempt,
    get_dispatch,
    start_attempt,
    start_step,
)
from transbridge.application.io.publish import CommitDecision

from .agent_edit_review import ApprovedEdits, edit_approval_id
from .request_protocol import CONTROL_TOOLS
from .request_scope import WORKBENCH_SCOPE_TOOLS, apply_captured_scope, execution_version, with_scope_change


@dataclass(frozen=True, slots=True)
class EffectHandle:
    effect_id: str
    tool_name: str
    execution: AssistantExecutionRef | None = None
    is_write: bool = False
    step_id: str = ""


class RequestExecutionGate:
    """Capture one program-issued admission; tool arguments cannot change its owner."""

    def __init__(self, service, context, admission, *, background: bool = False, dispatch_id: str = ""):
        self.service = service
        self.context = context
        self.admission = admission
        self.background = background
        self.approved_edits: ApprovedEdits | None = None
        self.dispatch_id = dispatch_id or uuid4().hex
        self._handles: dict[str, EffectHandle] = {}
        self._contexts: dict[str, object] = {}
        self._synthetic_dispatch = False
        self._prepared_step_specs: tuple[tuple[str, str], ...] = ()
        self._step_permissions: tuple[str, ...] = ()
        self._step_handles: dict[str, object] = {}
        with service.serialized(context):
            if not hasattr(service, "request_resources"):
                service.request_resources = ResourceAdmission()
            if not hasattr(service, "step_receipts"):
                service.step_receipts = StepReceiptWriter(service)
        self.resources = service.request_resources

    def current_request(self):
        requests = self.service.requests(self.service.state(self.context))
        request = next((r for r in requests if r.request_id == self.admission.request_id), None)
        if request is None:
            raise RequestError("REQUEST_TARGET_AMBIGUOUS", "request was removed from the original session")
        return request

    def for_dispatch(self):
        self._validate(self.current_request(), "propose_plan", require_allowed=False)
        gate = RequestExecutionGate(
            self.service, self.context, self.admission, background=True, dispatch_id=self.dispatch_id
        )
        gate.approved_edits = self.approved_edits
        return gate

    def _validate(self, request, tool_name: str, *, require_allowed: bool = True):
        if self.service.step_receipts.has_pending(self.context, request.request_id):
            raise RequestError("ADMISSION_PERSIST_FAILED", "a logical step receipt must be saved before new work")
        round_record = self.service.state(self.context).get("undo_rounds", {}).get(request.work_round_id)
        if round_record is not None and round_record["status"] != "recording":
            raise RequestError("UNDO_ROUND_CLOSED", "已撤销或正在撤销的轮次不能继续执行")
        router = getattr(self.service, "request_task_events", None)
        if router is not None and router.has_pending(self.context.session_id, request.request_id):
            raise RequestError("ADMISSION_PERSIST_FAILED", "a task result must be reconciled before starting new work")
        if self.background:
            require_open(request, self.admission.request_revision)
            if request.pause_reasons or request.lease_epoch != self.admission.request_lease_epoch:
                raise RequestError("REQUEST_PAUSED", "background dispatch permission has been revoked")
            if request.scope != self.admission.scope or request.session_id != self.context.session_id:
                raise RequestError("REQUEST_SCOPE_MISMATCH", "background dispatch scope changed")
            if require_allowed and tool_name not in self.admission.allowed_tools:
                raise RequestError("REQUEST_PROTOCOL_INVALID", "plan contains a tool outside its admitted set")
        elif require_allowed:
            validate_turn(request, self.admission, tool_name=tool_name, scheduler=self.service.scheduler)
        else:
            self.service.scheduler.validate(self.admission)
            require_open(request, self.admission.request_revision)

    @staticmethod
    def _validate_arguments(tool_name: str, args: dict) -> None:
        if tool_name in CONTROL_TOOLS:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "control calls cannot execute as business tools")
        if set(args) & {
            "assistant_execution_ref",
            "assistant_effect_id",
            "request_revision",
            "request_id",
            "owner_id",
            "work_round_id",
            "assistant_step_handle",
            "assistant_step_id",
            "step_id",
        }:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "model arguments cannot supply execution ownership")

    def before(self, tool_name: str, args: dict, execution_context) -> EffectHandle:
        from .tool_registry import ToolRegistry

        self._validate_arguments(tool_name, args)
        request = self.current_request()
        self._validate(request, tool_name)
        self._validate_scope(request, execution_context, tool_name)
        captured = getattr(execution_context, "request_context", None)
        if captured is not None:
            for field in ("owner_id", "session_id", "project_id", "variant_id"):
                if getattr(captured, field, None) != getattr(self.context, field, None):
                    raise RequestError("REQUEST_SCOPE_MISMATCH", "execution context differs from accepted input")
        spec = ToolRegistry.get(tool_name)
        if spec is None:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "tool is not registered")
        is_write = spec.permission != "read"
        if not is_write:
            return EffectHandle("", tool_name)
        items = self._write_items(request)
        effect_id = uuid4().hex
        execution = AssistantExecutionRef(
            request.request_id,
            request.revision,
            items,
            uuid4().hex,
            self.dispatch_id,
            self.admission.turn_id,
            request.session_id,
            work_round_id=request.work_round_id,
        )
        handle = EffectHandle(effect_id, tool_name, execution, is_write)
        if is_write:
            # Coarse project exclusion is deliberate until an adapter declares finer actual resources.
            resource = f"project:{self.context.project_id}" if self.context.project_id else "external-writes"
            if not self.resources.acquire(effect_id, ("assistant-writes", resource)):
                raise RequestError("RESOURCE_BUSY", "another request owns this write resource")
        try:

            def prepare(request):
                self._validate(request, tool_name)
                approval_id = edit_approval_id(request, items, tool_name, args, execution_context, self.approved_edits)
                # Background work carries a previously admitted plan lease, not a new foreground slot.
                scheduler = self.service.scheduler if not self.background else _DispatchLease(self)
                prepared = prepare_effect(
                    request,
                    self.admission,
                    execution,
                    effect_id=effect_id,
                    operation={"tool": tool_name, "arguments": args},
                    tool_name=tool_name,
                    scheduler=scheduler,
                    approval_id=approval_id,
                )
                return activate_effect(prepared, effect_id)

            from transbridge.application.assistant_requests.round_undo import register_in_state

            self.service.update_request(
                self.context,
                request.request_id,
                prepare,
                related_change=lambda state, _request: register_in_state(
                    state, self.context, execution, effect_id, tool_name
                ),
            )
        except Exception:
            self.resources.release(effect_id)
            raise
        self._handles[effect_id] = handle
        self._contexts[effect_id] = execution_context
        return handle

    def _write_items(self, request):
        if self.service.undo is None:
            raise RequestError("UNDO_STORAGE_UNAVAILABLE", "助手撤销服务未配置，操作未开始")
        if not request.work_round_id:
            raise RequestError("UNDO_ROUND_SOURCE_MISSING", "旧任务缺少工作轮次，请发送新的继续指令后再执行修改")
        items = tuple(
            i.item_id
            for i in request.items
            if i.item_id in self.admission.ready_item_ids and i.kind == ItemKind.EXECUTION
        )
        if not items:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "question-only turn cannot perform writes")
        if len(items) != 1:
            raise RequestError("REQUEST_TARGET_AMBIGUOUS", "execute one acceptance item at a time")
        return items

    def validate_proposal(self, steps: list[dict]) -> None:
        """Check the whole batch before review, including steps nested in a plan."""
        from transbridge.application.assistant_requests.operation_confirmation import operation_confirmation

        from .tool_registry import ToolRegistry

        if not steps:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "business step batch must not be empty")
        request = self.current_request()
        for step in steps:
            if step.get("tool") not in self.admission.allowed_tools or step.get("tool") in CONTROL_TOOLS | {
                "propose_plan"
            }:
                raise RequestError("REQUEST_PROTOCOL_INVALID", "control or unadmitted tool in business batch")
            name = step["tool"]
            self._validate_arguments(name, step.get("args", {}))
            self._validate(request, name)
            spec = ToolRegistry.get(name)
            operation_confirmation(name, step.get("args", {}), spec)
            if spec.permission != "read":
                self._write_items(request)

    def prepare_steps(self, steps: list[dict]) -> None:
        """Stage a batch; waiting for confirmation must not create a running dispatch."""
        self.validate_proposal(steps)
        self._prepared_step_specs = tuple((str(step["tool"]), digest(step.get("args", {}))) for step in steps)
        from .tool_registry import ToolRegistry

        self._step_permissions = tuple(
            spec.permission if (spec := ToolRegistry.get(step["tool"])) is not None else "unknown" for step in steps
        )
        self._synthetic_dispatch = False

    def _begin_steps(self) -> None:
        with self.service.serialized(self.context):
            self._begin_steps_locked()

    def _begin_steps_locked(self) -> None:
        if not self._prepared_step_specs or self._synthetic_dispatch:
            return
        self.dispatch_id = uuid4().hex
        specs = self._prepared_step_specs

        def add_dispatch(request):
            self._validate(request, "propose_plan", require_allowed=False)
            items = tuple(
                i.item_id
                for i in request.items
                if i.item_id in self.admission.ready_item_ids and i.kind == ItemKind.EXECUTION
            )
            execution = AssistantExecutionRef(
                request.request_id,
                request.revision,
                items,
                uuid4().hex,
                self.dispatch_id,
                self.admission.turn_id,
                request.session_id,
                work_round_id=request.work_round_id,
            )
            return replace(
                request,
                dispatches=(
                    *request.dispatches,
                    ExecutionDispatch(
                        self.dispatch_id, execution, "", "", step_specs=specs, step_permissions=self._step_permissions
                    ),
                ),
            )

        self.service.update_request(self.context, self.admission.request_id, add_dispatch)
        self._synthetic_dispatch = True

    def begin_step(self, tool_name: str, args: dict, *, retry_allowed=False):
        self._validate(self.current_request(), tool_name)
        self._begin_steps()
        if not self._synthetic_dispatch:
            return None
        started = []

        def start(request):
            self._validate(request, tool_name)
            updated, handle = start_step(
                request, self.dispatch_id, tool_name, digest(args), retry_allowed=retry_allowed
            )
            started.append(handle)
            return updated

        try:
            self.service.update_request(self.context, self.admission.request_id, start)
        except Exception:
            if started:
                # The save may have committed before reporting failure. No tool has run,
                # so retain an explicit failed receipt instead of abandoning a started step.
                self.service.step_receipts.save(
                    self.context, self.admission.request_id, started[0], "failed", "ADMISSION_PERSIST_FAILED"
                )
            raise
        self._step_handles[f"{started[0].dispatch_id}:{started[0].step_id}"] = started[0]
        return started[0]

    def attempt(self, handle, args, execution_context):
        def begin(request):
            self._validate(request, handle.tool_name)
            self._validate_scope(request, execution_context, handle.tool_name)
            if self._step_handles.get(f"{handle.dispatch_id}:{handle.step_id}") is not handle:
                raise RequestError("REQUEST_PROTOCOL_INVALID", "step handle was not issued by this gate")
            if handle.retry_allowed:
                from .tool_registry import ToolRegistry

                spec = ToolRegistry.get(handle.tool_name)
                if spec is None or spec.permission != "read" or spec.require_confirmation or spec.is_long_running:
                    raise RequestError("REQUEST_PROTOCOL_INVALID", "tool is no longer eligible for read-only retry")
            return start_attempt(request, handle, digest(args))

        saved = self.service.update_request(self.context, self.admission.request_id, begin)
        return sum(a.step_id == handle.step_id for a in get_dispatch(saved, handle).step_attempts)

    def attempt_finished(self, handle, attempt, result):
        self.service.update_request(
            self.context,
            self.admission.request_id,
            lambda request: finish_attempt(
                request, handle, attempt, "completed" if result.success else "failed", result.error_code or ""
            ),
        )

    def finish_step(self, handle, result):
        if handle is not None:
            self.service.step_receipts.save(
                self.context,
                self.admission.request_id,
                handle,
                "completed" if result.success else "cancelled" if result.error_category == "cancelled" else "failed",
                result.error_code or "",
            )

    def interrupt_steps(self):
        if self._synthetic_dispatch:
            with self.service.serialized(self.context):
                dispatch = next(d for d in self.current_request().dispatches if d.dispatch_id == self.dispatch_id)
                self.service.step_receipts.interrupt(self.context, self.admission.request_id, dispatch)

    def _validate_scope(self, request, execution_context, tool_name: str) -> None:
        from .tool_registry import ToolRegistry

        spec = ToolRegistry.get(tool_name)
        if spec is None:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "tool is not registered")
        ingress = self.service.state(self.context).get("ingress", ())
        apply_captured_scope(
            request,
            ingress,
            execution_context,
            require_selection=spec.request_scope == "selection",
            workbench=tool_name in WORKBENCH_SCOPE_TOOLS,
        )

    def change_workbench_filter(self, context, update):
        """Apply a view change and keep its scope across steps of the same admitted request."""
        return self._change_scope(context, update, "set_filters", "filter_state", "workbench_filter")

    def change_translation_scope(self, context, update):
        return self._change_scope(context, update, "set_scope", "translation_scope", "translation_scope")

    def _change_scope(self, context, update, tool, field, receipt):
        with self.service.serialized(self.context):
            request = self.current_request()
            self._validate(request, tool)
            self._validate_scope(request, context, tool)
            previous = getattr(context.app_context, field)
            state, unchanged = update()
            try:
                self.service.update_request(
                    self.context,
                    request.request_id,
                    lambda current: with_scope_change(current, context, receipt, state),
                )
            except Exception:
                setattr(context.app_context, field, previous)
                raise
            return state, unchanged

    def after(self, handle: EffectHandle, result) -> None:
        if not handle.effect_id:
            return
        effect = get_effect(self.current_request(), handle.effect_id)
        if effect.job_id:
            return  # Application TaskEventRouter owns asynchronous terminal delivery.
        success = bool(getattr(result, "success", False))
        partial = bool(getattr(result, "partial", False) or getattr(result, "truncated", False))
        receipt = json.dumps({"tool": handle.tool_name, "result": result.to_dict()}, ensure_ascii=False, sort_keys=True)
        status = EffectStatus.SUCCEEDED if success else EffectStatus.FAILED
        if getattr(result, "error_code", None) == "OUTCOME_UNKNOWN":
            status = EffectStatus.OUTCOME_UNKNOWN
        try:
            self.service.update_request(
                self.context,
                self.admission.request_id,
                lambda request: record_effect_outcome(
                    request,
                    handle.effect_id,
                    status=status,
                    receipt=receipt,
                    sequence=effect.last_sequence + 1,
                    item_complete=not partial and status != EffectStatus.OUTCOME_UNKNOWN,
                    satisfy_item=False,
                ),
            )
        finally:
            if status != EffectStatus.OUTCOME_UNKNOWN:
                self.resources.release(handle.effect_id)

    def failed(self, handle: EffectHandle, error: Exception) -> None:
        if not handle.effect_id:
            return
        effect = get_effect(self.current_request(), handle.effect_id)
        if effect.job_id:
            return
        self.service.update_request(
            self.context,
            self.admission.request_id,
            lambda request: record_effect_outcome(
                request,
                handle.effect_id,
                status=EffectStatus.OUTCOME_UNKNOWN,
                receipt=f"{type(error).__name__}: {error}",
                sequence=effect.last_sequence + 1,
            ),
        )
        # Unknown writes deliberately retain resource ownership until reconciliation.

    def metadata(self, effect_id: str = "") -> dict:
        values = {
            "assistant_request_id": self.admission.request_id,
            "assistant_request_revision": str(self.admission.request_revision),
            "assistant_dispatch_id": self.dispatch_id,
            "_assistant_gate": self,
        }
        if effect_id:
            effect = get_effect(self.current_request(), effect_id)
            values.update(
                assistant_effect_id=effect_id,
                assistant_execution_ref=json.dumps(effect.execution.to_dict(), sort_keys=True),
            )
        return values

    def bind_job(self, effect_id: str, job_id: str, run_id: str, *, runtime=None, owner=None) -> None:
        router = None
        if runtime is not None:
            from transbridge.application.assistant_requests.task_events import RequestTaskEventRouter

            # Establish durable-outcome delivery before saving a running dispatch.
            # A failed subscription must not leave work that can never reconcile.
            with self.service.serialized(self.context):
                if not hasattr(self.service, "request_task_events"):
                    self.service.request_task_events = RequestTaskEventRouter(self.service, runtime)
                router = self.service.request_task_events
        if effect_id:
            self.service.update_request(
                self.context,
                self.admission.request_id,
                lambda request: bind_job(request, effect_id, job_id=job_id, run_id=run_id),
            )
        else:

            def bind_dispatch(request):
                self._validate(request, "propose_plan", require_allowed=False)
                items = tuple(
                    i.item_id
                    for i in request.items
                    if i.item_id in self.admission.ready_item_ids and i.kind == ItemKind.EXECUTION
                )
                execution = AssistantExecutionRef(
                    request.request_id,
                    request.revision,
                    items,
                    uuid4().hex,
                    self.dispatch_id,
                    self.admission.turn_id,
                    request.session_id,
                    work_round_id=request.work_round_id,
                )
                dispatch = ExecutionDispatch(self.dispatch_id, execution, job_id, run_id)
                if any(d.dispatch_id == self.dispatch_id for d in request.dispatches):
                    raise RequestError("COMMAND_PAYLOAD_CONFLICT", "plan dispatch is already bound")
                return replace(request, dispatches=(*request.dispatches, dispatch))

            self.service.update_request(self.context, self.admission.request_id, bind_dispatch)
        if router is not None:
            router.bind(self, effect_id, job_id, run_id, owner)

    def validate_start(self, effect_id: str) -> None:
        if effect_id:
            self.service.update_request(
                self.context, self.admission.request_id, lambda request: activate_effect(request, effect_id)
            )
        else:
            self._validate(self.current_request(), "propose_plan", require_allowed=False)

    def commit(self, effect_id: str, mutation, *, runtime_commit=None) -> CommitDecision:
        """Compose request and existing runtime guard; never retry an executed mutation."""
        try:
            with self.service.serialized(self.context):
                validate_effect(self.current_request(), effect_id)
                if runtime_commit is not None:
                    decision = runtime_commit(mutation)
                else:
                    mutation()
                    decision = CommitDecision(True)
                if decision.accepted:
                    receipt = f"local-commit:{effect_id}:{uuid4().hex}"

                    def save_receipt(request):
                        context = self._contexts.get(effect_id)
                        version_json = request.execution_version_json
                        if context is not None:
                            version_json = execution_version(context, version_json)
                        return replace(
                            request,
                            execution_version_json=version_json,
                            effects=tuple(
                                replace(e, receipt=receipt) if e.effect_id == effect_id else e for e in request.effects
                            ),
                        )

                    self.service.update_request(self.context, self.admission.request_id, save_receipt)
                return decision
        except RequestError as error:
            return CommitDecision(False, error.code)


class _DispatchLease:
    """Validate a scoped plan lease after its foreground turn has been released."""

    def __init__(self, gate):
        self.gate = gate

    def validate(self, admission):
        if admission != self.gate.admission:
            raise RequestError("TURN_LEASE_STALE", "plan admission identity changed")
        self.gate._validate(self.gate.current_request(), "propose_plan", require_allowed=False)
