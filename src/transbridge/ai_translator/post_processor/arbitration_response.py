# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Decode model decisions and account for missing and duplicate entries."""

import json
import re

from transbridge.application.translation.entry_alias import ai_entry_id, ai_entry_key

from .arbitration_rules import failed_arbitration
from .review_decision import ArbiterDecision, ArbitrationContext, review_fields
from .review_evidence import review_result_fields


def _decision(entry_id: str, data: dict, evidence) -> ArbiterDecision:
    verdict = data.get("verdict", "pending").lower()
    if verdict not in ("pass", "reject", "pending"):
        verdict = "pending"

    return ArbiterDecision(
        entry_id=entry_id,
        verdict=verdict,
        reason=data.get("reason", ""),
        confidence=data.get("confidence", 0.5),
        suggested_action=data.get("suggested_action", ""),
        alternatives=data.get("alternatives", []),
        **(review_fields(data) | review_result_fields(data, evidence, evidence.before_text if evidence else "")),
    )


def parse_arbitration_response(
    entry_id: str,
    response: str,
    evidence=None,
) -> ArbiterDecision:
    """解析裁决响应。"""
    try:
        # 提取JSON
        json_match = re.search(r"\{[\s\S]*\}", response)
        if json_match:
            data = json.loads(json_match.group())
        else:
            data = json.loads(response)

        return _decision(entry_id, data, evidence)

    except (AttributeError, TypeError, json.JSONDecodeError):
        return ArbiterDecision(
            entry_id=entry_id,
            verdict="pending",
            reason=f"响应解析异常: {response[:200]}",
            confidence=0.5,
            suggested_action="建议人工确认",
            valid=False,
        )


def parse_batch_arbitration_response(
    contexts: list[ArbitrationContext],
    response: str,
    evidence=None,
    *,
    strict_mode: bool,
) -> dict[str, ArbiterDecision]:
    """解析批量裁决响应。"""
    context_map = {
        alias: ctx for ctx in contexts for alias in {str(ai_entry_id(ctx.entry)), str(ai_entry_key(ctx.entry))}
    }
    decisions = {}
    duplicate_entry_ids: set[str] = set()

    try:
        payload = json.loads(response)
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise TypeError("arbitration batch response must contain a results array")
        data = payload["results"]

        for item in data:
            response_id = str(item.get("entry_id", ""))
            ctx = context_map.get(response_id)
            if ctx is None:
                continue
            entry_id = str(ai_entry_id(ctx.entry))
            if entry_id in decisions:
                duplicate_entry_ids.add(entry_id)
                continue

            decisions[entry_id] = _decision(entry_id, item, (evidence or {}).get(entry_id))

        for ctx in contexts:
            entry_id = str(ai_entry_id(ctx.entry))
            if entry_id in duplicate_entry_ids:
                decisions[entry_id] = failed_arbitration(ctx, "批量响应重复返回该条目", strict_mode=strict_mode)
                continue
            if entry_id not in decisions:
                decisions[entry_id] = failed_arbitration(ctx, "批量响应缺少该条目", strict_mode=strict_mode)

    except (AttributeError, TypeError, json.JSONDecodeError):
        # JSON解析失败，所有条目使用fallback
        for ctx in contexts:
            decisions[ai_entry_id(ctx.entry)] = failed_arbitration(ctx, "批量响应解析失败", strict_mode=strict_mode)

    return decisions
