# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read translation history and quality evidence without reconciling or applying edits."""

from dataclasses import asdict

from transbridge.application.io import EntryKey
from transbridge.application.translation.report_overview import report_overview
from transbridge.application.translation.task_history import restore_report_snapshot
from transbridge.application.translation.task_merge_evidence import load_task_merge_evidence

from .desktop_scope import require_task_owner
from .history_service import candidate_report

_ENDED = ("completed", "partial", "failed", "cancelled")
_MODES = {"translate", "polish", "mixed", "postprocess"}


class TranslationReportPending(ValueError):
    """A visible run has not yet published its final quality report."""


class TranslationReports:
    """Keep both task-store views bound to the same caller and active project version."""

    def __init__(self, store, context, identity, *, pending=()):
        scope = {"owner_id": context.owner_id, "session_id": context.session_id}
        self._recovery = store.recovery(**scope)
        self._history = store.history(**scope)
        self._identity = identity
        self._context = context
        self._pending = {item["task_id"]: item for item in pending if self._matches(item, ended_only=False)}

    def _matches(self, record, *, ended_only):
        try:
            require_task_owner(record, self._context)
        except ValueError:
            return False
        identity = (record.get("project_id"), record.get("variant_id"))
        if identity != self._identity:
            return False
        if ended_only:
            return record.get("mode") in _MODES and record["state"] in _ENDED
        return record.get("mode") in _MODES or record.get("result_kind") == "download"

    def history(self, *, ended_only=False):
        records = self._recovery.list_summaries(
            project_id=self._identity[0],
            variant_id=self._identity[1],
            states=_ENDED if ended_only else None,
        )
        if self._pending and not ended_only:
            indexed = {record["task_id"]: record for record in records}
            indexed.update(self._pending)
            records = sorted(indexed.values(), key=lambda item: (item["created_at"], item["task_id"]), reverse=True)
        return (record for record in records if self._matches(record, ended_only=ended_only))

    def load(self, result_id=None, *, ended_only=False):
        if result_id is None:
            latest = next(self.history(ended_only=ended_only), None)
            if latest is None:
                return None
            result_id = latest["task_id"]
        record = self._pending.get(result_id) or self._recovery.load(result_id)
        if not self._matches(record, ended_only=ended_only):
            if (
                ended_only
                and record.get("mode") in _MODES
                and record.get("state") in {"preparing", "running"}
                and self._matches(record, ended_only=False)
            ):
                raise TranslationReportPending("翻译任务尚未结束，质量报告还未生成。")
            raise ValueError("当前工程版本和会话下没有这项可查询的翻译成果。")
        if "candidate_rows" not in record:
            payload = self._recovery.load_results(result_id)
            record["candidate_rows"] = (payload or {}).get("rows", [])
        return record

    def merge_history(self, record, kind, redactor):
        """Only inspect scoped storage. ResultApplication.list would reconcile and write decisions."""
        if not self._matches(record, ended_only=False):
            raise ValueError("合入记录不属于当前会话或工程版本。")
        if not record.get("durable", True):
            return
        result_id = record["task_id"]
        if kind in {"applications", "receipts"}:
            for item in self._recovery.decisions.list(result_id):
                request = item.request
                if request.run_id != result_id or (request.project_id, request.variant_id) != self._identity:
                    raise ValueError("合入请求与任务目标不匹配。")
                operation = {
                    "operation_id": redactor.redact_text(request.operation_id),
                    "state": item.state.value,
                }
                if kind == "receipts":
                    if item.receipt is not None:
                        yield from _receipt_rows(operation, item.receipt, redactor)
                    continue
                receipt = item.receipt or {}
                yield {
                    **operation,
                    "policy": redactor.redact_text(request.policy),
                    "decision": redactor.redact_text(request.decision),
                    "candidate_count": len(request.candidates),
                    "has_receipt": item.receipt is not None,
                    "confirmed_count": len(receipt.get("entries", ())),
                    "project_revision": receipt.get("project_revision"),
                    "variant_revision": receipt.get("variant_revision"),
                }
            return
        if kind not in {"conflicts", "evidence"}:
            raise ValueError("未知的合入记录类型。")
        events = load_task_merge_evidence(self._recovery.run_directory(result_id), record)
        for generation, event in enumerate(events, 1):
            applied = {EntryKey.from_dict(key) for key in event["applied_keys"]}
            for item in event["conflicts" if kind == "conflicts" else "candidates"]:
                key = EntryKey.from_dict(item["base"]["entry_key"])
                row = {
                    "generation": generation,
                    "policy": redactor.redact_text(event["policy"]),
                    "identity": key.serialize(),
                    "applied": key in applied,
                    "base": _entry_state(item["base"]),
                    "incoming": _entry_state(item["incoming"]),
                }
                if kind == "conflicts":
                    row.update(
                        current=_entry_state(item["current"]),
                        reason=redactor.redact_text(item["reason"]),
                        decision=redactor.redact_text(item["decision"]),
                    )
                yield row

    def summaries(self, record):
        result_id = record["task_id"]
        report = (
            self._history.load(result_id)
            if self._history.contains(result_id)
            else candidate_report(record, {"rows": record["candidate_rows"]})
        )
        summaries = []
        for source in report["sources"]:
            if not source.get("snapshot"):
                continue
            snapshot = restore_report_snapshot(source["snapshot"])
            summaries.append({
                "source": source["label"],
                "input": snapshot.input_count,
                "accepted": snapshot.accepted_count,
                "issues": snapshot.issue_count,
                "failures": snapshot.failure_count,
                **asdict(report_overview(snapshot)),
            })
        return summaries


def _entry_state(state):
    if state is None:
        return None
    return {name: state[name] for name in ("original", "translation", "stage", "deleted") if name in state}


def _receipt_rows(operation, receipt, redactor):
    entries = {EntryKey.from_dict(row["entry_key"]): row for row in receipt["entries"]}
    dispositions = {
        EntryKey.from_dict(row["entry_key"]): redactor.redact_text(row["state"])
        for row in receipt.get("dispositions", ())
    }
    for key in dict.fromkeys((*dispositions, *entries)):
        entry = entries.get(key, {})
        yield {
            **operation,
            "identity": key.serialize(),
            "disposition": dispositions.get(key),
            "confirmed": key in entries,
            "translation": entry.get("translation"),
            "stage": entry.get("stage"),
        }
