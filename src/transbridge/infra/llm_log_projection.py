# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project provider business data without credentials, hidden reasoning or SDK state."""

from __future__ import annotations

from copy import deepcopy
import json

from transbridge.application.local_logs import current_group
from transbridge.application.security import SecretRedactor
from transbridge.application.security.tool_arguments import has_secret_fields, hidden_argument_values, project_arguments

_HIDDEN = {"thinking", "redacted_thinking", "reasoning"}
_REQUEST_KEYS = {
    "model",
    "system",
    "messages",
    "input",
    "tools",
    "tool_choice",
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


def tool_schemas(parameters: dict) -> dict:
    schemas = {}
    for tool in parameters.get("tools", ()):
        function = tool.get("function", tool)
        schema = function.get("parameters", function.get("input_schema", {}))
        if has_secret_fields(schema):
            schemas[function["name"]] = schema
    return schemas


def protected_arguments(value, schema):
    if not schema:
        return value
    serialized = isinstance(value, str)
    parsed = value
    if serialized:
        try:
            parsed = json.loads(value)
        except ValueError:
            current_group().mark_incomplete()
            return SecretRedactor.REDACTED
    safe = project_arguments(parsed, schema)
    current_group().protect_credentials(*hidden_argument_values(parsed, safe))
    if serialized:
        return value if safe == parsed else json.dumps(safe, ensure_ascii=False)
    return safe


def visible_request(parameters: dict, schemas: dict) -> dict:
    fields = {key: value for key, value in parameters.items() if key in _REQUEST_KEYS}
    for key in ("messages", "input"):
        if key not in fields:
            continue
        messages = fields[key] = deepcopy(fields[key])
        for message in messages:
            for field in ("reasoning_content", "thinking", "reasoning", "provider_content"):
                message.pop(field, None)
            if isinstance(message.get("content"), list):
                blocks = message["content"]
                message["content"] = [block for block in blocks if block.get("type") not in _HIDDEN]
                for block in message["content"]:
                    if block.get("type") == "tool_use":
                        block["input"] = protected_arguments(block.get("input"), schemas.get(block.get("name")))
            for call in message.get("tool_calls") or ():
                function = call["function"]
                function["arguments"] = protected_arguments(
                    function.get("arguments"), schemas.get(function.get("name"))
                )
    return fields
