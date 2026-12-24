# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One closed schema shared by native discovery and application admission."""

from copy import deepcopy

from transbridge.application.tools.schema import validate_arguments

from .capabilities import QUERY_NAMES
from .models import AgentTask

_TEXT = {"type": "string", "minLength": 1, "maxLength": 2048, "pattern": r"\S"}
_NAMES = {"type": "array", "items": _TEXT, "uniqueItems": True, "maxItems": 64}
_TASK = {
    "type": "object",
    "properties": {
        "goal": _TEXT,
        "item_ids": {**_NAMES, "minItems": 1},
        "tools": {**_NAMES, "minItems": 1, "items": {"type": "string", "enum": sorted(QUERY_NAMES)}},
        "skills": _NAMES,
        "material_refs": _NAMES,
        "output": _TEXT,
    },
    "required": ["goal", "item_ids", "tools"],
    "additionalProperties": False,
}
BATCH_SCHEMA = {
    "type": "object",
    "properties": {"tasks": {"type": "array", "items": _TASK, "minItems": 1, "maxItems": 6}},
    "required": ["tasks"],
    "additionalProperties": False,
}


def batch_schema(*, templates=False, models=False):
    schema = deepcopy(BATCH_SCHEMA)
    fields = schema["properties"]["tasks"]["items"]["properties"]
    for key, enabled in (("template", templates), ("service_id", models)):
        if enabled:
            fields[key] = {"type": "string", "minLength": 1, "maxLength": 128, "pattern": r"^\S+$"}
    return schema


def parse_tasks(arguments: dict, *, templates=False, models=False) -> tuple[AgentTask, ...]:
    if validate_arguments(batch_schema(templates=templates, models=models), arguments):
        raise ValueError("委派任务参数无效")
    return tuple(
        AgentTask(
            task["goal"],
            tuple(task["item_ids"]),
            tuple(task["tools"]),
            tuple(task.get("skills", ())),
            tuple(task.get("material_refs", ())),
            task.get("output", ""),
            task.get("template", ""),
            task.get("service_id", ""),
        )
        for task in arguments["tasks"]
    )
