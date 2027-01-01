# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Distinguish a proposed tool step, a refused attempt and a dispatched callable."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import re

from transbridge.application.local_logs import bind_group, current_group
from transbridge.application.security import diagnostic_exception_text
from transbridge.application.security.diagnostic_logging import diagnostic_credentials
from transbridge.application.security.tool_arguments import hidden_argument_values, project_arguments

from .tool_registry import ToolRegistry
from .turn_logging import for_binding


@contextmanager
def step_trace(gate, step):
    with for_binding(gate).bind(tool_call_id=step.get("tool_call_id", ""), tool=step.get("tool")):
        yield


@dataclass
class ToolAttempt:
    tool: str
    schema: dict | None
    arguments: dict | None = None
    executed: bool = False
    effect_id: str = ""
    credentials: tuple = ()

    def capture(self, args):
        try:
            self.arguments = project_arguments(args, self.schema)
            self.credentials = tuple(hidden_argument_values(args, self.arguments))
            current_group().protect_credentials(*self.credentials)
        except (TypeError, ValueError, RecursionError, re.error):
            self.arguments = None
            current_group().mark_incomplete()

    def finish(self, result):
        if self.arguments is None:
            return
        try:
            fields = result.to_dict()
        except (TypeError, ValueError, RecursionError):
            current_group().mark_incomplete()
            return
        with diagnostic_credentials(*self.credentials):
            current_group().event(
                "tool_result",
                tool=self.tool,
                arguments=self.arguments,
                executed=self.executed,
                effect_id=self.effect_id,
                result=fields,
            )


_attempt: ContextVar[ToolAttempt | None] = ContextVar("assistant_tool_attempt", default=None)


@contextmanager
def tool_attempt(tool, arguments, schema=None, **metadata):
    if not current_group().enabled:
        yield None
        return
    if schema is None:
        schema = getattr(ToolRegistry.get(tool), "parameters", None)
    attempt = ToolAttempt(tool, schema)
    attempt.capture(arguments)
    token = _attempt.set(attempt)
    try:
        with bind_group(current_group(), **metadata), diagnostic_credentials(*attempt.credentials):
            try:
                yield attempt
            except Exception as error:
                from .tools.types import ToolResult

                attempt.finish(ToolResult.fail(diagnostic_exception_text(error), error_code=type(error).__name__))
                raise
    finally:
        _attempt.reset(token)


def admission_denied(step, schema, result):
    with tool_attempt(step["tool"], step.get("args", {}), schema) as log:
        if log:
            log.finish(result)
    return result


def executing(tool, arguments, effect_id):
    attempt = _attempt.get()
    if attempt is not None and attempt.tool == tool:
        attempt.executed = True
        attempt.effect_id = effect_id
        attempt.capture(arguments)
