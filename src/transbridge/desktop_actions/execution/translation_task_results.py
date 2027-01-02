# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Durable desktop task inputs and results over the shared AI task recovery store."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
import logging
from threading import RLock
from uuid import uuid4

from transbridge.application.preflight.inputs import SOURCE_CONTEXT_KNOWN
from transbridge.application.tasks.desktop_scope import is_workbench_origin, require_task_owner, task_origin
from transbridge.application.translation.result_merge import ResultConflictPolicy
from transbridge.application.translation.task_config_snapshot import execution_signature, execution_snapshot
from transbridge.application.translation.task_entry_results import TaskEntryResults
from transbridge.application.translation.task_merge_evidence import TaskMergeEvidenceStore
from transbridge.application.translation.task_result_recovery import (
    load_recovery_results,
    recovery_result_rows,
    save_recovery_results,
    source_context_known,
)
from transbridge.application.translation.task_scope import SourceTask, TaskEntryGroups, task_entry_groups
from transbridge.config.task_results import TaskResultPreferences
from transbridge.converter.translation_entry_collection import TranslationEntryCollection

from .task_runtime_bridge import task_request_context

logger = logging.getLogger(__name__)
_RUN_LOCK = RLock()
_PENDING = {}
_MERGE_PENDING = {}


def _caller(ctx):
    app = getattr(ctx, "app_context", None) or ctx
    return app, task_request_context(ctx)


def task_ports(ctx, *, record=None):
    app, context = _caller(ctx)
    identity = getattr(app, "active_version_identity", None)
    if record is not None:
        require_task_owner(record, context)
        if (record["project_id"], record["variant_id"]) != identity:
            raise ValueError("任务对应的工程版本已切换，成果已保留，请切回原版本再合入。")
    commands = getattr(app, "project_commands", None)
    if identity is None or commands is None:
        raise ValueError("权威工程版本或任务结果保存服务不可用，请先打开工程。")
    captured = getattr(ctx, "captured_version_identity", identity)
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


def pending_result_snapshots(context, result_id=None):
    """Read detached, caller-scoped pending records without saving or starting a merge."""
    # Writers take the task lock before the registry lock. Never hold both here.
    with _RUN_LOCK:
        pending = tuple(_PENDING.values()) if result_id is None else (_PENDING.get(result_id),)
    for task in pending:
        if task is None or not task.persistence_error:
            continue
        try:
            require_task_owner(task.record, context)
        except ValueError:
            continue
        with task._write_lock:
            if not task.persistence_error:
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
                state="persistence_failed",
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


@contextmanager
def locked_task_result(ctx, result_id, *, acquire):
    """Resolve ownership before locking. Load the final candidates and receipts under the lease."""
    app, context = _caller(ctx)
    store = _recovery_view(_result_location(app), context)
    with _RUN_LOCK:
        pending = _PENDING.get(result_id)
    if pending is not None:
        require_task_owner(pending.record, context)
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
        require_task_owner(pending.record, context)
        pending.retry_save()
    record = store.load(result_id)
    require_task_owner(record, context)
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
            logger.warning("重试保存任务 %s 合入回执失败，保留待重试记录", result_id, exc_info=True)
        else:
            with _RUN_LOCK:
                _MERGE_PENDING.pop(result_id, None)
    payload = store.load_results(result_id) if record.get("result_kind") else load_recovery_results(store, record)
    return store, record, payload


def defer_merge_receipt(result_id, *, evidence, summary, rows):
    """Keep the original merge evidence available for an explicit retry under the result lease."""
    with _RUN_LOCK:
        _MERGE_PENDING[result_id] = evidence, summary, rows


class DesktopTaskResults:
    """Own a single detached run and persist its validated ledger before any live write."""

    @staticmethod
    def pin(ctx, collection):
        """Only pin live ports and the source reader on the window thread."""
        from .task_source_identity import capture_source_identity

        return task_ports(ctx), capture_source_identity(ctx, collection)

    def __init__(
        self,
        ctx,
        collection,
        targets,
        config,
        terminology,
        *,
        mode,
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
        if is_workbench_origin(origin) and self.policy == ResultConflictPolicy.PREFER_INCOMING:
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
            "recovery_error": "请用 translation.results 查询、translation.merge 合入已保存的成果。",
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
