# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Run a translation batch and its retries against the current run's candidate journal."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import threading
from typing import TYPE_CHECKING

from transbridge.application.translation.entry_alias import ai_entry_id, ai_entry_key
from transbridge.infra.llm_structured_outputs import LlmStructuredOutputTruncatedError

from ..activity import ActivityKind, ActivityMessage
from .batch_stream import (
    BatchTranslationStream,
    RepetitionDetected as _RepetitionDetected,
    abnormal_translation,
)
from .monitored_request import monitored_chat

if TYPE_CHECKING:
    from transbridge.application.io.identity import EntryKey
    from transbridge.application.translation import LegacyTranslationCandidateSession
    from transbridge.converter.translation_entry_collection import TranslationEntryCollection
    from transbridge.infra.llm_client import LLMClient

    from ..batch_planner import Batch
    from ..prepared_names import PreparedName
    from ..prompt_builder import PromptBuilder
    from .result import TranslationResult
    from .run_terms import TranslationRunTerms


def _retry_groups(remaining, original_count):
    """Retry a partial response together, bisect a wholly unanswered batch."""
    if len(remaining) < original_count:
        return (remaining,)
    middle = len(remaining) // 2
    return remaining[:middle], remaining[middle:]


@dataclass(kw_only=True)
class TranslationBatchRunner:
    client: LLMClient
    builder: PromptBuilder
    session: LegacyTranslationCandidateSession
    max_output_tokens: int
    prepared_names: Mapping[EntryKey, PreparedName]
    terms: TranslationRunTerms

    def run(
        self,
        batch: Batch,
        collection: TranslationEntryCollection,
        result: TranslationResult,
        lock: threading.Lock,
        log_callback: Callable[[str], None] | None = None,
        pause_event: threading.Event | None = None,
        stop_event: threading.Event | None = None,
        stream_callback: Callable[[str], None] | None = None,
        _min_size: int = 1,
        progress_emit: Callable[[], None] | None = None,
        required_terms_by_entry: dict[str, dict[str, str]] | None = None,
        update_terms: bool = True,
    ) -> int:
        from transbridge.converter.context_categories import AUTO_TERM_CONTEXTS

        def _log(line: str):
            if log_callback:
                log_callback(line)

        entries = batch.entries
        if not entries:
            return 0

        update_terms = (
            update_terms and getattr(self.terms.config, "retrieval_enabled", True) and not self.terms.defer_publication
        )
        repair_mode = bool(required_terms_by_entry)
        # ── 精确匹配：原文与术语完全相同的条目直接填充，无需发送给 LLM ──────
        # Conflict repair deliberately goes through the model so every required
        # term can be validated as one atomic single-entry response.
        direct_fill: dict[str, str] = {}  # entry_id → translation
        llm_entries = entries
        key_map_all = {ai_entry_key(e): e for e in entries}
        if not repair_mode:
            from .reuse import report_reuse_failures, select_translation_reuse

            prepared = select_translation_reuse(entries, self.prepared_names, self.terms.manager)
            direct_fill.update(prepared.accepted)
            llm_entries = list(prepared.remaining)
            if prepared.failures:
                with lock:
                    result.failed_entries.extend(prepared.failures)
                    result.failed_count += len(prepared.failures)
                report_reuse_failures(prepared.failures, _log)

        direct_success = 0
        if direct_fill:
            _log(f"  已准备名称或术语精确匹配: {len(direct_fill)} 条直接填充")
            for eid, trans in direct_fill.items():
                orig = key_map_all[eid].original
                orig_disp = orig[:60] + "…" if len(orig) > 60 else orig
                trans_disp = trans[:60] + "…" if len(trans) > 60 else trans
                _log(f"{orig_disp} -> {trans_disp} [直填]")
            accepted = self.accept(direct_fill, collection, result, lock)
            if accepted is None:
                _log(
                    ActivityMessage(
                        "直接填充结果未能保存；请检查磁盘空间和写入权限，处理结束后重试失败条目。", ActivityKind.ERROR
                    )
                )
                direct_fill = {}
            else:
                direct_success = accepted

        if not llm_entries:
            return direct_success

        # ── LLM 翻译剩余条目 ──────────────────────────────────────────────────
        _log(ActivityMessage("  LLM 响应中...", ActivityKind.DETAIL))
        effective_required_terms_by_entry: dict[str, dict[str, str]] = {}

        from .request import translation_request

        _prepare_messages = translation_request(
            manager=self.terms.manager,
            builder=self.builder,
            entries=llm_entries,
            batch_type=batch.batch_type,
            config=self.terms.config,
            shared_terms=self.terms.in_flight,
            terms_lock=self.terms.lock,
            required_terms=required_terms_by_entry,
            effective_required=effective_required_terms_by_entry,
            log=_log,
            stream=stream_callback,
        )

        expected_keys = {ai_entry_key(e) for e in llm_entries}
        key_to_entry = {ai_entry_key(e): e for e in llm_entries}
        stream = BatchTranslationStream(
            {key: entry.original for key, entry in key_to_entry.items()},
            repair_mode=repair_mode,
            log=_log,
            stream=stream_callback,
        )

        def _retry(retry_entries):
            from ..batch_planner import Batch

            self.run(
                Batch(entries=retry_entries, batch_type=batch.batch_type, quest_formid=batch.quest_formid),
                collection,
                result,
                lock,
                log_callback,
                pause_event,
                stop_event,
                stream_callback,
                _min_size,
                progress_emit=progress_emit,
                required_terms_by_entry=required_terms_by_entry,
                update_terms=update_terms,
            )

        def _accept_stream_salvage() -> int:
            if not stream.translations:
                return 0
            accepted = self.accept(stream.translations, collection, result, lock)
            if accepted is None:
                _log(
                    ActivityMessage(
                        "流式暂存结果未能保存；请检查磁盘空间和写入权限，处理结束后重试失败条目。", ActivityKind.ERROR
                    )
                )
                return 0
            for eid, trans in stream.translations.items():
                entry = key_to_entry[eid]
                if progress_emit:
                    progress_emit()
                ctx = entry.context.split("|")[0] if "|" in (entry.context or "") else entry.context
                if update_terms and ctx in AUTO_TERM_CONTEXTS:
                    with self.terms.lock:
                        self.terms.in_flight[entry.original] = trans
            if update_terms and batch.batch_type == "对话":
                salvaged_entries = [key_to_entry[eid] for eid in stream.translations]
                self.terms.publish_dialogue(salvaged_entries, stream.translations, result, lock, _log)
            return accepted

        def _recover_remaining_after_stream_failure(reason: str) -> int:
            accepted = _accept_stream_salvage()
            remaining = [e for e in llm_entries if ai_entry_key(e) not in stream.translations]
            if remaining and len(llm_entries) > _min_size:
                retry_groups = _retry_groups(remaining, len(llm_entries))
                _log(ActivityMessage(f"{len(remaining)} 条{reason}，正在拆分重试，暂时无需操作。", ActivityKind.RETRY))
                for retry_entries in retry_groups:
                    _retry(retry_entries)
            elif remaining:
                _log(
                    ActivityMessage(
                        f"{len(remaining)} 条{reason}；已无法继续拆分，处理结束后可重试失败条目。", ActivityKind.WARNING
                    )
                )
                with lock:
                    for entry in remaining:
                        result.failed_entries.append(f"{ai_entry_id(entry)}: {reason}")
                    result.failed_count += len(remaining)
            return direct_success + accepted

        try:
            response = monitored_chat(
                self.client,
                None,
                self.max_output_tokens,
                pause_event,
                stop_event,
                chunk_callback=stream.feed,
                messages_factory=_prepare_messages,
            )
        except _RepetitionDetected:
            _log(ActivityMessage("检测到模型重复输出，正在尝试修复并拆分重试，暂时无需操作。", ActivityKind.RETRY))
            return _recover_remaining_after_stream_failure("因重复输出未获得有效译文")
        except LlmStructuredOutputTruncatedError:
            _log(
                ActivityMessage(
                    "模型响应超过输出上限，正在保留完整结果并拆分重试缺项，暂时无需操作。", ActivityKind.RETRY
                )
            )
            return _recover_remaining_after_stream_failure("因结构化响应截断未获得译文")
        except Exception as exc:
            err_msg = str(exc)
            _log(
                ActivityMessage(
                    f"{len(llm_entries)} 条模型请求失败；本次未获得有效结果，处理结束后可重试失败条目。",
                    ActivityKind.ERROR,
                )
            )
            with lock:
                # 非截断异常不会接纳尚未通过完整结构化响应验证的流式暂存项。
                for e in llm_entries:
                    result.failed_entries.append(f"{ai_entry_id(e)}: {err_msg}")
                result.failed_count += len(llm_entries)
            return direct_success

        # 兜底解析：仅处理流式阶段未捕获的剩余条目
        remaining_ids = expected_keys - stream.translations.keys()
        fallback_translations = self.builder.parse_translation_response(response, remaining_ids)

        # Reference differences are not response failures. Keep only the
        # existing protection against pathological repeated model output.
        if repair_mode:
            for eid, translation in tuple(fallback_translations.items()):
                if eid in key_to_entry and abnormal_translation(key_to_entry[eid].original, translation):
                    fallback_translations.pop(eid, None)
                    _log(ActivityMessage("模型返回异常重复文本，已拒绝写回", ActivityKind.WARNING))

        # 流式解析已记录完整条目，这里只记录兜底解析得到的译文。
        for eid, trans in fallback_translations.items():
            orig = key_to_entry[eid].original if eid in key_to_entry else eid
            orig_disp = orig[:60] + "…" if len(orig) > 60 else orig
            trans_disp = trans[:60] + "…" if len(trans) > 60 else trans
            _log(f"{orig_disp} -> {trans_disp}")

        # 合并全量翻译结果（供后续 missing/动态术语/对话抽取逻辑使用）
        id_to_translation = {**stream.translations, **fallback_translations}
        missing = expected_keys - id_to_translation.keys()

        halves = ()
        # 有未获得译文且批次可继续拆分 → 对 missing 条目重试
        if missing and len(llm_entries) > _min_size:
            missing_entries = [e for e in llm_entries if ai_entry_key(e) in missing]
            halves = _retry_groups(missing_entries, len(llm_entries))
            if len(halves) == 2:
                _log(
                    ActivityMessage(
                        f"{len(missing)}/{len(llm_entries)} 条未获译文，正在对半拆分重试，暂时无需操作。",
                        ActivityKind.RETRY,
                    )
                )
            else:
                _log(ActivityMessage(f"{len(missing)} 条未获译文，正在单独重试，暂时无需操作。", ActivityKind.RETRY))

        elif missing:
            _log(
                ActivityMessage(
                    f"{len(missing)} 条未获得译文；已无法继续拆分，处理结束后可重试失败条目。", ActivityKind.WARNING
                )
            )
            with lock:
                for eid in sorted(missing):
                    entry = key_to_entry[eid]
                    result.failed_entries.append(f"{ai_entry_id(entry)}: 模型未返回有效译文")
                result.failed_count += len(missing)

        accepted = self.accept(id_to_translation, collection, result, lock)
        success = 0 if accepted is None else accepted
        for _ in stream.translations:
            if progress_emit:
                progress_emit()

        # 自动写入动态术语库（仅 context 属于 AUTO_TERM_CONTEXTS 的条目，直接填充的来源已在术语库中）
        auto_term_entries = [
            e
            for e in llm_entries
            if (e.context.split("|")[0] if "|" in (e.context or "") else e.context) in AUTO_TERM_CONTEXTS
        ]
        if accepted is not None and update_terms and auto_term_entries:
            self.terms.publish_names(auto_term_entries, id_to_translation, result, lock)

        # 从对话批次抽取专有名词
        if accepted is not None and update_terms and batch.batch_type == "对话" and id_to_translation:
            self.terms.publish_dialogue(llm_entries, id_to_translation, result, lock, _log)

        for half in halves:
            _retry(half)
        return success + direct_success

    def accept(
        self,
        id_to_translation: dict[str, str],
        collection: TranslationEntryCollection,
        result: TranslationResult,
        lock: threading.Lock,
    ) -> int | None:
        try:
            with lock:
                accepted = self.session.accept(id_to_translation, collection)
                result.success_count += accepted.accepted
        except Exception as exc:
            with lock:
                for entry_id in id_to_translation:
                    result.failed_entries.append(f"{entry_id}: 候选结果持久化失败：{exc}")
                result.failed_count += len(id_to_translation)
            return None
        return accepted.accepted
