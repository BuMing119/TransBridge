# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from typing import Any

from transbridge.application.io import EntryKey

from ..postprocess_review import review_entry, review_instruction
from .llm_contract import PostProcessLlmPhase, PostProcessLlmRequest


def request_payload(phase: PostProcessLlmPhase, request: PostProcessLlmRequest) -> dict[str, Any]:
    entries = [review_entry(candidate) for candidate in request.candidates]
    verb = {"refine": "refine", "polish": "polish", "arbitrate": "arbitrate"}[phase.value]
    instruction = (
        'Return JSON only as {"results":[{"entry_key":{"namespace":"...","local_key":"..."},'
        '"value":"..."}]}. Preserve every entry_key exactly and return each entry once.'
    )
    return {
        "model": request.model,
        "messages": [
            {
                "role": "system",
                "content": (
                    f"You perform {verb} toward {request.target_locale}. "
                    f"{review_instruction(phase.value)} {instruction}"
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {"phase": phase.value, "run_id": request.run_id, "entries": entries},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        ],
    }


def response_values(payload: Any) -> tuple[tuple[EntryKey, str], ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise TypeError("results must be an array")
    result = []
    for item in payload["results"]:
        if not isinstance(item, dict) or not isinstance(item.get("entry_key"), dict):
            raise TypeError("result item is invalid")
        value = item.get("value")
        if not isinstance(value, str):
            raise ValueError("result value must be a string")
        result.append((EntryKey.from_dict(item["entry_key"]), value))
    return tuple(result)
