# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply each external pair to the captured personal library in its own transaction."""

from collections.abc import Callable
import logging
from pathlib import Path

from transbridge.application.tasks.controls import CancellationToken, TaskCancelled
from transbridge.translation_memory.library import DictionaryLibraryError

from .models import BatchPair, BatchResult, BatchTarget
from .parse import PairInputError, read_pair

_logger = logging.getLogger(__name__)


def _import_pair(
    target: BatchTarget, pair: BatchPair, *, overwrite: bool, cancellation: CancellationToken
) -> BatchResult:
    if pair.blocked or pair.plugin is None:
        return BatchResult(pair, "skipped", pair.note or "请先选择对应的原文插件。")

    parsed = read_pair(
        pair.plugin, pair.translation, target.request, encodings=target.encodings, cancellation=cancellation
    )
    cancellation.raise_if_cancelled()
    total = len(parsed.entries)
    if not parsed.matched:
        return BatchResult(pair, "skipped", parsed.note or "没有匹配的译文，请核对插件和译文版本。", total)

    stats = target.library.save_personal_import(
        parsed.entries, pair.plugin.stem, overwrite=overwrite, checkpoint=cancellation.raise_if_cancelled
    )
    # A cancellation arriving after commit must not hide a successful write.
    return BatchResult(
        pair,
        "success" if stats.eligible else "skipped",
        parsed.note if stats.eligible else "该文件没有可存入词典的译文。",
        total=total,
        matched=parsed.matched,
        eligible=stats.eligible,
        inserted=stats.inserted,
        updated=stats.updated,
        unchanged=stats.unchanged,
        protected=stats.protected,
        duplicates=stats.duplicates,
    )


def _failure_message(exc: Exception) -> str:
    if isinstance(exc, PairInputError):
        return str(exc)
    if isinstance(exc, DictionaryLibraryError):
        return "无法写入个人库，请检查词典文件夹的写入权限和可用空间。"
    if isinstance(exc, FileNotFoundError):
        return "文件已移动或删除，请重新选择。"
    if isinstance(exc, OSError):
        return "无法访问文件，请检查文件位置和读写权限。"
    if isinstance(exc, ValueError):
        return "无法读取译文，请检查文件格式和内容是否完整。"
    return "导入失败，请检查原文插件和译文文件。"


def run_batch(
    target: BatchTarget,
    pairs: tuple[BatchPair, ...],
    *,
    overwrite: bool = False,
    cancellation: CancellationToken,
    progress: Callable[[int, int, Path], None] | None = None,
) -> tuple[BatchResult, ...]:
    """Process in display order. Every input retains a row, including those never started."""
    results = []
    for index, pair in enumerate(pairs):
        if cancellation.is_cancelled:
            break
        if progress is not None:
            progress(index + 1, len(pairs), pair.translation)
        try:
            cancellation.raise_if_cancelled()
            result = _import_pair(target, pair, overwrite=overwrite, cancellation=cancellation)
        except TaskCancelled:
            results.append(BatchResult(pair, "cancelled", "已取消，该文件未存入词典。"))
            break
        except Exception as exc:
            # Import adapters can signal cooperative cancellation as a format-specific error.
            if cancellation.is_cancelled and not isinstance(exc, DictionaryLibraryError):
                results.append(BatchResult(pair, "cancelled", "已取消，该文件未存入词典。"))
                break
            _logger.exception("批量存入个人库失败，译文文件 %s", pair.translation.name)
            result = BatchResult(pair, "failed", _failure_message(exc))
        results.append(result)
    results.extend(BatchResult(pair, "pending", "未执行。") for pair in pairs[len(results) :])
    return tuple(results)
