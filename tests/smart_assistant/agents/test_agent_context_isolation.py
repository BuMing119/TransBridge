# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
import pytest

from transbridge.application.assistant_agents.budget import LimitReached
from transbridge.smart_assistant.agents.agent_context import fit_turn
from transbridge.smart_assistant.context_budget import ContextBudget


def test_group_eviction_cannot_leave_orphan_calls():
    instructions = [{"role": "system", "content": "fixed"}]
    history = [
        {"role": "assistant", "tool_calls": [{"id": "a"}]},
        {"role": "tool", "tool_call_id": "a", "content": "x" * 500},
        {"role": "assistant", "tool_calls": [{"id": "b"}]},
        {"role": "tool", "tool_call_id": "b", "content": "last"},
    ]
    window = ContextBudget(300, 0, 0, len)
    messages, input_tokens, limit = fit_turn(instructions, history, (), window, 280)
    assert messages == instructions + history[-2:]
    assert limit > 0 and input_tokens + limit == 280
    with pytest.raises(LimitReached):
        fit_turn(instructions, history, (), window, input_tokens)
