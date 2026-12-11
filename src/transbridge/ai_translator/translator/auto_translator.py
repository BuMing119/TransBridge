# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
自动翻译主控器。

AutoTranslator.translate() 驱动整个翻译流程：
  1. 批次规划
  2. 按轮次依序执行批次翻译（轮次间刷新术语库）
  3. 将结果写回集合（stage=2，表示AI翻译待审核）
  4. 专有名词批次完成后自动写入动态术语库
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import nullcontext
from pathlib import Path
import secrets
import threading
import time
from typing import TYPE_CHECKING

from transbridge.application.io.identity import EntryKey
from transbridge.application.io.stage_policy import DEFAULT_STAGE_POLICY
from transbridge.application.translation.entry_alias import ai_entry_key
from transbridge.application.translation.workload_models import TranslationInput
from transbridge.infra.llm_request_config import resolve_output_tokens

from ..generated_term_writer import GeneratedTerms, GeneratedTermWriter, TerminologyAccess
from ..translation_entry_outcomes import (
    build_translation_entry_outcomes,
    committed_entry_keys,
)
from .batch_runner import TranslationBatchRunner
from .config import TranslatorConfig
from .result import TranslationResult
from .run_terms import TranslationRunTerms


def _select_stage_candidates(candidates: list, *, overwrite: bool) -> list:
    """Apply workflow targeting first, then the shared discrete Stage policy."""
    selected = candidates
    if not overwrite:
        selected = [entry for entry in selected if not entry.translation or entry.stage == 0]
    return [
        entry
        for entry in selected
        if entry.original.strip()
        and DEFAULT_STAGE_POLICY.allows_ai(entry.stage, entry.translation, original=entry.original)
    ]


def _select_post_process_candidates(entries: list, target_entry_ids: list[str] | None) -> list:
    """Keep post-processing inside the same automatic-edit policy as translation."""
    target_set = None if target_entry_ids is None else set(target_entry_ids)
    return [
        entry
        for entry in entries
        if entry.original.strip()
        and entry.translation
        and (target_set is None or ai_entry_key(entry) in target_set)
        and DEFAULT_STAGE_POLICY.allows_ai(entry.stage, entry.translation, original=entry.original)
    ]


if TYPE_CHECKING:
    from transbridge.ai_translator.prepared_names import PreparedName
    from transbridge.ai_translator.project_terminology_adapter import ProjectTerminologyAdapter
    from transbridge.ai_translator.term_database import TermDatabaseManager
    from transbridge.application.terminology.effective import TerminologyLookupContext
    from transbridge.application.translation.ai_request_budget import AiRequestBudget
    from transbridge.application.translation.draft_reuse import CommittedDraftTranslations
    from transbridge.converter.translation_entry import TranslationEntry
    from transbridge.converter.translation_entry_collection import TranslationEntryCollection
    from transbridge.infra.llm_client import LLMClient


class AutoTranslator:
    def __init__(
        self,
        config: TranslatorConfig,
        paratranz_client=None,
        project_id: int | None = None,
        shared_in_flight_terms: dict | None = None,
        shared_in_flight_lock: threading.Lock | None = None,
        candidate_checkpoint=None,
        run_id_factory: Callable[[], str] | None = None,
        llm_client: LLMClient | None = None,
        term_llm_client: LLMClient | None = None,
        llm_client_wrapper: Callable[[LLMClient], LLMClient] | None = None,
        term_llm_client_wrapper: Callable[[LLMClient], LLMClient] | None = None,
        request_budget: AiRequestBudget | None = None,
        effective_terminology: ProjectTerminologyAdapter | None = None,
        terminology_context: TerminologyLookupContext | None = None,
        legacy_term_filter: object | None = None,
        term_snapshot_observer: Callable[[object], None] | None = None,
        term_update_observer: Callable[[object, list], None] | None = None,
        terminology_access: TerminologyAccess | None = None,
        shared_term_pool=None,
        generated_term_plugin_id: str | None = None,
        request_lane: str | None = None,
        batch_executor=None,
        prepared_names: Mapping[EntryKey, PreparedName] | None = None,
        defer_generated_terms: bool = False,
        committed_draft: CommittedDraftTranslations | None = None,
        postprocess_identity: str | None = None,
        postprocess_settings: str | None = None,
        postprocess_root: Path | None = None,
        postprocess_proofread_checkpoint=None,
        terminology_write_access: TerminologyAccess | None = None,
        reference_store=None,
        reference_source: str | None = None,
    ):
        from transbridge.application.translation.draft_reuse import CommittedDraftTranslations

        self._cfg = config
        self._max_output_tokens = resolve_output_tokens(
            getattr(config.llm_config, "provider", ""), config.llm_config.max_output_tokens
        )
        self._paratranz_client = paratranz_client
        self._project_id = project_id
        self._candidate_checkpoint_port = candidate_checkpoint
        self._term_snapshot_observer = term_snapshot_observer
        self._term_update_observer = term_update_observer
        self._terminology_access = terminology_access or nullcontext
        self._run_id_factory = run_id_factory or (lambda: f"translation-{secrets.token_hex(16)}")
        self._request_lane = request_lane
        self._batch_executor = batch_executor
        self._prepared_names = dict(prepared_names or {})
        self._defer_generated_terms = defer_generated_terms
        self._committed_draft = committed_draft or CommittedDraftTranslations()
        self._postprocess_identity = postprocess_identity
        self._postprocess_settings = postprocess_settings
        self._postprocess_root = postprocess_root
        self._postprocess_proofread_checkpoint = postprocess_proofread_checkpoint

        from transbridge.ai_translator.batch_planner import BatchPlanner
        from transbridge.ai_translator.prompt_builder import PromptBuilder
        from transbridge.ai_translator.term_database import TermDatabaseManager
        from transbridge.application.translation.ai_request_budget import AiRequestBudget
        from transbridge.infra.llm_client import create_llm_client
        from transbridge.infra.llm_reasoning import ReasoningIntent, with_reasoning_intent

        raw_delegate = llm_client or create_llm_client(config.llm_config)
        delegate = with_reasoning_intent(raw_delegate, config.llm_config, ReasoningIntent.PREFER_DIRECT)
        self._raw_llm = delegate
        self._raw_term_llm = (
            delegate
            if term_llm_client is None or term_llm_client is raw_delegate
            else with_reasoning_intent(term_llm_client, config.llm_config, ReasoningIntent.PREFER_DIRECT)
        )
        self._llm_client_wrapper = llm_client_wrapper
        self._term_llm_client_wrapper = term_llm_client_wrapper
        self._request_budget = request_budget or AiRequestBudget(getattr(config.llm_config, "max_concurrent", 1))
        self._builder = PromptBuilder(
            game_profile=config.llm_config.game_profile,
            target_lang=config.llm_config.target_lang,
        )
        self._term_mgr = TermDatabaseManager(
            config=config.llm_config,
            esp_path=config.esp_path,
            paratranz_client=paratranz_client,
            project_id=project_id,
            effective_loader=effective_terminology,
            terminology_context=terminology_context,
            legacy_term_filter=legacy_term_filter,
            shared_term_pool=shared_term_pool,
            generated_term_plugin_id=generated_term_plugin_id,
            reference_store=reference_store,
            reference_source=reference_source,
        )
        self._term_writer = GeneratedTermWriter(self._term_mgr, access=terminology_write_access or terminology_access)
        self._planner = BatchPlanner(
            max_tokens_per_batch=config.llm_config.max_tokens_per_batch,
            model=getattr(config.llm_config, "model", ""),
        )

        # In-flight 术语缓存：并发批次间实时共享的术语
        # key: term (str), value: translation (str)
        # 支持外部注入以实现多插件间共享
        self._shared_in_flight = (
            (shared_in_flight_terms, shared_in_flight_lock)
            if shared_in_flight_terms is not None and shared_in_flight_lock is not None
            else None
        )

    def _run_terms(self, extractor) -> TranslationRunTerms:
        in_flight, terms_lock = self._shared_in_flight or ({}, threading.Lock())
        return TranslationRunTerms(
            manager=self._term_mgr,
            config=self._cfg.llm_config,
            extractor=extractor,
            save_terms=self._save_generated_terms,
            in_flight=in_flight,
            lock=terms_lock,
            defer_publication=self._defer_generated_terms,
        )

    def _batch_runner(self, *, client, terms, session) -> TranslationBatchRunner:
        return TranslationBatchRunner(
            client=client,
            builder=self._builder,
            session=session,
            max_output_tokens=self._max_output_tokens,
            prepared_names=self._prepared_names,
            terms=terms,
        )

    def translate(
        self,
        collection: TranslationEntryCollection,
        target_entry_ids: list[str] | None,
        progress_callback: Callable[[int, int, str, int, int, int], None],
        stop_event: threading.Event,
        pause_event: threading.Event | None = None,
        log_callback: Callable[[int, str], None] | None = None,
        stream_callback: Callable[[int, str], None] | None = None,
        stage_progress_callback: Callable[[str, int, int, str], None] | None = None,
        *,
        strict_target_scope: bool = False,
        term_repair_requirements: dict[str, dict[str, str]] | None = None,
    ) -> TranslationResult:
        """
        progress_callback(current, total, message, success_count, failed_count, new_terms)
        log_callback(batch_idx, line)  — batch_idx=-1 为轮次级消息，>=0 为批次专属消息
        stream_callback(chunk) — LLM 流式响应片段回调，可为 None
        stage_progress_callback(stage, current, total, message) — 术语准备、后处理与结果收尾阶段进度
        pause_event: set=运行中，clear=暂停中（wait() 会阻塞直到 set）
        """
        result = TranslationResult()
        t_total_start = time.perf_counter()

        # One run owns one request budget.  Logging wrappers sit outside the
        # limiter so queued calls still receive stable call identities while
        # only admitted calls reach the provider.
        from transbridge.ai_translator.noun_extractor import NounExtractor
        from transbridge.infra.limited_llm_client import LimitedLLMClient

        def _limited(client: LLMClient, stage: str) -> LLMClient:
            if isinstance(client, LimitedLLMClient):
                if client.budget is not self._request_budget:
                    raise ValueError("pre-limited LLM client belongs to a different AI request budget")
                return client
            return LimitedLLMClient(
                client,
                self._request_budget,
                cancel_event=stop_event,
                pause_event=pause_event,
                lane_key=(self._request_lane or self._cfg.esp_path, stage),
            )

        translation_client = _limited(self._raw_llm, "translation")
        if self._llm_client_wrapper is not None:
            translation_client = self._llm_client_wrapper(translation_client)
        if self._raw_term_llm is self._raw_llm and self._term_llm_client_wrapper is None:
            term_client = translation_client
        else:
            term_client = _limited(self._raw_term_llm, "terms")
            if self._term_llm_client_wrapper is not None:
                term_client = self._term_llm_client_wrapper(term_client)
        extractor = NounExtractor(
            term_client,
            self._builder,
            max_output_tokens=self._max_output_tokens,
        )

        # 筛选待翻译词条
        all_entries = list(collection)
        if target_entry_ids is not None:
            id_set = set(target_entry_ids)
            candidates = [e for e in all_entries if ai_entry_key(e) in id_set]
        else:
            candidates = all_entries

        reused_keys = self._committed_draft.keys
        self._committed_draft.require_current(collection, {entry.identity for entry in candidates})
        candidates = _select_stage_candidates(
            [entry for entry in candidates if entry.identity not in reused_keys], overwrite=self._cfg.overwrite
        )

        if not candidates and not reused_keys:
            return result
        new_reused_count = len(reused_keys)
        result.success_count += new_reused_count

        from transbridge.application.translation import (
            FilesystemTranslationCheckpointPort,
            LegacyTranslationCandidateSession,
        )
        from transbridge.application.translation.workload_models import (
            canonical_hash,
            translation_input_fingerprint,
        )

        run_id = self._run_id_factory()

        max_workers = self._cfg.llm_config.max_concurrent

        # Request concurrency controls admission only; it never changes batch boundaries.
        plan = self._planner.plan(candidates)
        all_batches = plan.all_batches()
        total_batches = len(all_batches)
        total_entries = sum(len(b.entries) for b in all_batches) + new_reused_count

        if total_batches == 0 and not reused_keys:
            return result

        def _log(line: str, idx: int = -1):
            if log_callback:
                log_callback(idx, line)

        # 主动加载术语库并记录各来源情况
        with self._terminology_access():
            self._term_mgr.load_all()
            if self._term_snapshot_observer is not None:
                self._term_snapshot_observer(self._term_mgr)
        for source, count, err in self._term_mgr.get_load_log():
            if err:
                _log(f"⚠ 术语来源 [{source}] 加载失败: {err}")
            else:
                _log(f"  术语来源 [{source}]: {count} 条")

        terms = self._run_terms(extractor)
        seed = terms.seed_existing(
            all_entries,
            candidates,
            prepared_names=self._prepared_names,
            reused_keys=reused_keys,
            repairing=bool(term_repair_requirements),
            progress=stage_progress_callback,
            log=_log,
            stop_event=stop_event,
            pause_event=pause_event,
        )
        if seed.cancelled:
            return result
        result.new_dynamic_terms += seed.added_count
        # Historical terminology conflicts are reference findings for post-processing.
        # They must not expand the translation scope or schedule forced retranslations.
        if seed.conflict_records or term_repair_requirements:
            _log("术语差异将在后处理/综合校对中评估，不执行译前强制重翻")
        translation_inputs = self._committed_draft.inputs + tuple(
            _translation_input(entry, self._term_mgr) for entry in candidates
        )

        from ..prepared_names import prepared_names_spec

        spec_fingerprint = canonical_hash({
            "run_id": run_id,
            "config_revision": self._cfg.llm_config.config_revision,
            "provider": self._cfg.llm_config.provider,
            "base_url": self._cfg.llm_config.base_url,
            "model": self._cfg.llm_config.model,
            "target_lang": self._cfg.llm_config.target_lang,
            "scope": [entry.entry_key.to_dict() for entry in translation_inputs],
            "terminology_policy": "advisory-v1",
            **prepared_names_spec(self._prepared_names, defer_generated_terms=self._defer_generated_terms),
            **self._committed_draft.spec(),
        })
        candidate_port = self._candidate_checkpoint_port
        if candidate_port is None:
            checkpoint_root = (
                Path(self._cfg.llm_config.get_ai_translator_dir(Path(self._cfg.esp_path).stem)) / "runtime-v2"
            )
            candidate_port = FilesystemTranslationCheckpointPort(checkpoint_root)
        session = LegacyTranslationCandidateSession(
            run_id=run_id,
            owner_id="legacy-auto-translator",
            spec_fingerprint=spec_fingerprint,
            input_fingerprint=translation_input_fingerprint(translation_inputs),
            checkpoint=candidate_port,
            provider=self._cfg.llm_config.provider,
            model=self._cfg.llm_config.model,
        )

        runner = self._batch_runner(client=translation_client, terms=terms, session=session)
        from .rounds import TranslationRoundExecution, run_translation_rounds

        rounds = TranslationRoundExecution(
            runner=runner,
            collection=collection,
            result=result,
            total_entries=total_entries,
            progress_callback=progress_callback,
            log_callback=log_callback,
            stream_callback=stream_callback,
            stop_event=stop_event,
            pause_event=pause_event,
        )
        rounds.admit_reuse(all_batches, stage_progress_callback=stage_progress_callback, log=_log)
        run_translation_rounds(
            plan,
            completed_fingerprints=rounds.completed,
            operation=rounds.run_batch,
            max_workers=max_workers + self._request_budget.max_preparing,
            executor=self._batch_executor,
            lane_key=self._request_lane or self._cfg.esp_path,
            stop_event=stop_event,
            pause_event=pause_event,
            log=_log,
        )

        commit = None
        post_process_commit = None
        required_phases = None
        if not stop_event.is_set():
            if stage_progress_callback is not None:
                stage_progress_callback("commit_translation", 0, 1, "正在整理翻译结果")
            from transbridge.application.contracts import OperationOutcome, RequestContext
            from transbridge.application.io.publish import ImmediateCommitGuard

            accepted_count = result.success_count
            commit = session.commit(
                collection,
                RequestContext(
                    "legacy-auto-translator",
                    run_id=run_id,
                    permissions=frozenset({"entry.translation.write", "entry.stage.write"}),
                ),
                ImmediateCommitGuard(run_id, active=lambda: not stop_event.is_set()),
            )
            commit = self._committed_draft.include_in_commit(commit, collection)
            if commit.outcome in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
                result.success_count = commit.counts.succeeded + commit.counts.skipped
                result.failed_count += commit.counts.failed
            else:
                result.success_count = 0
                result.failed_count += accepted_count
            result.failed_entries.extend(
                f"{diagnostic.code}: {diagnostic.message}" for diagnostic in commit.diagnostics
            )
            if stage_progress_callback is not None:
                stage_progress_callback("commit_translation", 1, 1, "翻译结果已整理")

        report_scope_ids = {
            entry.entry_key.serialize() if entry.entry_key.original is not None else entry.entry_key.local_key
            for entry in translation_inputs
        }
        for completed_batch in rounds.completed:
            report_scope_ids.update(completed_batch)
        report_entries = _select_post_process_candidates(list(collection), sorted(report_scope_ids))
        committed_keys = committed_entry_keys(commit)
        report_entries = [entry for entry in report_entries if entry.identity in committed_keys]

        # ── 后处理：质量检查 ─────────────────────────────────────────────────────
        if (
            not stop_event.is_set()
            and result.success_count > 0
            and getattr(self._cfg.llm_config, "enable_post_process", True)
        ):
            _log("\n── 开始质量检查 ──")
            from transbridge.application.contracts import OperationOutcome
            from transbridge.application.translation.postprocess_progress import PostProcessProgress

            from ..post_processor.translation_review import execute_translation_review, translation_review_stages

            if report_entries:
                stages = tuple(
                    translation_review_stages(
                        self._cfg.llm_config,
                        client=translation_client,
                        term_manager=self._term_mgr,
                        max_output_tokens=self._max_output_tokens,
                        progress=PostProcessProgress(stage_progress_callback, _log),
                        proofread_checkpoint=self._postprocess_proofread_checkpoint,
                    )
                )
                required_phases = tuple(name for name, _ in stages)
                execution = execute_translation_review(
                    stages,
                    inputs=tuple(_translation_input(entry, self._term_mgr) for entry in report_entries),
                    collection=collection,
                    run_id=run_id,
                    model=self._cfg.llm_config.model,
                    checkpoint_root=self._postprocess_root,
                    identity=self._postprocess_identity,
                    settings=self._postprocess_settings,
                    is_cancelled=stop_event.is_set,
                )
                pp_result = execution.report_result.value
                post_process_commit = execution.commit_result
                result.post_process_result = execution.report_snapshot
                if pp_result is None:
                    codes = ", ".join(item.code for item in execution.report_result.diagnostics)
                    result.failed_entries.append(f"后处理失败: {codes or 'POSTPROCESS_FAILED'}")
                else:
                    _log(f"质量检查完成：检查 {pp_result.input_count} 条")
                    _log(f"  发现问题：{pp_result.issue_count} 个")
                    if execution.commit_result is not None and execution.commit_result.outcome not in {
                        OperationOutcome.COMPLETED,
                        OperationOutcome.PARTIAL,
                    }:
                        result.failed_entries.extend(
                            f"{diagnostic.code}: {diagnostic.message}"
                            for diagnostic in execution.commit_result.diagnostics
                        )
            else:
                _log("无可检查的条目")

        elif not stop_event.is_set() and result.success_count > 0:
            _log("\n── 质量检查已跳过（用户设置）──")

        from transbridge.application.translation import build_translation_report_snapshot

        if not stop_event.is_set() and stage_progress_callback is not None:
            stage_progress_callback("finalize", 0, 1, "正在生成结果报告")
        candidate_checkpoint = candidate_port.load(run_id)
        result.entry_outcomes = build_translation_entry_outcomes(
            translation_inputs,
            collection,
            started=rounds.started,
            finished=rounds.finished,
            accepted=reused_keys
            | ({item.entry_key for item in candidate_checkpoint.candidates} if candidate_checkpoint else set()),
            commit_result=commit,
            cancelled=stop_event.is_set(),
            failures=result.failed_entries,
            post_process_enabled=getattr(self._cfg.llm_config, "enable_post_process", True),
            required_phases=required_phases,
            post_process_snapshot=result.post_process_result,
            post_process_commit=post_process_commit,
        )
        result.post_process_result = build_translation_report_snapshot(
            result,
            report_entries,
            run_id=run_id,
            cancelled=stop_event.is_set(),
            before_text_by_key={entry.entry_key: entry.translation for entry in translation_inputs},
        )

        if not stop_event.is_set() and stage_progress_callback is not None:
            stage_progress_callback("finalize", 1, 1, "结果报告已生成")
        _log(f"\n总耗时: {time.perf_counter() - t_total_start:.2f}s")
        return result

    def _save_generated_terms(self, terms: GeneratedTerms) -> int:
        return self._term_writer.save(terms, observer=self._term_update_observer)


def _translation_input(entry: TranslationEntry, term_manager: TermDatabaseManager | None) -> TranslationInput:
    return TranslationInput(
        entry.identity,
        entry.revision,
        entry.original,
        entry.translation,
        entry.stage,
        entry.context or "",
        _terminology_plugin_id(term_manager, entry),
    )


def _terminology_plugin_id(term_manager: object | None, entry: object) -> str | None:
    if term_manager is None:
        return None
    uses_project_context = getattr(term_manager, "uses_project_context", None)
    if callable(uses_project_context) and not uses_project_context():
        return None
    lookup = getattr(term_manager, "lookup_context_for_entry", None)
    if not callable(lookup):
        return None
    context = lookup(entry)
    plugin_id = None if context is None else getattr(context, "plugin_id", None)
    return plugin_id if isinstance(plugin_id, str) and plugin_id.strip() else None
