# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read explicitly linked dialogue in a single authorized selection."""

from itertools import islice

from transbridge.application.assistant_agents.read_evidence import ReadEvidence
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.io.identity import EntryKey
from transbridge.infra.llm_tool_calling import LlmToolDefinition

DIALOGUE = LlmToolDefinition(
    "read_dialogue_context",
    "按完整 entry_key 查找选区内的同话题词条。每页至多 10 条，长文本用 read_entries 续读。",
    {
        "type": "object",
        "properties": {
            "entry_key": {"type": "string", "minLength": 1},
            "offset": {"type": "integer", "minimum": 0},
        },
        "required": ["entry_key"],
        "additionalProperties": False,
    },
)


def read_dialogue_context(scope: AgentScope, ledger: ReadEvidence, *, entry_key: str, offset: int = 0) -> dict:
    key = EntryKey.deserialize(entry_key)
    keys = list(islice(scope.dialogue(key), offset, offset + 11))
    return {
        "entries": ledger.entries(keys[:10], offset=0, limit=500) if keys else [],
        "next_offset": offset + 10 if len(keys) > 10 else None,
        "gap": "仅限授权选区，无法核对区外对话" if keys else "没有可读取的关联对话，可能缺少关联或超出选区",
    }
