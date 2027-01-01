# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Run one private, bounded read-only investigation on a worker."""

from contextlib import contextmanager
import logging

from transbridge.application.assistant_agents.budget import AgentBudget, AgentLimits
from transbridge.application.assistant_agents.capabilities import FINISH
from transbridge.application.assistant_agents.models import AgentResult, AgentRun
from transbridge.application.assistant_agents.ports import InvestigationReader, RunPermission
from transbridge.application.assistant_feedback import classify_failure, failure_text
from transbridge.application.assistant_requests.agent_results import verify_findings
from transbridge.application.local_logs import current_group
from transbridge.application.security import diagnostic_exception_text
from transbridge.application.tools.schema import validate_arguments
from transbridge.infra.llm_tool_calling import LlmToolProtocolError

from ..context_budget import ContextBudget, context_json
from ..llm_turn_runner import TurnCancelled, run_turn
from .agent_context import fit_turn, material_instructions
from .agent_prompt import instructions_for
from .agent_protocol import FINISH_DEFINITION
from .agent_tool_executor import execute_query
from .agent_tool_view import AgentToolView


def investigate(
    run: AgentRun,
    *,
    client_factory,
    reader: InvestigationReader,
    definitions,
    permission: RunPermission,
    window: ContextBudget,
    limits=AgentLimits(),
    cancelled=lambda: False,
    accounting=None,
    checkpoint=lambda: None,
    progress=None,
    inbox=None,
    resume_material=None,
) -> AgentResult:
    budget = AgentBudget(limits)
    history = []
    seen = set()
    instructions = instructions_for(run)

    def check():
        if cancelled():
            raise TurnCancelled
        budget.check_time()
        view.require_current()

    def settle(usage):
        if usage.completeness == "complete" and usage.input_tokens is not None and usage.output_tokens is not None:
            budget.settle(usage.attempt_id, usage.input_tokens + usage.output_tokens)
        if accounting is not None:
            accounting.settle(usage)

    try:
        view = AgentToolView(run, definitions, permission)
        check()
        tools = (*view.definitions(), FINISH_DEFINITION)
        client = client_factory()
        while True:
            checkpoint()
            check()
            budget.begin_round()
            remaining = budget.remaining if accounting is None else min(budget.remaining, accounting.remaining())
            supplements = inbox.pending() if inbox is not None else ()
            current = material_instructions(instructions, resume_material=resume_material, supplements=supplements)
            messages, inputs, output = fit_turn(current, history, tools, window, remaining)
            attempts = []

            @contextmanager
            def permit(attempt):
                check()
                budget.reserve(attempt.attempt_id, inputs + output)
                if accounting is not None:
                    accounting.reserve(attempt, inputs, output)
                attempts.append(attempt.attempt_id)
                try:
                    check()
                    yield
                except BaseException:
                    if accounting is not None and getattr(attempt, "send_started", None) is False:
                        accounting.release_unsent(attempt.attempt_id)
                    raise

            turn = run_turn(
                client,
                messages,
                max_tokens=output,
                tools=tools,
                purpose="delegation",
                cancelled=cancelled,
                on_usage=settle,
                send_permit=permit,
            )
            checkpoint()
            check()
            if not attempts or (turn.usage and turn.usage.attempt_id != attempts[-1]):
                raise LlmToolProtocolError("无法核验调查调用")
            reader.confirm_delivery(attempts[-1], messages)
            if supplements:
                inbox.confirm_delivery(attempts[-1], supplements)
            if progress is not None:
                progress(
                    rounds=limits.rounds - budget.rounds,
                    queries=limits.queries - budget.queries,
                    tokens=limits.tokens - budget.remaining,
                    **reader.coverage(),
                )
            calls = turn.tool_calls
            current_group().event(
                "parsed",
                attempt_id=attempts[-1],
                stop_reason=turn.stop_reason,
                calls=[{"tool_call_id": call.id, "tool": call.name} for call in calls],
            )
            if not calls or any(call.id in seen for call in calls):
                raise LlmToolProtocolError("缺少有效的调查调用或调用标识重复")
            seen.update(call.id for call in calls)
            history.append(turn.to_assistant_message())
            if any(call.name == FINISH for call in calls):
                if len(calls) != 1 or validate_arguments(FINISH_DEFINITION.input_schema, calls[0].arguments):
                    raise LlmToolProtocolError("调查完成参数无效或混合调用")
                if inbox is not None and not inbox.close_if_empty():
                    current_group().event("agent_finish", tool_call_id=calls[0].id, accepted=False)
                    # A queued addition won the race with finish_agent. Preserve the native pair.
                    history.append({
                        "role": "tool",
                        "tool_call_id": calls[0].id,
                        "name": FINISH,
                        "content": context_json({"accepted": False, "reason": "Review the new supplements first."}),
                    })
                    continue
                result = verify_findings(run, reader, calls[0].arguments)
                current_group().event("agent_finish", tool_call_id=calls[0].id, accepted=True, status=result.status)
                return result
            if any(view.get(call.name) is None for call in calls):
                for call in calls:
                    current_group().event(
                        "tool_result", tool=call.name, tool_call_id=call.id, executed=False, error="permission"
                    )
                raise PermissionError("未获授权的调查工具")
            budget.consume_queries(len(calls))
            for call in calls:
                checkpoint()
                check()
                observation = execute_query(view, reader, call)
                history.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "name": call.name,
                    "content": context_json(observation),
                })
    except TurnCancelled:
        return AgentResult("cancelled", gaps=("调查已取消",))
    except Exception as exc:
        if cancelled():
            return AgentResult("cancelled", gaps=("调查已取消",))
        reason = classify_failure(exc)
        logging.getLogger(__name__).warning("Check interrupted (%s): %s", reason, diagnostic_exception_text(exc))
        return AgentResult("failed", gaps=(failure_text(reason),), failure=reason.value)
