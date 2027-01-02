# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project provider business data without credentials, hidden reasoning or SDK state."""

from __future__ import annotations

from copy import deepcopy

_HIDDEN = {"thinking", "redacted_thinking", "reasoning", "tool_use", "tool_result"}
_REQUEST_KEYS = {
    "model",
    "system",
    "messages",
    "input",
    "stream",
    "stream_options",
    "max_tokens",
    "max_output_tokens",
    "cache_control",
    "output_config",
    "text",
    "store",
    "reasoning",
    "reasoning_effort",
    "thinking",
    "enable_thinking",
    "extra_body",
}


def visible_request(parameters: dict) -> dict:
    fields = {key: value for key, value in parameters.items() if key in _REQUEST_KEYS}
    for key in ("messages", "input"):
        if key not in fields:
            continue
        messages = fields[key] = [deepcopy(message) for message in fields[key] if message.get("role") != "tool"]
        for message in messages:
            for field in ("reasoning_content", "thinking", "reasoning", "provider_content", "tool_calls"):
                message.pop(field, None)
            if isinstance(message.get("content"), list):
                blocks = message["content"]
                message["content"] = [block for block in blocks if block.get("type") not in _HIDDEN]
    return fields
