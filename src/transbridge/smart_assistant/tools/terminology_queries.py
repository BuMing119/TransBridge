# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve a term against the frozen project and plugin scope."""

from transbridge.application.assistant_agents.read_evidence import ReadEvidence
from transbridge.infra.llm_tool_calling import LlmToolDefinition

TERMINOLOGY = LlmToolDefinition(
    "lookup_terminology",
    "在调查开始时冻结的术语版本中按原文查找有效译法，仅返回实际命中的术语凭据。",
    {
        "type": "object",
        "properties": {"term": {"type": "string", "minLength": 1}},
        "required": ["term"],
        "additionalProperties": False,
    },
)


def lookup_terminology(ledger: ReadEvidence, *, term: str) -> dict:
    if not term.strip():
        raise ValueError("请输入要查询的术语")
    return ledger.terminology(term)
