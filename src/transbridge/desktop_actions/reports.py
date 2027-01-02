# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Page launch-scoped translation results and the desktop's exported report catalog."""

from collections import Counter
from time import sleep

from transbridge.application.io import EntryKey
from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.security import SecretRedactor
from transbridge.application.tasks.desktop_scope import WORKBENCH_OWNER
from transbridge.application.tasks.history_service import saved_outcomes
from transbridge.application.tasks.translation_reports import TranslationReportPending, TranslationReports
from transbridge.converter.translation_entry import STAGE_QUESTIONABLE

_PAGE = {
    "offset": {"type": "integer", "minimum": 0, "description": "Use the preceding page's next_offset."},
    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Rows per page, default 50."},
}
_RESULT_ID = {
    "type": "string",
    "minLength": 1,
    "maxLength": 256,
    "description": "Result ID from translation.start or translation.history, distinct from the queue operation ID.",
}
ACTIONS = {
    "translation.exported_reports": Action(
        "List exported Excel report metadata across projects and plugins, newest first. "
        "Returns file names, report types, plugins, times and sizes only.",
        _PAGE,
        write=False,
    ),
    "translation.history": Action(
        "List runs and downloads in this launch, project and variant, newest first. "
        "A failed save is marked durable=false and remains available only in the running desktop. "
        "Use ended_only to list finished AI runs with quality reports.",
        {**_PAGE, "ended_only": {"type": "boolean"}},
        write=False,
    ),
    "translation.results": Action(
        "Read per-entry outcomes, before values, AI or download candidates and merge decisions without retrying saves. "
        "Unmapped downloads may have several choices per identity.",
        {**_PAGE, "result_id": _RESULT_ID, "issues_only": {"type": "boolean"}},
        ("result_id",),
        write=False,
    ),
    "translation.merge_history": Action(
        "Read recorded merge applications, per-entry receipts, conflicts or candidate evidence in publication order. "
        "This query never retries a save, reconciles decisions or applies edits.",
        {
            **_PAGE,
            "result_id": _RESULT_ID,
            "kind": {
                "type": "string",
                "enum": ["applications", "receipts", "conflicts", "evidence"],
                "description": "Defaults to applications. Match receipt operation_id or evidence generation.",
            },
        },
        ("result_id",),
        write=False,
    ),
    "translation.quality": Action(
        "Read a finished run's quality summaries and page through findings. Defaults to the latest ended run. "
        "Reuse result_id on later pages. Match each row's identity against a fresh source scan to obtain refs.",
        {**_PAGE, "result_id": _RESULT_ID},
        write=False,
    ),
}


def _page(rows, params):
    offset = params.get("offset", 0)
    end = offset + params.get("limit", 50)
    page = []
    total = 0
    for index, row in enumerate(rows):
        if offset <= index < end:
            page.append(row)
        total += 1
    return {"rows": page, "total": total, "next_offset": end if end < total else None}


def _summary(record, redactor):
    merge = record.get("merge", {})
    return {
        "result_id": record["task_id"],
        "mode": record["mode"],
        "state": record["state"],
        "durable": record.get("durable", True),
        "created_at": record["created_at"],
        "sources": [
            {"key": redactor.redact_text(item["key"]), "label": redactor.redact_text(item["label"])}
            for item in record["sources"]
        ],
        "merge": {
            key: merge[key]
            for key in (
                "applied_count",
                "unchanged_count",
                "kept_current_count",
                "pending_count",
                "receipt_saved",
                "application_state",
                "policy",
            )
            if key in merge
        },
        "error": redactor.redact_text(record.get("error", "")),
        "merge_error": redactor.redact_text(record.get("merge_error", "")),
    }


def _needs_attention(row, details):
    # Detection is advisory. A retained or revised translation may have passed review
    # despite a literal mismatch with the terminology reference.
    review = details.get("review_status")
    return bool(
        row["status"] in {"failed", "unmapped"}
        or (row["status"] == "candidate" and not row.get("applied"))
        or row.get("merge_status") in {"kept_current", "pending"}
        or row.get("stage") == STAGE_QUESTIONABLE
        or review in {"needs_review", "term_suspect"}
        or details.get("needs_arbitration")
        or details.get("questionable")
        or (not review and (details.get("issues") or details.get("detected_issues")))
    )


def _entries(record):
    if record.get("result_kind") == "download":
        for row in record["candidate_rows"]:
            yield EntryKey.from_dict(row["entry_key"]), {**row, "status": "candidate"}
        for item in record.get("unmapped", ()):
            key = EntryKey.from_dict(item["entry_key"])
            yield (
                key,
                {
                    "status": "unmapped",
                    "source": key.namespace.value,
                    "before": {"original": item["original"]},
                    "text": item["translation"],
                    "stage": item["stage"],
                },
            )
        return
    for row in saved_outcomes(record, record["candidate_rows"]):
        yield EntryKey.from_dict(row["entry_key"]), row


def _rows(record, redactor, counts, *, issues_only):
    for key, row in _entries(record):
        counts[row["status"]] += 1
        details = row.get("report_details", {})
        attention = _needs_attention(row, details)
        if issues_only and not attention:
            continue
        before = row.get("before", {})
        reason = row.get("reason", "")
        yield {
            "identity": key.serialize(),
            "source": redactor.redact(row.get("source")),
            "action": row.get("action"),
            "status": row["status"],
            "reason": redactor.redact_text(reason) if row["status"] == "failed" else reason,
            "attempt": row.get("attempt"),
            "original": before.get("original"),
            "before": before.get("translation"),
            "before_stage": before.get("stage"),
            "text": row.get("text"),
            "stage": row.get("stage"),
            "decision": row.get("decision"),
            "applied": row.get("applied", False),
            "merge_status": row.get("merge_status", ""),
            "merge_reason": row.get("merge_reason", ""),
            "needs_attention": attention,
            "report_details": {
                name: details[name]
                for name in (
                    "review_status",
                    "review_reason",
                    "review_before_text",
                    "issues",
                    "detected_issues",
                    "needs_arbitration",
                    "questionable",
                )
                if name in details
            },
        }


def _query(reports, action, params, redactor):
    if action == "translation.history":
        records = reports.history(ended_only=params.get("ended_only", False))
        return _page((_summary(record, redactor) for record in records), params)
    quality = action == "translation.quality"
    record = reports.load(params.get("result_id"), ended_only=quality)
    if record is None:
        return {"result_id": None, "reports": [], **_page((), params)}
    if action == "translation.merge_history":
        kind = params.get("kind", "applications")
        rows = reports.merge_history(record, kind, redactor)
        return {**_summary(record, redactor), "kind": kind, **_page(rows, params)}
    counts = Counter()
    rows = _rows(record, redactor, counts, issues_only=quality or params.get("issues_only", False))
    data = {**_summary(record, redactor), **_page(rows, params), "execution_counts": dict(counts)}
    if quality:
        data["reports"] = reports.summaries(record)
    return data


def execute(run, action, params):
    if action == "translation.exported_reports":
        from transbridge.ai_translator.report_history import exported_report_page

        run.check()
        try:
            page = exported_report_page(**params)
        except ValueError as exc:
            raise TaskError("INVALID_ARGUMENT", "offset 必须为非负整数，limit 必须为正整数。") from exc
        except OSError as exc:
            raise TaskError("REPORT_HISTORY_UNAVAILABLE", "无法读取历史报告目录。") from exc
        run.check()
        return Result(page)
    context = run.execution().request_context
    store = run.ui(lambda app: app.task_store)
    if store is None or context.owner_id != WORKBENCH_OWNER or not context.session_id:
        raise TaskError("TASK_RESULT_SCOPE_REQUIRED", "当前工作台没有可用的任务存储或会话。")
    try:
        pending = ()
        if action != "translation.quality" and not params.get("ended_only"):
            from .execution.translation_task_results import pending_result_snapshots

            pending = pending_result_snapshots(context, params.get("result_id"))
        reports = TranslationReports(store, context, (run.project_id, run.variant_id), pending=pending)
        redactor = SecretRedactor(known_secrets=(context.session_id,), redact_paths=True)
        for attempt in range(3):
            run.check()
            try:
                data = _query(reports, action, params, redactor)
                break
            except TranslationReportPending as exc:
                if attempt == 2:
                    raise TaskError("TASK_RESULT_BUSY", str(exc)) from exc
                sleep(0.05)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        message = "无法读取本次会话在当前工程版本中的成果。"
        raise TaskError("TASK_RESULT_UNAVAILABLE", message) from exc
    run.check()
    return Result(data)
