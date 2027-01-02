# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve the workflow's reasoning intent against a Codex model's advertised choices."""

from __future__ import annotations

from dataclasses import dataclass

from transbridge.infra.llm_reasoning import ReasoningIntent

# The protocol accepts arbitrary strings and does not guarantee catalog order.
_EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")


@dataclass(frozen=True, slots=True)
class CodexModel:
    model: str
    is_default: bool
    efforts: tuple[str, ...]
    default_effort: str

    @property
    def lowest_known_effort(self) -> str | None:
        return next((level for level in _EFFORT_ORDER if level in self.efforts), None)

    def effort_for(self, intent: ReasoningIntent) -> str:
        if intent is ReasoningIntent.INHERIT:
            return self.default_effort
        if intent is ReasoningIntent.PREFER_LOW and "low" in self.efforts:
            return "low"
        return self.lowest_known_effort or self.default_effort
