# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project evidence from lifecycle receipts and the writes they actually stage."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path

from transbridge.application.entry_log import record_entries
from transbridge.application.local_logs import start_group

from .save_result import translations_were_saved

_saving = ContextVar("project_save_group", default=None)


def receipt(result):
    return {"outcome": result.outcome.value, "codes": [item.code for item in result.diagnostics]}


def observe_save(save):
    @wraps(save)
    def observe(service, context, **options):
        active = service.active
        name = active.project.envelope.data.get("name", "") if active else ""
        group = start_group("project", "保存工程", name=name, run_id=context.run_id or "")
        if not group.enabled:
            return save(service, context, **options)
        token = _saving.set(group)
        status = "failed"
        try:
            if active:
                group.event("requested", **active.summary())
            result = save(service, context, **options)
            status = result.outcome.value
            summary = result.value or {}
            group.event(
                "save",
                **receipt(result),
                translations_saved=bool(summary) and (result.is_success or translations_were_saved(result)),
                **{
                    key: summary[key]
                    for key in (
                        "project_id",
                        "variant_id",
                        "persisted_project_revision",
                        "persisted_variant_revision",
                        "dirty",
                        "source_content_complete",
                    )
                    if key in summary
                },
            )
            return result
        except Exception as exc:
            group.event("save_error", error=type(exc).__name__)
            raise
        finally:
            _saving.reset(token)
            group.close(status)

    return observe


@contextmanager
def storage_write(mutation, path, *, creating=False):
    """Include standalone durable writes as well as an explicit save's transaction."""
    parent = None if creating else _saving.get()
    project = mutation.project.envelope
    group = parent or start_group("project", "创建工程" if creating else "保存译文", name=project.data.get("name", ""))
    if not group.enabled:
        yield
        return
    status = "failed"
    try:
        variant = mutation.variant
        group.event(
            "transaction",
            path=str(path),
            project_id=project.identity,
            project_revision=project.revision,
            variant_id=variant.ref.identity.value if variant else None,
            variant_revision=variant.revision if variant else None,
            application_ids=[item[0] for item in getattr(mutation, "applications", ())],
        )
        for source in mutation.extracted_sources if creating else mutation.source_additions:
            group.event("source", source=source.reference_path, name=source.name, format=source.format_id.value)
            if creating:
                record_entries(
                    group,
                    (row for row in source.entries if row.state.translation),
                    source=source.reference_path,
                )
        if not creating and variant is not None and variant.revision != mutation.expected_persisted_revision:
            changes = variant.entries if mutation.entry_changes is None else mutation.entry_changes
            record_entries(group, changes, kind="changes")
        yield
        status = "completed"
        group.event("commit", path=str(path), committed=True)
    except Exception as exc:
        group.event("commit", path=str(path), committed=None, error=type(exc).__name__)
        raise
    finally:
        if parent is None:
            group.close(status)


def record_open(path, context, result, *, prepared=None, target_variant_id=None):
    group = start_group("project", "打开工程", name=prepared.name if prepared else "", run_id=context.run_id or "")
    if not group.enabled:
        return
    try:
        if prepared is None:
            group.event("open", path=str(path), variant_id=target_variant_id, phase="prepare", **receipt(result))
            return
        active = prepared.records.active
        group.event("open", path=str(path), phase="activate", **active.summary(), **receipt(result))
        reader = prepared.records.paged_read
        if reader is not None:
            for item in reader.sources:
                group.event(
                    "source",
                    source=item.info.reference_path,
                    name=item.info.name,
                    count=item.count,
                    source_id=item.key,
                    format=item.info.format_id.value,
                )
        else:
            for item in prepared.hydrations:
                group.event(
                    "source",
                    source=item.reference_location or item.location,
                    source_id=item.source_id,
                    count=len(item.entries),
                    format=item.format_id.value,
                )
    except Exception as exc:
        group.mark_incomplete()
        group.event("incomplete", section="open", error=type(exc).__name__)
    finally:
        group.close(result.outcome.value)


@contextmanager
def recovery_backup(destination, stamp):
    group = start_group("project", "备份工程", name=Path(destination).stem)
    fields = dict(zip(("project_id", "variant_id", "project_revision", "variant_revision"), stamp[1:5]))
    try:
        yield group
    except Exception as exc:
        group.event("backup", target=str(destination), published=False, error=type(exc).__name__, **fields)
        group.close("failed")
        raise
    else:
        group.event("backup", target=str(destination), published=True, verified=True, **fields)
        group.close("completed")


def observe_provisioning(prepare):
    @wraps(prepare)
    def observe(service, request, context):
        result = prepare(service, request, context)
        if not hasattr(request, "sources"):
            return result
        group = start_group("project", "导入工程来源", name=request.project_name, run_id=context.run_id or "")
        group.event(
            "prepare_project",
            project_id=getattr(result.value, "project_id", None),
            variant_id=getattr(result.value, "variant_id", None),
            sources=[source.location for source in request.sources],
            translations=[source.location for source in request.migration_sources],
            **receipt(result),
        )
        group.close(result.outcome.value)
        return result

    return observe


def record_acknowledgement(request, value, *, saved):
    group = start_group("project", "保存任务记录", name=request.project_id, run_id=request.run_id)
    group.event(
        "task_record",
        project_id=request.project_id,
        variant_id=request.variant_id,
        operation_id=request.operation_id,
        project_revision=value["project_revision"],
        variant_revision=value["variant_revision"],
        project_committed=True,
        confirmed_count=len(value["entries"]),
        task_record_saved=saved,
    )
    group.close("completed" if saved else "partial")


@contextmanager
def package_transfer(path, context, *, export):
    category, action = ("export", "导出工程包") if export else ("project", "导入工程包")
    group = start_group(category, action, name=Path(path).stem, run_id=getattr(context, "run_id", None) or "")
    group.event("package", path=str(path))
    try:
        yield group
    except Exception as exc:
        group.event("package_error", error=type(exc).__name__)
        group.close("failed")
        raise
    else:
        group.close("completed")
