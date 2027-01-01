# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Normalize old text callbacks at the boundary and preserve typed activity batches."""

from __future__ import annotations

import re

from transbridge.ai_translator.activity import ActivityKind, ActivityMessage

_TECHNICAL = re.compile(
    r"(?:[A-Za-z]:[\\/]|https?://|(?:^|\s)/(?:[^\s/]+/)+|sha256:|source:plugin[.:]|"
    r"\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b|Traceback|\{\s*[\"']|\b0x[0-9a-fA-F]+\b)"
)
_BATCH = re.compile(r"^\[(-?\d+)\]\s*")
_DETAIL = re.compile(r"^(?:术语匹配时长|LLM调用时长|解析时长|总时长|翻译词条数|新增术语数|任务\d+[:：])")


def concise_event(value: str) -> ActivityMessage | None:
    """Keep legacy labels neutral. Only producers can assign severity or a batch."""
    typed = isinstance(value, ActivityMessage)
    if typed and value.kind is ActivityKind.DETAIL:
        return None
    text = str(value).strip()
    if not typed:
        # Older extensions include presentation decorations in their labels.
        text = _BATCH.sub("", text).strip("─ ⏸▶⏹⚠✅❌↩\t\r\n")
        if not re.search(r"[\u4e00-\u9fff]", text):
            return None
    if not text or len(text) > 180 or "\n" in text or _TECHNICAL.search(text) or " -> " in text:
        return None
    if text in {"开始翻译：", "已完成：", "LLM 响应中..."} or _DETAIL.match(text):
        return None
    return value if typed else ActivityMessage(text)


def event_text(event: ActivityMessage) -> str:
    return (f"第 {event.batch + 1} 批 · " if event.batch is not None else "") + str(event)


class ActivityBatch(str):
    """A text-compatible signal payload retaining source, time and event kind."""

    def __new__(cls, events):
        events = tuple(events)
        instance = super().__new__(cls, "\n".join(f"{source} · {event_text(event)}" for source, event in events))
        instance.events = events
        return instance
