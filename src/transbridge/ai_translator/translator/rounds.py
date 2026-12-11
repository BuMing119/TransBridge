# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Run existing translation rounds through bounded, dependency-aware workers."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
import threading
import time
from typing import TYPE_CHECKING

from transbridge.application.translation.batch_execution import wait_until_runnable
from transbridge.application.translation.entry_alias import ai_entry_key

from ..activity import ActivityKind, ActivityMessage
from .monitored_request import TranslationRequestStopped as _CancelledByStop

if TYPE_CHECKING:
    from transbridge.application.io.identity import EntryKey
    from transbridge.converter.translation_entry_collection import TranslationEntryCollection

    from ..batch_planner import Batch
    from .batch_runner import TranslationBatchRunner
    from .result import TranslationResult

from ..batch_execution import BatchExecutor, quest_batch_chains


def run_translation_rounds(
    plan,
    *,
    completed_fingerprints,
    operation,
    max_workers,
    executor=None,
    lane_key=None,
    stop_event,
    pause_event,
    log,
):
    """Preserve per-source round barriers and release Quest successors per batch."""
    with nullcontext(executor) if executor is not None else BatchExecutor(max_workers) as workers:
        for name, batches, description, ordered in (
            ("第一轮", plan.round1, "专有名词", False),
            ("第二轮", plan.round2, "对话", True),
            ("第三轮", plan.round3, "长文本", False),
        ):
            if stop_event.is_set():
                break
            pending = [
                batch
                for batch in batches
                if frozenset(ai_entry_key(entry) for entry in batch.entries) not in completed_fingerprints
            ]
            if not pending:
                continue
            started = time.perf_counter()
            log(f"\n── {name}开始（{len(pending)} 批，{description}）──")
            chains = quest_batch_chains(pending) if ordered else ([batch] for batch in pending)
            workers.run(
                chains,
                lambda batch, round_name=name: operation(batch, round_name),
                lane_key=lane_key,
                stop_event=stop_event,
                pause_event=pause_event,
            )
            state = "已停止" if stop_event.is_set() else "完成"
            log(f"── {name}{state}: {time.perf_counter() - started:.2f}s ──\n")


@dataclass(kw_only=True)
class TranslationRoundExecution:
    """Track committed reuse and per-entry coverage while batch workers execute a single translation run."""

    runner: TranslationBatchRunner
    collection: TranslationEntryCollection
    result: TranslationResult
    total_entries: int
    progress_callback: Callable
    log_callback: Callable | None
    stream_callback: Callable | None
    stop_event: threading.Event
    pause_event: threading.Event | None
    completed: set[frozenset[str]] = field(default_factory=set, init=False)
    started: set[EntryKey] = field(default_factory=set, init=False)
    finished: set[EntryKey] = field(default_factory=set, init=False)
    _settled: frozenset[EntryKey] = field(default_factory=frozenset, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _batch_number: int = field(default=0, init=False)

    def _emit(self, msg: str):
        with self._lock:
            done_entries = self.result.success_count + self.result.failed_count
            pct = done_entries * 100 // self.total_entries if self.total_entries > 0 else 0
            full_msg = f"[{pct:3d}%] {done_entries}/{self.total_entries} | {msg}"
            self.progress_callback(
                done_entries,
                self.total_entries,
                full_msg,
                self.result.success_count,
                self.result.failed_count,
                self.result.new_dynamic_terms,
            )

    def admit_reuse(self, batches, *, stage_progress_callback, log):
        from .reuse import admit_translation_reuse

        reuse = admit_translation_reuse(
            batches,
            prepared_names=self.runner.prepared_names,
            manager=self.runner.terms.manager,
            completed_fingerprints=self.completed,
            accept=lambda translations: self.runner.accept(translations, self.collection, self.result, self._lock),
            stop_event=self.stop_event,
            pause_event=self.pause_event,
            progress=stage_progress_callback,
            log=log,
        )
        self.result.failed_entries.extend(reuse.failures)
        self.result.failed_count += len(reuse.failures)
        self._settled = frozenset(reuse.settled)
        self.started.update(reuse.settled)
        self.finished.update(reuse.settled)
        if reuse.settled:
            self._emit("已有译文复用完成，翻译剩余条目")

    def run_batch(self, batch: Batch, round_name: str) -> None:
        """在线程池中执行单个批次，含暂停/停止检查。"""
        with self._lock:
            self._batch_number += 1
            idx = self._batch_number
        batch_fp = frozenset(ai_entry_key(e) for e in batch.entries)

        # Reused entries were already accepted before scheduling model work.
        with self._lock:
            already_done = batch_fp in self.completed
        if already_done:
            msg = f"{round_name} | {batch.batch_type} [已跳过]"
            self._emit(msg)
            return

        batch = replace(batch, entries=[entry for entry in batch.entries if entry.identity not in self._settled])

        if not wait_until_runnable(self.pause_event, self.stop_event):
            return

        with self._lock:
            self.started.update(entry.identity for entry in batch.entries)

        msg = f"{round_name} | {batch.batch_type}（{len(batch.entries)} 条）"
        self._emit(msg)

        # 批次专属 log 回调（携带 idx）
        _batch_log_cb = (lambda line: self.log_callback(idx, line)) if self.log_callback else None

        def _blog(line: str):
            if _batch_log_cb:
                _batch_log_cb(line)

        # 批次专属 stream 回调（将 idx 绑定到外层 self.stream_callback）
        _per_batch_stream = (lambda chunk: self.stream_callback(idx, chunk)) if self.stream_callback else None

        _blog(ActivityMessage(f"开始翻译 {batch.batch_type}（{len(batch.entries)} 条）", ActivityKind.DETAIL))

        t_batch = time.perf_counter()

        def _progress_emit() -> None:
            self._emit(msg)

        try:
            self.runner.run(
                batch,
                self.collection,
                self.result,
                self._lock,
                _batch_log_cb,
                self.pause_event,
                self.stop_event,
                _per_batch_stream,
                progress_emit=_progress_emit,
            )
        except _CancelledByStop:
            _blog("⏹ 批次已中断（停止）")
            return

        t_batch_elapsed = time.perf_counter() - t_batch
        _blog(ActivityMessage(f"本批处理结束，耗时 {t_batch_elapsed:.1f} 秒", ActivityKind.DETAIL))

        with self._lock:
            self.completed.add(batch_fp)
            self.finished.update(entry.identity for entry in batch.entries)
        self._emit(msg)
