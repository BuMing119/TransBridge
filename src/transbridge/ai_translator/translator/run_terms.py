# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Generated terminology shared by the batch workers of one translation run."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import threading
from typing import TYPE_CHECKING

from transbridge.application.translation.entry_alias import ai_entry_id

from ..activity import ActivityKind, ActivityMessage
from ..term_database import shared_term_pool_for
from ..term_validation import valid_term_pair

if TYPE_CHECKING:
    from transbridge.config.llm import LLMConfig

    from ..existing_term_extractor import ExistingTermSeedResult
    from ..generated_term_writer import GeneratedTerms
    from ..noun_extractor import NounExtractor
    from ..term_database import TermDatabaseManager
    from .result import TranslationResult


@dataclass(kw_only=True)
class TranslationRunTerms:
    manager: TermDatabaseManager
    config: LLMConfig
    extractor: NounExtractor
    save_terms: Callable[[GeneratedTerms], int]
    in_flight: dict[str, str]
    lock: threading.Lock
    defer_publication: bool

    def seed_existing(
        self,
        all_entries,
        candidates,
        *,
        prepared_names,
        reused_keys,
        repairing: bool,
        progress,
        log,
        stop_event,
        pause_event,
    ) -> ExistingTermSeedResult:
        from ..existing_term_extractor import ExistingTermSeeder, ExistingTermSeedResult, should_seed_existing_terms

        if repairing or self.defer_publication or not getattr(self.config, "retrieval_enabled", True):
            return ExistingTermSeedResult()
        seed_entries = [
            entry for entry in all_entries if entry.identity not in prepared_names and entry.identity not in reused_keys
        ]
        seed_candidates = [entry for entry in candidates if entry.identity not in prepared_names]
        if should_seed_existing_terms(seed_entries, seed_candidates):
            term_progress = [0, 1]

            def _term_progress(current: int, total: int, message: str) -> None:
                term_progress[:] = [current, max(1, total)]
                if progress is not None:
                    progress("terms", current, max(1, total), message)

            try:
                seed_result = ExistingTermSeeder(
                    self.manager,
                    self.extractor,
                    save_terms=self.save_terms,
                    max_tokens_per_batch=self.config.max_tokens_per_batch,
                    model=self.config.model,
                    max_concurrent=self.config.max_concurrent,
                ).seed(
                    seed_entries,
                    progress_callback=_term_progress,
                    stop_event=stop_event,
                    pause_event=pause_event,
                )
            except Exception as exc:
                log(ActivityMessage(f"术语抽取失败，已跳过：{exc}", ActivityKind.DETAIL))
                message = "未能从已有译文提取术语，将继续使用现有术语库。"
                _term_progress(term_progress[1], term_progress[1], message)
                log(ActivityMessage(message, ActivityKind.WARNING))
            else:
                if seed_result.cancelled:
                    log("⏹ 存量译文术语初始化已停止")
                    return seed_result
                if seed_result.error:
                    log(ActivityMessage(f"术语抽取失败：{seed_result.error}", ActivityKind.DETAIL))
                    log(ActivityMessage("术语抽取已中止，将继续使用名称术语和已有术语库。", ActivityKind.WARNING))
                message = (
                    "  存量译文术语: "
                    f"名称 {seed_result.direct_added}，"
                    f"文本 {seed_result.text_added}，"
                    f"冲突 {seed_result.conflicts}，"
                    f"已有 {seed_result.skipped_existing}"
                )
                log(message)
                return seed_result
        elif progress is not None:
            progress("terms", 1, 1, "无需从已有译文初始化术语")

        return ExistingTermSeedResult()

    def publish_names(
        self,
        entries: list,
        id_to_translation: dict[str, str],
        result: TranslationResult,
        lock: threading.Lock,
    ) -> None:
        terms = []
        for entry in entries:
            if ai_entry_id(entry) in id_to_translation:
                translation = id_to_translation[ai_entry_id(entry)]
                original = entry.original
                if valid_term_pair(original, translation):
                    terms.append((original, translation, "auto_name", entry.context or ""))
        if terms:
            accepted = self.save_terms(terms)
            with lock:
                result.new_dynamic_terms += accepted

    def publish_dialogue(
        self,
        entries: list,
        id_to_translation: dict[str, str],
        result: TranslationResult,
        lock: threading.Lock,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        translated_entries = [entry for entry in entries if ai_entry_id(entry) in id_to_translation]
        if not translated_entries:
            return
        from transbridge.application.translation.token_batching import StableContentBatcher
        from transbridge.infra.token_counting import TiktokenContentTokenCounter

        plan = StableContentBatcher(
            TiktokenContentTokenCounter(self.config.model),
            self.config.max_tokens_per_batch,
        ).plan(
            translated_entries,
            key=lambda entry: entry.identity,
            content=lambda entry: (entry.original, id_to_translation[ai_entry_id(entry)]),
        )
        extracted = []
        for batch in plan.batches:
            extracted.extend(
                self.extractor.extract([
                    {"original": entry.original, "translation": id_to_translation[ai_entry_id(entry)]}
                    for entry in batch.items
                ])
            )
        if extracted:
            # Shared writes must see rejected proposals to retain conflict
            # evidence; the writer preserves existing/published authority.
            new_terms = (
                extracted
                if shared_term_pool_for(self.manager) is not None
                else [te for te in extracted if not self.manager.has_term(te.term)]
            )
            if new_terms:
                terms = [(te.term, te.translation, te.source, "") for te in new_terms]
                accepted = self.save_terms(terms)
                with lock:
                    result.new_dynamic_terms += accepted
