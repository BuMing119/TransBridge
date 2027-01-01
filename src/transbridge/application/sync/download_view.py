# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable presentation values for a multi-source download review."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .review_view import SyncReviewRow

_DOWNLOAD_FEEDBACK = {
    "download_original_match": "按原文匹配",
    "download_translation_consensus": "合并相同译文",
    "download_key_match": "按原文和词条匹配",
    "download_current_translation_match": "按已有译文匹配",
    "no_matching_original": "无一致原文，保留本地",
    "remote_untranslated": "云端无译文，保留本地",
    "multiple_remote_translations": "不同译文待确认",
    "local_content_changed": "同步期间新编辑待确认",
}


def source_feedback(label, plan):
    counts = dict(plan.counts)
    reasons = Counter(item.reason for item in plan.items)
    handled = "；".join(
        f"{description} {reasons[code]} 条" for code, description in _DOWNLOAD_FEEDBACK.items() if reasons[code]
    )
    message = f"{label}：预计更新 {counts.get('update_local', 0)}，待确认 {plan.conflicts}。"
    return message + (" " + handled + "。" if handled else "")


class RetryableDownloadSaveError(RuntimeError):
    """A downloaded candidate is retained and only local publication needs retrying."""


@dataclass(frozen=True, slots=True)
class DownloadSourceOption:
    source_id: str
    label: str
    count: int
    selected: bool = True


@dataclass(frozen=True, slots=True)
class DownloadPreview:
    updates: int
    unchanged: int
    deferred: int
    details: tuple[str, ...] = ()
    review_rows: tuple[SyncReviewRow, ...] = ()
    can_apply: bool = True
    status: str = ""
    can_save: bool = False
    retryable: bool = False
    source_ids: tuple[str, ...] = ()
    policy: str = ""
    archive_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DownloadReceipt:
    updated: int
    details: tuple[str, ...] = ()
    requires_review: bool = False
    preview: DownloadPreview | None = None
    retryable: bool = False
