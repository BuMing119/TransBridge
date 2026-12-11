# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The observed results of a single translation run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from transbridge.application.io.identity import EntryKey
    from transbridge.application.translation import ReportSnapshot

    from ..translation_entry_outcomes import TranslationEntryOutcome


@dataclass
class TranslationResult:
    success_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    new_dynamic_terms: int = 0
    failed_entries: list[str] = field(default_factory=list)
    post_process_result: ReportSnapshot | None = None  # canonical 翻译/后处理报告快照
    refine_results: dict | None = None  # {entry_id: RefineResult}，后处理修复中间数据
    polish_results: dict | None = None  # {entry_id: PolishResult}，后处理润色中间数据
    decisions: dict | None = None  # {entry_id: ArbiterDecision}，后处理裁决中间数据
    report_path: str | None = None  # 生成的 Excel 报告路径
    report_paths: tuple[str, ...] = ()  # 同一快照派生的全部报告路径
    report_diagnostics: tuple[str, ...] = ()  # 报告渲染诊断，不混入翻译失败条目
    entry_outcomes: dict[EntryKey, TranslationEntryOutcome] = field(default_factory=dict)
