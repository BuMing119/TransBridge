# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Durable desktop task inputs and results over the shared AI task recovery store."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from threading import RLock
from uuid import uuid4

from transbridge.application.contracts import RequestContext
from transbridge.application.preflight.inputs import SOURCE_CONTEXT_KNOWN
from transbridge.application.tasks.desktop_scope import require_task_owner as _authorized, task_origin
from transbridge.application.tasks.history_service import TaskHistoryService
from transbridge.application.translation.result_merge import ResultConflictPolicy
from transbridge.application.translation.task_config_snapshot import execution_signature, execution_snapshot
from transbridge.application.translation.task_entry_results import TaskEntryResults
from transbridge.application.translation.task_merge_evidence import TaskMergeEvidenceStore, load_task_merge_evidence
from transbridge.application.translation.task_result_recovery import (
    load_recovery_results,
    recovery_result_rows,
    save_recovery_results,
    source_context_known,
)
from transbridge.application.translation.task_scope import SourceTask, TaskEntryGroups, task_entry_groups
from transbridge.config.task_results import TaskResultPreferences
from transbridge.converter.translation_entry_collection import TranslationEntryCollection

_RUN_LOCK = RLock()
_PENDING = {}
_MERGE_PENDING = {}


def _caller(ctx):
    app = getattr(ctx, "app_context", None) or ctx
    context = getattr(ctx, "request_context", None) or getattr(app, "runtime_context", None)
    if not isinstance(context, RequestContext):
        raise ValueError("任务成果查询缺少调用者身份。")
    return app, context


def task_ports(ctx):
    app, context = _caller(ctx)
    identity = getattr(app, "active_version_identity", None)
    commands = getattr(app, "project_commands", None)
    if identity is None or commands is None or not isinstance(context, RequestContext):
        raise ValueError("权威工程版本或任务结果保存服务不可用，请先打开工程。")
    captured = getattr(ctx, "_target_version_identity", identity)
    if (
        captured != identity
        or (context.project_id is not None and context.project_id != identity[0])
        or (context.variant_id is not None and context.variant_id != identity[1])
    ):
        raise ValueError("工具调用对应的工程版本已切换，任务未启动。")
    context = replace(context, project_id=identity[0], variant_id=identity[1])
    root = _result_location(app)
    return app, commands, context, identity, root


def _result_location(app):
    task_store = getattr(app, "task_store", None)
    if task_store is None:
        raise ValueError("独立任务存储服务不可用。")
    return task_store


def _recovery_view(location, context):
    return location.recovery(owner_id=context.owner_id, session_id=context.session_id)


def _entry_statuses(ledger):
    return [
        {"entry_key": key.to_dict(), "status": row.status, "reason": row.reason, "attempt": row.attempt}
        for key, row in ledger.entries.items()
    ]


def pending_result_snapshots(context, result_id=None, *, failed_only=True):
    """Read detached, caller-scoped pending records without saving or starting a merge."""
    # Writers take the task lock before the registry lock. Never hold both here.
    with _RUN_LOCK:
        pending = tuple(_PENDING.values()) if result_id is None else (_PENDING.get(result_id),)
    for task in pending:
        if task is None or (failed_only and not task.persistence_error):
            continue
        try:
            _authorized(task.record, context)
        except ValueError:
            continue
        with task._write_lock:
            if failed_only and not task.persistence_error:
                continue
            snapshot = {
                name: task.record[name]
                for name in (
                    "origin",
                    "owner_id",
                    "session_id",
                    "project_id",
                    "variant_id",
                    "task_id",
                    "mode",
                    "created_at",
                )
            }
            snapshot.update(
                durable=False,
                state="persistence_failed" if task.persistence_error else task.pending_state,
                error=task.persistence_error,
                sources=[{"key": item["key"], "label": item["label"]} for item in task.record["sources"]],
            )
            if result_id is not None:
                ledger = task.ledger.freeze()
        if result_id is not None:
            snapshot.update(candidate_rows=recovery_result_rows(ledger), entry_statuses=_entry_statuses(ledger))
            for source in snapshot["sources"]:
                source["inputs"] = [
                    {
                        "entry_key": key.to_dict(),
                        "original": row.before.original,
                        "translation": row.before.translation,
                        "stage": row.before.stage,
                    }
                    for key, row in ledger.entries.items()
                    if row.source == source["key"] and row.status != "succeeded"
                ]
        yield snapshot


def load_task_result(ctx, result_id):
    app, context = _caller(ctx)
    return _load_result(_recovery_view(_result_location(app), context), context, result_id)


@contextmanager
def locked_task_result(ctx, result_id, *, acquire):
    """Resolve ownership before locking. Load the final candidates and receipts under the lease."""
    app, context = _caller(ctx)
    store = _recovery_view(_result_location(app), context)
    with _RUN_LOCK:
        pending = _PENDING.get(result_id)
    if pending is not None:
        _authorized(pending.record, context)
    elif not store.contains(result_id):
        raise ValueError("当前会话没有这项成果。")
    acquire(store, result_id)
    try:
        yield _load_result(store, context, result_id)
    finally:
        store.release()


def _load_result(store, context, result_id):
    with _RUN_LOCK:
        pending = _PENDING.get(result_id)
    if pending is not None and pending.persistence_error:
        _authorized(pending.record, context)
        pending.retry_save()
    record = store.load(result_id)
    _authorized(record, context)
    with _RUN_LOCK:
        receipt = _MERGE_PENDING.get(result_id)
    if receipt is not None:
        evidence, summary, rows = receipt
        try:
            evidence.retry_receipts()
            summary = {**summary, "evidence_saved": True}
            store.save_results(result_id, rows)
            record.update(store.update_metadata(result_id, merge=summary, merge_error=""))
        except (OSError, ValueError):
            pass  # The original successful merge and its retry payload remain reachable.
        else:
            with _RUN_LOCK:
                _MERGE_PENDING.pop(result_id, None)
    payload = store.load_results(result_id) if record.get("result_kind") else load_recovery_results(store, record)
    return store, record, payload


def result_view(ctx, result_id=None):
    app, context = _caller(ctx)
    root = _result_location(app)
    history = TaskHistoryService(root, app.project_commands, owner_id=context.owner_id, session_id=context.session_id)
    if not result_id:
        records = []
        _, recoveries = history.catalog()
        for record in recoveries:
            try:
                _authorized(record, context)
            except ValueError:
                continue
            records.append({
                "result_id": record["task_id"],
                "state": record["state"],
                "mode": record["mode"],
                "created_at": record["created_at"],
                "merge": record.get("merge", {}),
                "error": record.get("error", ""),
                "target_unavailable": record["target_unavailable"],
            })
        indexed = {row["result_id"]: row for row in records}
        for record in pending_result_snapshots(context, failed_only=False):
            task_id = record["task_id"]
            if record["error"] or task_id not in indexed:
                indexed[task_id] = {
                    "result_id": task_id,
                    **{name: record[name] for name in ("state", "mode", "created_at", "error")},
                }
        return {"results": list(indexed.values())}
    try:
        store, record, payload = load_task_result(ctx, result_id)
    except (OSError, ValueError):
        with _RUN_LOCK:
            pending = _PENDING.get(result_id)
        if pending is None:
            raise
        _app, context = _caller(ctx)
        _authorized(pending.record, context)
        return {
            "result_id": result_id,
            "state": "persistence_failed" if pending.persistence_error else pending.pending_state,
            "durable": False,
            "error": pending.persistence_error,
            "execution": [
                {"entry_key": key.to_dict(), "status": row.status, "text": row.text, "reason": row.reason}
                for key, row in pending.ledger.entries.items()
            ],
        }
    rows = (payload or {}).get("rows", [])
    report, applications = history.load_with_applications(result_id)
    entries = record.get("entries")
    if entries is None and record.get("result_kind"):
        entries = [
            {
                "entry_key": row["entry_key"],
                "original": row["before"]["original"],
                "translation": row["text"],
                "stage": row["stage"],
            }
            for row in rows
        ]
    return {
        "result_id": result_id,
        "state": record["state"],
        "mode": record["mode"],
        "execution": record.get("entry_statuses", []),
        "results": rows,
        "target_unavailable": report["target_unavailable"],
        "sources": report["sources"],
        "applications": [
            {"operation_id": item.request.operation_id, "state": item.state.value, "receipt": item.receipt}
            for item in applications
        ],
        "merge": record.get("merge", {}),
        "merge_error": record.get("merge_error", ""),
        "error": record.get("error", ""),
        **(
            {
                "entries": entries or [],
                "unmapped": record.get("unmapped", []),
                "result_kind": record["result_kind"],
                "parse_outcome": record.get("parse_outcome"),
                "parse_diagnostics": record.get("parse_diagnostics", []),
                "raw_entries": record.get("raw_entries", []),
            }
            if record.get("result_kind")
            else {}
        ),
        "merge_evidence": load_task_merge_evidence(store.run_directory(result_id), record),
    }


class DesktopTaskResults:
    """Own a single detached run and persist its validated ledger before any live write."""

    @staticmethod
    def pin(ctx, collection):
        """Only pin live ports and the source reader on the window thread."""
        from .task_source_identity import capture_source_identity

        return task_ports(ctx), capture_source_identity(ctx, collection)

    @classmethod
    def capture(cls, ctx, collection, targets, config, terminology, *, mode, request_options=None, pinned=None):
        return cls(
            ctx,
            collection,
            targets,
            config,
            terminology,
            mode=mode,
            defer_persistence=True,
            request_options=request_options,
            pinned=pinned,
        )

    def __init__(
        self,
        ctx,
        collection,
        targets,
        config,
        terminology,
        *,
        mode,
        defer_persistence=False,
        request_options=None,
        pinned=None,
    ):
        self.ctx = ctx
        ports, source_identity = pinned or self.pin(ctx, collection)
        self.app, self.commands, self.context, self.identity, root = ports
        origin = task_origin(self.context)
        self.result_id = uuid4().hex
        self.store = _recovery_view(root, self.context)
        self.evidence = TaskMergeEvidenceStore(self.store.run_directory(self.result_id), self.result_id)
        provider = getattr(self.app, "task_result_preferences_provider", None) or TaskResultPreferences
        self.policy = ResultConflictPolicy(provider().ai_policy)
        if origin == "codex" and self.policy == ResultConflictPolicy.PREFER_INCOMING:
            self.policy = ResultConflictPolicy.KEEP_CURRENT
        self.config = config.copy_for_execution() if hasattr(config, "copy_for_execution") else deepcopy(config)
        self.terminology = terminology

        def captured_entry(entry):
            if source_identity.missing_template and entry.context is None:
                return replace(entry, metadata=tuple({**dict(entry.metadata), SOURCE_CONTEXT_KNOWN: False}.items()))
            return entry

        detached = TranslationEntryCollection(captured_entry(entry) for entry in source_identity.read())

        def frozen(entries):
            resolved = []
            for entry in entries:
                target = detached.get(entry.identity)
                if target is None or target != captured_entry(entry):
                    raise ValueError("所选词条在准备任务期间已发生变化，请重新预览范围。")
                resolved.append(target)
            return tuple(resolved)

        if mode not in {"translate", "polish", "mixed"}:
            raise ValueError(f"无效翻译任务模式：{mode}")
        if isinstance(targets, TaskEntryGroups):
            translate_entries, polish_entries = frozen(targets.translate), frozen(targets.polish)
        elif mode == "mixed":
            groups = task_entry_groups(targets, mode=mode, config=config)
            translate_entries, polish_entries = frozen(groups.translate), frozen(groups.polish)
        elif mode == "polish":
            translate_entries, polish_entries = (), frozen(targets)
        else:
            translate_entries, polish_entries = frozen(targets), ()
        source = source_identity.key
        self.task = SourceTask(
            source,
            source_identity.saved_name or source,
            source_identity.reference_path or None,
            detached,
            translate_entries,
            polish_entries,
        )
        if not self.task.entries:
            raise ValueError("本次作用域没有可处理的词条。")
        self.ledger = TaskEntryResults((self.task,), self.result_id)
        snapshot = execution_snapshot(self.config)
        inputs = [
            {
                "entry_key": entry.identity.to_dict(),
                "original": entry.original,
                "translation": entry.translation,
                "stage": entry.stage,
                "context": entry.context or "",
                "context_known": source_context_known(entry),
                "revision": entry.revision.value,
                "entry": entry.to_dict(),
            }
            for entry in self.task.entries
        ]
        sources = [
            {
                "key": source,
                "label": self.task.label,
                "translate_keys": [entry.identity.to_dict() for entry in self.task.translate_entries],
                "polish_keys": [entry.identity.to_dict() for entry in self.task.polish_entries],
                "inputs": inputs,
            }
        ]
        reference = getattr(terminology, "snapshot_ref", None)
        self.record = {
            "task_id": self.result_id,
            "origin": origin,
            "entrypoint": origin,
            "source_key": source_identity.registration,
            "owner_id": self.context.owner_id,
            "session_id": self.context.session_id,
            "project_id": self.identity[0],
            "variant_id": self.identity[1],
            "mode": mode,
            "created_at": datetime.now(UTC).isoformat(),
            "config_digest": execution_signature(self.config),
            "execution_config": snapshot,
            "state": "preparing",
            "supported": False,
            "results_only": True,
            "recovery_error": (
                "请用 translation.results 查询、translation.merge 合入已保存的成果。"
                if origin == "codex"
                else "助手成果请用 get_task_result 查询、merge_task_result 合入；此处不重新调用 AI。"
            ),
            "recovery_contract": 2,
            "overwrite": False,
            "execution_runs": [self.result_id],
            "execution_inputs": {self.result_id: sources},
            "sources": sources,
            "conflict_policy": self.policy.value,
            "request_options": request_options or {},
            **({"reference_snapshot": reference.to_dict()} if reference is not None else {}),
        }
        self.prepared = False
        self._write_lock = RLock()
        self.pending_state, self.persistence_error = "preparing", ""
        self.pending_error = ""
        if not defer_persistence:
            self.prepare(acquire=False)

    def prepare(self, *, acquire=True):
        with self._write_lock:
            self._prepare(acquire=acquire)

    def _prepare(self, *, acquire):
        if acquire:
            self.store.acquire(self.result_id)
        if self.prepared:
            return
        # A queued job may be cancelled before the worker enters prepare(). Keep
        # references only once there is a save operation that could need a retry.
        with _RUN_LOCK:
            _PENDING[self.result_id] = self
        try:
            self.record = self.store.create(self.record)
        except Exception as exc:
            self.persistence_error = str(exc)
            raise
        self.prepared = True

    def persist(self, *, state, error=""):
        with self._write_lock:
            self.pending_state, self.pending_error = state, error
            with _RUN_LOCK:
                _PENDING[self.result_id] = self
            self.retry_save()

    def retry_save(self):
        with self._write_lock:
            self._retry_save()

    def _retry_save(self):
        try:
            if not self.prepared:
                self.prepare(acquire=False)
            save_recovery_results(self.store, self.result_id, self.ledger)
            metadata = self.store.update_metadata(
                self.result_id,
                state=self.pending_state,
                error=self.pending_error,
                entry_statuses=_entry_statuses(self.ledger),
            )
            self.record.update(metadata)
        except Exception as exc:
            self.persistence_error = str(exc)
            raise
        self.persistence_error = ""
        with _RUN_LOCK:
            _PENDING.pop(self.result_id, None)

    def merge(self, *, execution=None):
        from .translation_task_merge import merge_saved_results

        # Read the checksummed durable generation; unsaved in-memory values never reach live content.
        payload = load_recovery_results(self.store, self.record)
        return merge_saved_results(
            self.ctx,
            self.store,
            self.record,
            payload,
            policy=self.policy,
            execution=execution,
            evidence=self.evidence,
        )


# Preserve the import used by existing assistant integrations.
AssistantTaskResults = DesktopTaskResults
