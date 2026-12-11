# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
后处理主控器，协调各检查器执行。

五阶段流程：
1. 检测（Checker）- 发现问题
2. 修复（LLMRefiner）- 修复问题
3. 润色（LLMPolisher）- 润色优化
4. 裁决（LLMArbiter）- 判定pass/reject/pending
5. 执行（Action）- 更新条目stage
"""

from collections.abc import Callable, Iterator
from dataclasses import replace
from functools import partial
import threading
import time
from typing import TYPE_CHECKING

from transbridge.application.security.diagnostic_logging import client_diagnostic_redactor, diagnostic_exception_text
from transbridge.application.translation.batch_execution import wait_until_runnable
from transbridge.application.translation.entry_alias import ai_entry_id, ai_entry_key
from transbridge.infra.token_counting import TiktokenContentTokenCounter

from ..activity import ActivityKind, ActivityMessage
from .arbitration_rules import decide_without_arbiter
from .base import BaseChecker, PostProcessIssue, PostProcessResult
from .batch_execution import run_review_batches
from .config import PostProcessorConfig as PostProcessorConfig
from .consistency_checker import ConsistencyChecker
from .decision_writeback import PostProcessExecutionResult as PostProcessExecutionResult, apply_decisions
from .format_validator import FormatValidator
from .quality_gate import QualityGateChecker
from .review_batches import ReviewBatchPlanner
from .review_decision import ArbitrationContext, substantive_errors
from .strict_execution_evidence import StrictExecutionEvidence

if TYPE_CHECKING:
    from ...converter.translation_entry import TranslationEntry
    from ...converter.translation_entry_collection import TranslationEntryCollection
    from ..llm_client import LLMClient
    from ..term_database import TermDatabaseManager
    from .llm_arbiter import ArbiterDecision
    from .llm_refiner import RefineResult
    from .polisher import PolishResult


def default_detection_checkers(
    config: PostProcessorConfig, *, term_manager: "TermDatabaseManager | None", llm_client: "LLMClient | None"
) -> Iterator[tuple[str, BaseChecker]]:
    """Yield the enabled detection phases and their checkers in review order."""
    if config.enable_consistency_check:
        yield "consistency", ConsistencyChecker(term_manager)
    if config.enable_format_validation:
        yield "format", FormatValidator()
    if config.enable_quality_gate and llm_client:
        yield (
            "quality_gate",
            QualityGateChecker(
                llm_client=llm_client,
                term_manager=term_manager,
                batch_size=config.quality_gate_batch_size,
                game_profile=config.game_profile,
                target_lang=config.target_lang,
                max_output_tokens=config.max_output_tokens,
            ),
        )


class PostProcessor:
    """
    后处理主控器。

    五阶段流程：
    1. 检测：ConsistencyChecker, FormatValidator, QualityGateChecker
    2. 修复：LLMRefiner（修复问题）
    3. 润色：LLMPolisher（可选，提升质量）
    4. 裁决：LLMArbiter（pass/reject/pending）
    5. 执行：根据裁决结果更新条目
    """

    def __init__(self, config: PostProcessorConfig | None = None, *, token_counter=None):
        """
        初始化后处理器。

        Args:
            config: 后处理器配置
        """
        self._config = config or PostProcessorConfig()
        self._checkers: list[BaseChecker] = []
        self._refiner = None
        self._polisher = None
        self._arbiter = None
        self._llm_client: LLMClient | None = None
        self._batch_planner = ReviewBatchPlanner(
            self._config, token_counter or TiktokenContentTokenCounter(self._config.model)
        )

    def register_checker(self, checker: BaseChecker) -> None:
        """
        注册自定义检查器。

        Args:
            checker: 检查器实例
        """
        self._checkers.append(checker)

    def register_default_checkers(
        self,
        term_manager: "TermDatabaseManager | None" = None,
        llm_client: "LLMClient | None" = None,
        arbitration_llm_client: "LLMClient | None" = None,
    ) -> None:
        """
        注册默认检查器集合（检测器 + 修复者 + 裁决者）。

        Args:
            term_manager: TermDatabaseManager 实例
            llm_client: LLMClient 实例（检测、修复和润色需要）
            arbitration_llm_client: 可选的裁决专用客户端；未提供时复用 llm_client
        """
        self._llm_client = llm_client
        # ── 阶段1: 检测器 ─────────────────────────────────────────────────
        for _, checker in default_detection_checkers(self._config, term_manager=term_manager, llm_client=llm_client):
            self.register_checker(checker)

        # ── 阶段2a: 修复者（LLMRefiner）───────────────────────────────────
        if self._config.enable_refinement and llm_client:
            from .llm_refiner import LLMRefiner

            self._refiner = LLMRefiner(
                llm_client=llm_client,
                term_manager=term_manager,
                game_profile=self._config.game_profile,
                target_lang=self._config.target_lang,
                max_output_tokens=self._config.max_output_tokens,
            )

        # ── 阶段2b: 润色者（LLMPolisher）───────────────────────────────────
        if self._config.enable_polish and llm_client:
            from .polisher import LLMPolisher

            self._polisher = LLMPolisher(
                llm_client=llm_client,
                term_manager=term_manager,
                game_profile=self._config.game_profile,
                target_lang=self._config.target_lang,
                polish_level=self._config.polish_level,
                max_output_tokens=self._config.max_output_tokens,
            )

        # ── 阶段3: 裁决者（LLMArbiter）────────────────────────────────────
        if self._config.enable_llm_arbitration and llm_client:
            from .llm_arbiter import LLMArbiter

            self._arbiter = LLMArbiter(
                llm_client=arbitration_llm_client or llm_client,
                game_profile=self._config.game_profile,
                target_lang=self._config.target_lang,
                strict_mode=self._config.strict_arbitration,
                max_output_tokens=self._config.max_output_tokens,
            )

    def process(self, collection: "TranslationEntryCollection") -> PostProcessResult:
        """
        对整个集合执行后处理。

        Args:
            collection: 翻译条目集合

        Returns:
            后处理结果
        """
        entries = list(collection)
        return self.process_entries(entries)

    def process_entries(
        self,
        entries: list["TranslationEntry"],
        progress_callback=None,
        stop_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
        max_workers: int = 1,
        log_callback: Callable[[str], None] | None = None,
        apply_changes: bool = True,
    ) -> PostProcessResult:
        """
        对指定条目执行后处理（五阶段流程）。

        Args:
            entries: 待处理的条目列表
            progress_callback: 进度回调函数 (phase, current, total, message)
            stop_event: 停止事件
            pause_event: 暂停事件（clear=暂停，set=运行）
            max_workers: 并发线程数
            log_callback: 日志回调
            apply_changes: 是否把裁决结果写入传入条目；候选预览应传 False

        Returns:
            后处理结果
        """
        result = PostProcessResult(total_checked=len(entries))
        evidence = StrictExecutionEvidence(entries)
        finished = False
        entry_id_by_alias = {
            alias: ai_entry_id(entry)
            for entry in entries
            for alias in {str(ai_entry_id(entry)), str(ai_entry_key(entry))}
        }

        def _canonical_issue(issue: PostProcessIssue) -> PostProcessIssue:
            entry_id = entry_id_by_alias.get(str(issue.entry_id), str(issue.entry_id))
            return issue if issue.entry_id == entry_id else replace(issue, entry_id=entry_id)

        def _canonical_results(values: dict) -> dict:
            return {entry_id_by_alias.get(str(entry_id), str(entry_id)): value for entry_id, value in values.items()}

        def _progress(phase: str, current: int, total: int, message: str = ""):
            if progress_callback:
                progress_callback(phase, current, total, message)

        def _log(line: str):
            if log_callback:
                log_callback(line)

        def _should_stop() -> bool:
            return stop_event is not None and stop_event.is_set()

        def _wait_if_paused() -> bool:
            """等待暂停恢复，返回 True 表示需要停止。"""
            if pause_event is not None and not pause_event.is_set():
                _log("⏸ 后处理已暂停")
                if not wait_until_runnable(pause_event, stop_event):
                    return True
                _log("▶ 后处理已恢复")
            return _should_stop()

        run_batches = partial(
            run_review_batches, max_workers=max_workers, stop_requested=lambda: _should_stop() or _wait_if_paused()
        )

        def batch_failed(phase, label, service, entries, error):
            safe_error = client_diagnostic_redactor(getattr(service, "_llm", self._llm_client)).redact_text(
                diagnostic_exception_text(error)
            )
            evidence.fail(phase, entries, safe_error)
            _log(ActivityMessage(f"本批{label}未完成；请在任务结果中查看需复核条目。", ActivityKind.WARNING))

        # 启动 LLM 监控线程（在 LLM 调用期间实时响应暂停/停止）
        monitor_done: threading.Event | None = None
        if self._llm_client and (stop_event is not None or pause_event is not None):
            monitor_done = threading.Event()

            def _monitor():
                while not monitor_done.is_set():
                    if stop_event and stop_event.is_set():
                        self._llm_client.cancel()
                    if pause_event and not pause_event.is_set():
                        self._llm_client.cancel()
                    time.sleep(0.05)

            t = threading.Thread(target=_monitor, daemon=True)
            t.start()

        try:
            # ── 阶段1: 检测 ────────────────────────────────────────────────────
            _progress("detect", 0, len(entries), "开始检测...")

            issues_by_entry: dict[str, list[PostProcessIssue]] = {}

            # 先执行本地检查器（ConsistencyChecker、FormatValidator 等）
            for checker in self._checkers:
                if isinstance(checker, QualityGateChecker):
                    continue  # QualityGate 稍后并发执行
                phase = type(checker).__name__
                evidence.require(phase, entries)
                if isinstance(checker, ConsistencyChecker):
                    issues = checker.check_batch(entries)
                    evidence.complete(phase, entries)
                else:
                    issues = []
                    for entry in entries:
                        if _should_stop():
                            break
                        issues.extend(checker.check(entry))
                        evidence.complete(phase, (entry,))
                    if _wait_if_paused():
                        break

                for issue in issues:
                    result.add_issue(_canonical_issue(issue))

            # QualityGate 并发执行
            qg_checker = None
            for checker in self._checkers:
                if isinstance(checker, QualityGateChecker):
                    qg_checker = checker
                    break

            if self._config.enable_quality_gate:
                evidence.require("quality_gate", entries)
            if qg_checker and not _should_stop():
                qg_batches = self._batch_planner.quality_gate(entries)
                qg_completed = 0

                def accept_quality_batch(batch, issues):
                    nonlocal qg_completed
                    evidence.complete("quality_gate", batch)
                    for issue in issues:
                        result.add_issue(_canonical_issue(issue))
                    qg_completed += len(batch)
                    _progress("detect", qg_completed, len(entries), f"质量检测 {qg_completed}/{len(entries)}")

                run_batches(
                    qg_batches,
                    qg_checker.check_batch,
                    accept=accept_quality_batch,
                    fail=lambda batch, error: batch_failed("quality_gate", "质量检查", qg_checker, batch, error),
                )
            issues_by_entry = self._group_issues_by_entry(result.issues)

            _progress("detect", len(entries), len(entries), f"检测完成，发现 {len(result.issues)} 个问题")

            if _should_stop():
                return result

            # ── 阶段2a: 修复 ────────────────────────────────────────────────────
            refine_results: dict[str, RefineResult] = {}

            entries_to_refine = [entry for entry in entries if ai_entry_id(entry) in issues_by_entry]
            if self._config.enable_refinement:
                evidence.require("refine", entries_to_refine)
            evidence.accept_results("refine", refine_results, "refined_translation")

            if self._refiner and issues_by_entry and not _should_stop():
                total = len(entries_to_refine)

                if total > 0:
                    _progress("refine", 0, total, f"开始修复 {total} 个条目...")
                    batches = self._batch_planner.refinement(entries_to_refine, issues_by_entry)
                    refined_count = 0

                    def refine_batch(batch):
                        batch_issues = {ai_entry_id(e): issues_by_entry.get(ai_entry_id(e), []) for e in batch}
                        return self._refiner.refine_batch(batch, batch_issues)

                    def accept_refinement(batch, values):
                        nonlocal refined_count
                        values = _canonical_results(values)
                        refine_results.update(values)
                        evidence.accept_results("refine", values, "refined_translation")
                        refined_count += len(batch)
                        _progress("refine", refined_count, total, f"已修复 {refined_count}/{total}")

                    run_batches(
                        batches,
                        refine_batch,
                        accept=accept_refinement,
                        fail=lambda batch, error: batch_failed("refine", "精修", self._refiner, batch, error),
                    )
            if _should_stop():
                return result

            # ── 阶段2b: 润色 ────────────────────────────────────────────────────
            polish_results: dict[str, PolishResult] = {}

            if self._config.enable_polish:
                entries_to_polish = self._select_entries_for_polish(entries, issues_by_entry, refine_results)
                evidence.require("polish", entries_to_polish)
            evidence.accept_results("polish", polish_results, "polished_translation")

            if self._polisher and self._config.enable_polish and not _should_stop():
                entries_to_polish = [
                    replace(
                        entry,
                        translation=refine_results[ai_entry_id(entry)].refined_translation,
                    )
                    if ai_entry_id(entry) in refine_results and refine_results[ai_entry_id(entry)].refined_translation
                    else entry
                    for entry in entries_to_polish
                ]
                total = len(entries_to_polish)

                if total > 0:
                    _progress("polish", 0, total, f"开始润色 {total} 个条目...")
                    batches = self._batch_planner.polish(entries_to_polish)
                    polished_count = 0

                    def polish_batch(batch):
                        from .polisher import LLMPolisher

                        if isinstance(self._polisher, LLMPolisher):
                            return self._polisher.polish_batch(batch, reviews=refine_results)
                        return self._polisher.polish_batch(batch)

                    def accept_polish(batch, values):
                        nonlocal polished_count
                        values = _canonical_results(values)
                        polish_results.update(values)
                        evidence.accept_results("polish", values, "polished_translation")
                        polished_count += len(batch)
                        _progress("polish", polished_count, total, f"已润色 {polished_count}/{total}")

                    run_batches(
                        batches,
                        polish_batch,
                        accept=accept_polish,
                        fail=lambda batch, error: batch_failed("polish", "润色", self._polisher, batch, error),
                    )
            if _should_stop():
                return result

            # ── 阶段3: 裁决 ────────────────────────────────────────────────────
            decisions: dict[str, ArbiterDecision] = {}

            if self._config.enable_llm_arbitration:
                evidence.require("arbitrate", entries)
            evidence.accept_results("arbitrate", decisions)

            contexts = [
                ArbitrationContext.from_reviews(entry, issues_by_entry, refine_results, polish_results)
                for entry in entries
            ]
            if self._arbiter and not _should_stop():
                total = len(entries)
                _progress("arbitrate", 0, total, "开始裁决...")

                quick_decide = getattr(self._arbiter, "quick_decide", None)
                needs_llm = []
                quick_decisions = {}
                for context in contexts:
                    quick = quick_decide(context) if callable(quick_decide) else None
                    if quick is None:
                        needs_llm.append(context)
                    else:
                        quick_decisions[ai_entry_key(context.entry)] = quick
                quick_decisions = _canonical_results(quick_decisions)
                decisions.update(quick_decisions)
                evidence.accept_results("arbitrate", quick_decisions)
                batches = self._batch_planner.arbitration(needs_llm)
                arbitrate_count = len(quick_decisions)
                if arbitrate_count:
                    _progress("arbitrate", arbitrate_count, total, f"规则快速裁决 {arbitrate_count}/{total}")

                def accept_arbitration(batch, values):
                    nonlocal arbitrate_count
                    values = _canonical_results(values)
                    decisions.update(values)
                    evidence.accept_results("arbitrate", values)
                    arbitrate_count += len(batch)
                    _progress("arbitrate", arbitrate_count, total, f"已裁决 {arbitrate_count}/{total}")

                run_batches(
                    batches,
                    self._arbiter.arbitrate_batch,
                    accept=accept_arbitration,
                    fail=lambda batch, error: batch_failed(
                        "arbitrate", "裁决", self._arbiter, [context.entry for context in batch], error
                    ),
                )
            else:
                for context in contexts:
                    entry_id = ai_entry_id(context.entry)
                    decisions[entry_id] = decide_without_arbiter(context, strict_mode=self._config.strict_arbitration)

            if _should_stop():
                return result

            # ── 阶段4: 执行 ────────────────────────────────────────────────────
            evidence.check_issues(result.issues)
            decisions = evidence.guard_decisions(decisions)
            _progress("execute", 0, len(entries), "执行裁决结果...")

            execution_result = apply_decisions(
                entries,
                refine_results,
                polish_results,
                decisions,
                result,
                apply_changes=apply_changes,
            )

            _progress(
                "execute",
                len(entries),
                len(entries),
                "执行完成："
                f"通过 {execution_result.passed}，打回 {execution_result.rejected}，"
                f"待审 {execution_result.pending}",
            )

            result.execution_result = execution_result

            # ── 保存中间数据到 result，供报告生成使用 ──
            result.refine_results = refine_results if refine_results else None
            result.polish_results = polish_results if polish_results else None
            result.decisions = decisions if decisions else None
            finished = True

            return result

        finally:
            evidence.publish(result, cancelled=_should_stop(), finished=finished)
            if monitor_done is not None:
                monitor_done.set()

    def _group_issues_by_entry(self, issues: list[PostProcessIssue]) -> dict[str, list[PostProcessIssue]]:
        """按 entry_id 分组问题。"""
        result: dict[str, list[PostProcessIssue]] = {}
        for issue in issues:
            if issue.entry_id not in result:
                result[issue.entry_id] = []
            result[issue.entry_id].append(issue)
        return result

    def _select_entries_for_polish(
        self,
        entries: list["TranslationEntry"],
        issues_by_entry: dict[str, list[PostProcessIssue]],
        refine_results: dict[str, "RefineResult"],
    ) -> list["TranslationEntry"]:
        """
        根据 polish_scope 配置选择需要润色的条目。

        Args:
            entries: 所有条目
            issues_by_entry: 问题分组
            refine_results: 修复结果

        Returns:
            需要润色的条目列表
        """
        scope = self._config.polish_scope

        if scope == "all":
            # 润色所有条目
            return [e for e in entries if e.translation]
        elif scope == "passed":
            # 只润色无问题的条目
            return [e for e in entries if e.translation and ai_entry_id(e) not in issues_by_entry]
        elif scope == "has_issues":
            # 只润色有问题的条目（修复后润色）
            return [
                e
                for e in entries
                if e.translation and ai_entry_id(e) in issues_by_entry and ai_entry_id(e) in refine_results
            ]
        else:
            # 默认润色所有
            return [e for e in entries if e.translation]

    # ── 向后兼容的方法 ────────────────────────────────────────────────────

    def update_entry_stages(
        self,
        collection: "TranslationEntryCollection",
        result: PostProcessResult,
    ) -> dict[str, int]:
        """
        根据后处理结果更新条目的 stage（遗留入口）。

        Args:
            collection: 翻译条目集合
            result: 后处理结果

        Returns:
            统计信息
        """
        stats = {"reset_to_untranslated": 0, "kept_for_review": 0}

        for entry_id, issues in self._group_issues_by_entry(result.issues).items():
            entry = collection.get(entry_id)
            if entry is None:
                continue

            has_error = bool(substantive_errors(issues))
            has_warning = any(i.severity == "warning" for i in issues)

            if has_error and self._config.reset_stage_on_error:
                updated = replace(entry, stage=0)
                collection.add(updated, overwrite=True)
                stats["reset_to_untranslated"] += 1
            elif has_error or has_warning:
                stats["kept_for_review"] += 1

        return stats
