# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Publish one tool observation to the conversation and its display callbacks."""

from dataclasses import replace
import json

from .tools.base import ToolResult


class ToolObservationPublisher:
    def __init__(self, conversation, on_system_message, on_tool_result):
        self._conversation = conversation
        self._on_system_message = on_system_message
        self._on_tool_result = on_tool_result
        self._structured_observations = []

    def publish(self, step: dict, result, *, result_step: dict | None = None) -> None:
        tool_name = step.get("tool", "?")
        # Normalize to ToolResult
        if isinstance(result, ToolResult):
            tr = result
        elif isinstance(result, dict):
            tr = ToolResult(
                success=result.get("success", True),
                message=result.get("message", result.get("error", "")),
                data=result.get("data"),
            )
        else:
            tr = ToolResult(success=False, message=str(result))

        observation = tr.to_structured_observation(tool_name)
        safe_message = str(observation.result.get("message", ""))
        self._on_tool_result(
            step if result_step is None else result_step,
            replace(tr, message=safe_message),
        )
        # UI display (simple status line) uses the same typed business projection.
        self._on_system_message(
            f"[{'OK' if tr.success else 'FAIL'}] {tool_name}: {safe_message or ('完成' if tr.success else '失败')}"
        )
        # LLM display and authoritative structured result remain separate.
        self._structured_observations.append(observation)
        tool_call_id = str(step.get("tool_call_id", ""))
        add_tool_result = getattr(self._conversation, "add_tool_result", None)
        if tool_call_id and callable(add_tool_result):
            add_tool_result(
                tool_call_id,
                tool_name,
                observation.to_dict(),
                display_summary=observation.display_summary,
                is_error=not tr.success,
            )
        else:
            self._conversation.add_observation(tool_name, json.dumps(observation.to_dict(), ensure_ascii=False))
        record_structured = getattr(self._conversation, "add_structured_observation", None)
        if callable(record_structured):
            record_structured(tool_name, observation.to_dict())

        if tr.success and tool_name == "get_tool_help":
            self._load_requested_tool_namespaces(step.get("args", {}))

    def get_structured_observations(self) -> tuple:
        """Return complete business results, independent from LLM display text."""

        return tuple(self._structured_observations)

    def _load_requested_tool_namespaces(self, args: dict) -> None:
        load_namespaces = getattr(self._conversation, "load_tool_namespaces", None)
        if not callable(load_namespaces):
            return
        requested = {item.strip() for item in str(args.get("namespace", "")).split(",") if item.strip()}
        tool_name = str(args.get("tool", "")).strip()
        if tool_name:
            from .tool_registry import ToolRegistry

            for namespace, specs in ToolRegistry.list_all_namespaces().items():
                if any(spec.name == tool_name for spec in specs):
                    requested.add(namespace)
                    break
        load_namespaces(requested)
