from copy import deepcopy

from transbridge.infra.llm_log_projection import visible_request


def test_log_preserves_business_text_and_excludes_tool_payloads_without_changing_request():
    text = {"type": "text", "text": "Translate this."}
    request = {
        "tools": [{"name": "unavailable"}],
        "tool_choice": "auto",
        "messages": [
            {
                "role": "user",
                "content": [
                    text,
                    {"type": "tool_use", "input": "private"},
                    {"type": "tool_result", "content": "private"},
                ],
                "tool_calls": [{"function": {"arguments": "private"}}],
                "reasoning_content": "private",
            },
            {"role": "tool", "content": "private"},
        ],
    }
    original = deepcopy(request)

    assert visible_request(request) == {"messages": [{"role": "user", "content": [text]}]}
    assert request == original
