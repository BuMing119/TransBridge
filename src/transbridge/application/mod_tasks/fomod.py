# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD actions shared by the assistant and the Codex workbench session."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import re

from transbridge.application.contracts import OperationOutcome
from transbridge.application.fomod import FomodTaskDraft, PipelineResult
from transbridge.application.fomod.coverage import coverage
from transbridge.application.fomod.review import ReviewOptions, ReviewReport, ReviewRow
from transbridge.application.nexus.fomod import FomodSummary, build_summary

from .fomod_workload import run_pipeline
from .paths import absolute_path
from .types import Action, Result, TaskError

_PATH = {"type": "string", "minLength": 1, "maxLength": 4096}
_TASK = {
    "type": "string",
    "minLength": 1,
    "description": "Task ID from fomod.analyze, fomod.translate or fomod.resume.",
}
_INPUTS = ("new_archive", "old_archive", "old_original_archive")
_SOURCE = {
    "new_archive": {**_PATH, "description": "Path to the new mod archive."},
    "old_archive": {**_PATH, "description": "Path to the previous translation archive."},
    "old_original_archive": {**_PATH, "description": "Original archive matching the version of the old translation."},
    "target_locale": {
        "type": "string",
        "minLength": 1,
        "maxLength": 64,
        "description": "Target locale, default zh_CN.",
    },
    "scope": {
        "type": "string",
        "enum": ["all", "plugins", "xml"],
        "description": "All, plugins only or installer only.",
    },
    "include_scripts": {"type": "boolean", "description": "Keep scripts when scope is all. Defaults to false."},
}
_OUTPUT = {
    "output_archive": {**_PATH, "description": "Path to the translated .zip or .7z archive."},
    "ai_enabled": {
        "type": "boolean",
        "description": "Fill gaps with the configured model. If off, retain source text.",
    },
    "overwrite_confirmed": {"type": "boolean", "description": "Explicitly allow replacing an existing archive."},
    "review_before_publish": {"type": "boolean", "description": "Return translations for review before packaging."},
}
_DECISION = {
    "type": "object",
    "additionalProperties": False,
    "required": ["key", "action"],
    "properties": {
        "key": {"type": "string", "minLength": 1, "description": "Entry key returned by fomod.review."},
        "action": {"type": "string", "enum": ["use", "keep", "translate"]},
        "text": {
            "type": "string",
            "description": "For use, supply a translation or the previous plugin path from candidates for a pair.",
        },
    },
}
ACTIONS: dict[str, Action] = {
    "fomod.analyze": Action(
        "Analyze the archive, previous translations and version changes without calling a model or writing an "
        "archive. Use fomod.review to inspect entries.",
        _SOURCE,
        ("new_archive",),
        write=False,
        inputs=_INPUTS,
    ),
    "fomod.translate": Action(
        "Translate a mod or update a translation. Reuse earlier translations and dictionary entries before using "
        "the configured model to fill gaps by default. Ambiguous entries pause the build with status review.",
        {**_SOURCE, **_OUTPUT},
        ("new_archive", "output_archive"),
        inputs=_INPUTS,
        outputs=("output_archive",),
    ),
    "fomod.review": Action(
        "Inspect source text, translations, candidates, plugin matches and reasons. Set kind=file to see which files "
        "will be included or excluded. Use next_offset to fetch the next page.",
        {
            "task_id": _TASK,
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            "kind": {"type": "string", "enum": ["plugin", "xml", "pair", "file"]},
            "needs_review": {"type": "boolean", "description": "Show only entries requiring a decision."},
            "source": {
                "type": "string",
                "description": "Filter by status such as failed, pending, changed or inferred.",
            },
        },
        ("task_id",),
        write=False,
    ),
    "fomod.resume": Action(
        "Resume the build. Choose use for a translation or plugin match, keep for the new source text, or translate "
        "to request model translation. For multiple batches, set review_before_publish=true and reuse the latest "
        "task ID. The AI setting carries over. Set ai_enabled=true to fill gaps after analysis. Only published "
        "means the local archive was created.",
        {
            "task_id": _TASK,
            **_OUTPUT,
            "decisions": {"type": "array", "items": _DECISION, "maxItems": 200},
            "retry_failed": {
                "type": "boolean",
                "description": "Retry failed entries with the model and return a review.",
            },
        },
        ("task_id", "output_archive"),
        outputs=("output_archive",),
    ),
}

_BUILD_ACTIONS = ("fomod.translate", "fomod.resume")


@dataclass(frozen=True, slots=True)
class _RunResult:
    draft: FomodTaskDraft
    include_scripts: bool
    review: ReviewReport
    archive: tuple[str, str, FomodSummary] | None


def published_archive(run, task_id: str) -> tuple[str, str, FomodSummary]:
    """Return original publication evidence, for Nexus to verify against the file on disk."""
    result = run.previous(task_id, *_BUILD_ACTIONS).private
    if not isinstance(result, _RunResult) or result.archive is None:
        raise TaskError("FOMOD_NOT_PUBLISHED", "请先完成审校并生成汉化包，再准备发布。")
    absolute_path(result.archive[0])
    return result.archive


def _archive(report: PipelineResult, review: ReviewReport) -> tuple[str, str, FomodSummary] | None:
    if review.status != "published":
        return None
    archives = [item for item in report.artifacts if item.kind == "published-archive"]
    summary = build_summary(review, partial=report.outcome is OperationOutcome.PARTIAL)
    if (
        len(archives) != 1
        or not archives[0].verified
        or archives[0].attribute("run_id") != report.run_id
        or not re.fullmatch("[0-9a-f]{64}", archives[0].fingerprint or "")
        or summary is None
    ):
        raise TaskError("FOMOD_ARCHIVE_UNVERIFIED", "无法核对生成的汉化包，请检查保存位置和审校结果。")
    return archives[0].location, archives[0].fingerprint, summary


def _result(draft: FomodTaskDraft, include_scripts: bool, report: PipelineResult) -> Result:
    if report.review is None:
        raise TaskError("FOMOD_REVIEW_MISSING", "未取得审校结果，请重新分析安装包。")
    # Binary previews are not part of either client protocol. Do not retain earlier review baselines.
    review = replace(report.review, images={})
    archive = _archive(report, review)
    retained = replace(draft, options=ReviewOptions(scope=review.scope))
    data = {
        "status": review.status,
        "scope": review.scope,
        "target_locale": draft.target_locale,
        "ai_enabled": draft.ai_enabled,
        "total": len(review.rows),
        "needs_review": sum(row.needs_review for row in review.rows),
        "files": len(review.files),
        "diff": dict(review.diff),
        "plugins": dict(coverage(review, "plugin")),
        "xml": dict(coverage(review, "xml")),
        "notices": list(review.notices[:10]),
        "diagnostics": [item.code for item in report.diagnostics[:10]],
        "partial": report.outcome is OperationOutcome.PARTIAL,
        "output_archive": archive[0] if archive else None,
    }
    return Result(data, _RunResult(retained, include_scripts, review, archive))


def _entry(row: ReviewRow) -> dict:
    return {
        "key": row.key,
        "kind": row.kind,
        "path": row.path,
        "original": row.original,
        "previous_original": row.previous_original,
        "translation": row.translation,
        "source": row.source,
        "needs_review": row.needs_review,
        "candidates": list(row.candidates),
        "reason": row.reason,
        "context": row.context,
        "reference": row.reference,
        "image": row.image,
    }


def _page(review: ReviewReport, params: dict) -> Result:
    start = int(params.get("offset", 0))
    end = start + int(params.get("limit", 20))
    kind = params.get("kind")
    source = params.get("source")
    pending = params.get("needs_review")
    if kind == "file":
        total = len(review.files)
        rows = [dict(item) for item in review.files[start:end]]
    else:
        entries = review.rows
        if kind or source or pending:
            entries = tuple(
                row
                for row in entries
                if (not kind or kind == row.kind)
                and (not source or source == row.source)
                and (not pending or row.needs_review)
            )
        total = len(entries)
        rows = [_entry(row) for row in entries[start:end]]
    return Result({
        "status": review.status,
        "total": total,
        "rows": rows,
        "next_offset": end if end < total else None,
    })


def _resume(review: ReviewReport, params: dict) -> ReviewOptions:
    by_key = {row.key: row for row in review.rows}
    decisions = []
    for item in params.get("decisions", ()):
        row = by_key.pop(item["key"], None)
        if row is None or row.source == "skipped":
            raise TaskError("FOMOD_INVALID_DECISION", "条目重复、已跳过或不存在，请核对本次审校的条目标识。")
        try:
            decisions.append(row.decide(item["action"], item.get("text", "")))
        except ValueError as exc:
            raise TaskError("FOMOD_INVALID_DECISION", str(exc)) from exc
    return review.resume(decisions, retry_failed=params.get("retry_failed", False))


def execute(run, action: str, params: dict) -> Result:
    run.check()
    analyze = action == "fomod.analyze"
    if action in ("fomod.review", "fomod.resume"):
        previous = run.previous(params["task_id"], "fomod.analyze", *_BUILD_ACTIONS).private
        if not isinstance(previous, _RunResult):
            raise TaskError("FOMOD_REVIEW_MISSING", "请使用本次会话的安装包任务 ID。")
        if action == "fomod.review":
            return _page(previous.review, params)
        options = _resume(previous.review, params)
        include_scripts = previous.include_scripts
        draft = previous.draft
        # A previous task supplies these paths, so they bypass this action's input parameters.
        for path in (draft.new_archive, draft.old_archive, draft.old_original_archive):
            if path:
                absolute_path(path)
    else:
        options = ReviewOptions(scope=params.get("scope", "all"), analyze_only=analyze)
        include_scripts = params.get("include_scripts", False)
        draft = FomodTaskDraft(
            params["new_archive"],
            "",
            params.get("target_locale", "zh_CN").strip(),
            config_hash=f"fomod:{options.scope}:scripts={include_scripts}",
            old_archive=params.get("old_archive"),
            old_original_archive=params.get("old_original_archive"),
        )
    output = params.get("output_archive", "")
    fmt = "zip" if analyze else Path(output).suffix.lower().lstrip(".")
    force_ai = options.retry_failed or any(item.action == "translate" for item in options.decisions)
    ai = not analyze and params.get("ai_enabled", force_ai or draft.ai_enabled)
    if force_ai and not ai:
        raise TaskError("FOMOD_AI_DISABLED", "重新翻译或重试失败项时请开启 AI 翻译。")
    if params.get("review_before_publish"):
        options = replace(options, review_before_publish=True)
    draft = replace(
        draft,
        output_archive=output,
        output_format=fmt,
        overwrite_confirmed=params.get("overwrite_confirmed", False),
        ai_enabled=ai,
        options=options,
    )
    report = run_pipeline(run, draft, include_scripts=include_scripts)
    return _result(draft, include_scripts, report)
