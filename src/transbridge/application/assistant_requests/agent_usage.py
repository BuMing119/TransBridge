# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Durable per-attempt charges shared by every delegation of one request."""

from transbridge.application.assistant_agents.budget import AgentLimits
from transbridge.application.assistant_agents.models import AgentRun
from transbridge.application.contracts import RequestContext

from .models import ExecutionDispatch, ItemStatus, RequestError, UserRequest
from .reducer import require_open
from .service import RequestService

PARENT_TOKEN_LIMIT = 120_000


def _owner(
    service: RequestService, context: RequestContext, state: dict, run: AgentRun
) -> tuple[UserRequest, ExecutionDispatch]:
    """Locate the original dispatch even when only a late settlement is allowed."""
    matches = [r for r in service.requests(state) if r.request_id == run.request_id]
    if len(matches) != 1:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查请求归属不明确")
    request = matches[0]
    scope = dict(request.scope)
    if request.session_id != context.session_id or any(
        scope.get(key) != getattr(context, key) for key in ("owner_id", "session_id", "project_id", "variant_id")
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查不属于当前会话或工程版本")
    dispatches = [d for d in request.dispatches if d.dispatch_id == run.dispatch_id or d.run_id == run.run_id]
    if len(dispatches) != 1:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查分派归属不明确")
    dispatch = dispatches[0]
    execution = dispatch.execution
    if (
        dispatch.delegation is None
        or dispatch.dispatch_id != run.dispatch_id
        or dispatch.run_id != run.run_id
        or execution.session_id != request.session_id
        or execution.request_id != run.request_id
        or execution.request_revision != run.revision
        or not execution.item_ids
        or execution.item_ids != run.task.item_ids
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查身份与持久化分派不一致")
    return request, dispatch


def require_active_run(
    service: RequestService, context: RequestContext, state: dict, run: AgentRun
) -> ExecutionDispatch:
    """Validate background authority without relying on a foreground lease."""
    request, dispatch = _owner(service, context, state, run)
    require_open(request, run.revision)
    grant = dispatch.delegation
    controls = state.get("agent_controls", {}).get(run.run_id, {})
    if (
        state.get("session_tombstone")
        or controls.get("cancelled")
        or dispatch.status != "running"
        or grant.lease_epoch != request.lease_epoch
        or grant.goal != run.task.goal
        or grant.skills != run.task.skills
        or grant.output != run.task.output
        or grant.service_id != run.task.service_id
        or grant.model_display_name != run.model_display_name
        or grant.config_revision != run.config_revision
        or frozenset(grant.tools) != run.capabilities
    ):
        raise RequestError("TURN_LEASE_STALE", "调查已停止或授权已失效")
    eligible = {
        item.item_id
        for item in request.items
        if not item.waiting_reasons and item.status in (ItemStatus.PENDING, ItemStatus.RUNNING, ItemStatus.WAITING)
    }
    if request.pause_reasons or controls.get("paused") or not eligible.issuperset(run.task.item_ids):
        raise RequestError("REQUEST_PAUSED", "调查或所属请求已暂停或不可执行")
    return dispatch


def recover_agent_usage(state: dict, live_job_ids=()) -> None:
    """A lost worker cannot prove non-delivery. Keep its full charge until a report arrives."""
    live = frozenset(live_job_ids)
    for row in state.get("agent_usage", {}).values():
        if row["status"] == "reserved" and row["job_id"] not in live:
            row.update(status="settled", source="estimated", outcome="interrupted")


def _counter(value) -> bool:
    return type(value) is int and value >= 0


def _charged_tokens(state: dict, request_id: str, *, run_id: str | None = None) -> int:
    charged = 0
    for row in state.get("agent_usage", {}).values():
        if row["request_id"] != request_id or (run_id is not None and row["run_id"] != run_id):
            continue
        if not _counter(row["charged_tokens"]):
            raise RequestError("REQUEST_PROTOCOL_INVALID", "无法核验已记录的调查费用")
        charged += row["charged_tokens"]
    return charged


def remaining_parent_tokens(state: dict, request_id: str, *, limit: int = PARENT_TOKEN_LIMIT) -> int:
    return max(0, limit - _charged_tokens(state, request_id))


class AgentUsage:
    """The Session transaction owns the balance. A new instance always reads prior charges."""

    def __init__(
        self,
        service: RequestService,
        context: RequestContext,
        run: AgentRun,
        *,
        limits: AgentLimits = AgentLimits(),
        parent_tokens: int = PARENT_TOKEN_LIMIT,
    ):
        self._service = service
        self._context = context
        self._run = run
        self._limits = limits
        self._parent_tokens = parent_tokens

    def _remaining(self, state: dict) -> int:
        parent = remaining_parent_tokens(state, self._run.request_id, limit=self._parent_tokens)
        child = self._limits.tokens - _charged_tokens(state, self._run.request_id, run_id=self._run.run_id)
        return max(0, min(parent, child))

    def remaining(self) -> int:
        state = self._service.state(self._context)
        require_active_run(self._service, self._context, state, self._run)
        return self._remaining(state)

    def reserve(self, attempt, inputs: int, output: int) -> None:
        """Commit one attempt and its exact upper bound before touching the provider."""
        if not _counter(inputs) or not _counter(output) or not output or not attempt.attempt_id:
            raise RequestError("REQUEST_PROTOCOL_INVALID", "调查调用需要有效标识、输入估算和正数输出上限")

        def reserve_in_state(state):
            dispatch = require_active_run(self._service, self._context, state, self._run)
            ledger = state.setdefault("agent_usage", {})
            if attempt.attempt_id in ledger:
                raise RequestError("COMMAND_PAYLOAD_CONFLICT", "调查尝试已登记，不能重复发送")
            if inputs + output > self._remaining(state):
                raise RequestError("AGENT_BUDGET_EXHAUSTED", "请求或调查的剩余额度不足")
            rows = [r for r in ledger.values() if r["run_id"] == dispatch.run_id and r["status"] != "unsent"]
            if attempt.retry_of is not None:
                previous = ledger.get(attempt.retry_of)
                if (
                    not previous
                    or previous["request_id"] != self._run.request_id
                    or previous["dispatch_id"] != dispatch.dispatch_id
                    or previous["run_id"] != dispatch.run_id
                    or previous["status"] != "settled"
                    or previous["outcome"] != "error"
                    or not previous.get("degradation")
                    or previous["retry_of"] is not None
                    or previous["reserved_output"] != output
                    or any(r["retry_of"] == attempt.retry_of for r in rows)
                ):
                    raise RequestError("REQUEST_PROTOCOL_INVALID", "调查重试缺少有效的前次调用")
            elif sum(row["retry_of"] is None for row in rows) >= self._limits.rounds:
                raise RequestError("AGENT_BUDGET_EXHAUSTED", "调查轮次已用尽")
            ledger[attempt.attempt_id] = {
                "request_id": self._run.request_id,
                "revision": self._run.revision,
                "dispatch_id": dispatch.dispatch_id,
                "run_id": dispatch.run_id,
                "job_id": dispatch.job_id,
                "lease_epoch": dispatch.delegation.lease_epoch,
                "scope_ref": dispatch.delegation.scope_ref,
                "retry_of": attempt.retry_of,
                "provider": attempt.provider,
                "model": attempt.model,
                "service_id": self._run.task.service_id,
                "model_display_name": self._run.model_display_name,
                "config_revision": self._run.config_revision,
                "purpose": attempt.purpose,
                "reserved_input": inputs,
                "reserved_output": output,
                "charged_tokens": inputs + output,
                "status": "reserved",
                "source": "unknown",
            }

        self._service.transact(self._context, reserve_in_state)

    def _reservation(self, state, attempt_id):
        _, dispatch = _owner(self._service, self._context, state, self._run)
        row = state.get("agent_usage", {}).get(attempt_id)
        if (
            not row
            or row["request_id"] != self._run.request_id
            or row["revision"] != self._run.revision
            or row["dispatch_id"] != dispatch.dispatch_id
            or row["run_id"] != dispatch.run_id
            or row["job_id"] != dispatch.job_id
            or row["lease_epoch"] != dispatch.delegation.lease_epoch
            or row["scope_ref"] != dispatch.delegation.scope_ref
        ):
            raise RequestError("REQUEST_SCOPE_MISMATCH", "调查用量不属于本次运行")
        return row

    def release_unsent(self, attempt_id: str) -> None:
        """Only for an admission abandoned before entering the provider call."""

        def release(state):
            row = self._reservation(state, attempt_id)
            if row["status"] == "settled":
                raise RequestError("COMMAND_PAYLOAD_CONFLICT", "已结算的调查调用不能作为未发送撤销")
            row.update(status="unsent", charged_tokens=0)

        self._service.transact(self._context, release)

    def settle(self, usage) -> None:
        """Accept complete provider counts once, including after cancellation or restart."""

        def apply(state):
            row = self._reservation(state, usage.attempt_id)
            if any(row[key] != getattr(usage, key) for key in ("provider", "model", "purpose", "retry_of")):
                raise RequestError("REQUEST_SCOPE_MISMATCH", "调查用量与已登记的调用不一致")
            if row["status"] == "unsent":
                raise RequestError("COMMAND_PAYLOAD_CONFLICT", "已确认为未发送的尝试不能结算")
            if row["source"] == "reported":
                return
            inputs, output = usage.input_tokens, usage.output_tokens
            reported = usage.source == "reported" and usage.completeness == "complete"
            if reported and _counter(inputs) and _counter(output):
                row.update(source="reported", charged_tokens=inputs + output, input_tokens=inputs, output_tokens=output)
            else:
                estimate = max(row["reserved_input"], inputs if _counter(inputs) else 0)
                estimate += max(row["reserved_output"], output if _counter(output) else 0)
                row.update(source="estimated", charged_tokens=max(estimate, row["charged_tokens"]))
            row.update(
                status="settled",
                outcome=usage.outcome,
                degradation=usage.degradation,
                duration_ms=usage.duration_ms,
                completeness=usage.completeness,
            )

        self._service.transact(self._context, apply)
