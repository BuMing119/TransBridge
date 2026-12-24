# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Native read tools bound to one investigation, outside the global tool registry."""

from collections.abc import Iterable
from copy import deepcopy
import json

from transbridge.application.assistant_agents.read_evidence import ReadEvidence
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.io.identity import EntryKey
from transbridge.application.tools.schema import validate_arguments
from transbridge.application.workbench_filters import FilterState
from transbridge.infra.llm_tool_calling import LlmToolDefinition

from .dialogue_queries import DIALOGUE, read_dialogue_context
from .terminology_queries import TERMINOLOGY, lookup_terminology

_QUERY = LlmToolDefinition(
    "query_scoped_entries",
    "在固定选区内分页检索完整字段，返回词条标识和长度。列表命中不算已读，请用 read_entries 获取正文。",
    {
        "type": "object",
        "properties": {
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            "search_query": {"type": "string"},
            "search_field": {"enum": ["all", "original", "translation", "key"]},
        },
        "additionalProperties": False,
    },
)
_READ = LlmToolDefinition(
    "read_entries",
    "按完整 entry_key 字符串读取原文和译文，offset 是字符起点，limit 默认 1000。用返回的 evidence_id 引用该段。",
    {
        "type": "object",
        "properties": {
            "entry_keys": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 1,
                "maxItems": 20,
                "uniqueItems": True,
            },
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 4000},
        },
        "required": ["entry_keys"],
        "additionalProperties": False,
    },
)


def _observations(messages: Iterable[dict]) -> Iterable[dict]:
    for message in messages:
        if message.get("role") != "tool":
            continue
        result = message.get("content")
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except json.JSONDecodeError:
                # A non-JSON tool result or a clipped message cannot attest a row.
                continue
        if isinstance(result, dict) and isinstance(result.get("entries"), list):
            yield from (row for row in result["entries"] if isinstance(row, dict))


def _query(scope: AgentScope, *, offset=0, limit=20, search_query="", search_field="all") -> dict:
    if not search_query and scope.keys is not None:
        page = scope.read(scope.keys[offset : offset + limit])
        total = len(scope.keys)
    else:
        filters = FilterState.from_mapping({"search_field": search_field, "search_query": search_query})
        page, total = [], 0
        for entry in scope.matching(filters):
            if offset <= total < offset + limit:
                page.append(entry)
            total += 1
    rows = [
        {
            "entry_key": entry.entry_key.serialize(),
            "original_length": len(entry.original),
            "translation_length": len(entry.translation),
        }
        for entry in page
    ]
    return {"entries": rows, "total": total, "next_offset": offset + limit if offset + limit < total else None}


class ScopedQueries:
    def __init__(self, scope: AgentScope, *, request_id: str, revision: int, dispatch_id: str, run_id: str):
        self._scope = scope
        self._ledger = ReadEvidence(
            scope, request_id=request_id, revision=revision, dispatch_id=dispatch_id, run_id=run_id
        )
        self._definitions = {definition.name: definition for definition in (_QUERY, _READ, DIALOGUE)}
        if scope.terminology is not None:
            self._definitions[TERMINOLOGY.name] = TERMINOLOGY

    @property
    def definitions(self) -> dict[str, LlmToolDefinition]:
        return deepcopy(self._definitions)

    def execute(self, name: str, arguments: dict) -> dict:
        if name not in self._definitions:
            raise ValueError("本次调查不允许使用该查询")
        errors = validate_arguments(self._definitions[name].input_schema, arguments)
        if errors:
            raise ValueError(f"查询参数无效，{errors[0].message}")
        if any(key in arguments and type(arguments[key]) is not int for key in ("offset", "limit")):
            raise ValueError("分页参数必须是整数")
        if name == _QUERY.name:
            return _query(self._scope, **arguments)
        if name == _READ.name:
            keys = tuple(EntryKey.deserialize(key) for key in arguments["entry_keys"])
            offset, limit = arguments.get("offset", 0), arguments.get("limit", 1000)
            return {"entries": self._ledger.entries(keys, offset=offset, limit=limit)}
        if name == DIALOGUE.name:
            return read_dialogue_context(self._scope, self._ledger, **arguments)
        return lookup_terminology(self._ledger, **arguments)

    def confirm_delivery(self, attempt_id: str, messages: Iterable[dict]) -> None:
        self._ledger.confirm_delivery(attempt_id, _observations(messages))

    def evidence(self, evidence_ids: Iterable[str]) -> list[dict]:
        return self._ledger.evidence(evidence_ids)

    def coverage(self) -> dict:
        return self._ledger.coverage()
