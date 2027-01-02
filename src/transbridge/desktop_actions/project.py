# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Navigate local projects and versions, inspect the workbench and edit label memberships."""

from pathlib import PureWindowsPath

from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.security import diagnostic_exception_text
from transbridge.application.workbench_filters import entry_label_key
from transbridge.application.workbench_labels import LabelAliases, WorkbenchLabels, label_catalog, resolve_label_id
from transbridge.application.workbench_overview import collection_summary, statistics_summary, workbench_state

from .scope import TARGET_PROPERTIES
from .source_read import SourceVersion, read_stable_scope

_PAGE = {
    "offset": {"type": "integer", "minimum": 0, "default": 0},
    "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 100},
}
_NAME = {"type": "string", "minLength": 1, "maxLength": 256}
_MEMBERSHIP = {"label_id": _NAME, "name": _NAME, **TARGET_PROPERTIES}
_CHOICE = "Supply label_id or a unique name and one explicit scope or list of row refs."
_DISPLAY_NAME = {"type": "string", "minLength": 1, "maxLength": 80, "pattern": r"\S"}
_ID = {"type": "string", "minLength": 1, "maxLength": 64, "pattern": r"\S"}


def _navigation(description, properties, required):
    return Action(
        f"{description} Pass expected_target=app.context.snapshot().target_id as a keyword to tasks.start. "
        "Unsaved changes block navigation unless the user requests save_current=true.",
        {**properties, "save_current": {"type": "boolean", "default": False}},
        (required,),
    )


_NAVIGATION = {
    "project.create": _navigation(
        "Create and open a local project with an initial translation variant.",
        {"name": _DISPLAY_NAME, "variant_name": {**_DISPLAY_NAME, "default": "默认"}},
        "name",
    ),
    "project.open": _navigation(
        "Open a local project by the exact project_id from project.list.", {"project_id": _ID}, "project_id"
    ),
    "project.create_variant": _navigation(
        "Create and activate a translation variant. Set copy_active=true to copy the active variant.",
        {"name": _DISPLAY_NAME, "copy_active": {"type": "boolean", "default": False}},
        "name",
    ),
    "project.switch_variant": _navigation(
        "Activate a translation variant by the exact variant_id from project.variants.",
        {"variant_id": _ID},
        "variant_id",
    ),
}
NAVIGATION_ACTIONS = frozenset(_NAVIGATION)

ACTIONS = {
    **_NAVIGATION,
    "project.list": Action("List local project names and IDs without opening them.", _PAGE, write=False),
    "project.state": Action("Inspect the active project, translation variant, file and filters.", {}, write=False),
    "project.variants": Action("List translation variants in the current project.", _PAGE, write=False),
    "project.files": Action(
        "List files in this project. Use the exact key from files with project.switch.", _PAGE, write=False
    ),
    "project.switch": Action(
        "Activate a registered file from project.files in this version. Discard old row references and scopes.",
        {"key": {"type": "string", "minLength": 1}},
        ("key",),
    ),
    "project.statistics": Action(
        "Count entries by stage, category and label. Defaults to the entire current file.",
        TARGET_PROPERTIES,
        write=False,
    ),
    "labels.list": Action(
        "List label definitions and counts. Defaults to the entire current file.",
        {**_PAGE, **TARGET_PROPERTIES},
        write=False,
    ),
    "labels.create": Action(
        "Create a workbench label without assigning it.",
        {"name": _NAME, "color": {"type": "string", "pattern": "^#[a-fA-F0-9]{6}$", "default": "#409EFF"}},
        ("name",),
    ),
    "labels.assign": Action(f"Assign a label to one or many entries. {_CHOICE}", _MEMBERSHIP),
    "labels.remove": Action(f"Remove a label from entries, keeping its definition. {_CHOICE}", _MEMBERSHIP),
}


def _page(field, rows, params):
    offset, limit = int(params.get("offset", 0)), int(params.get("limit", 100))
    end = offset + limit
    return {field: rows[offset:end], "total": len(rows), "next_offset": end if end < len(rows) else None}


def _projects(run, params):
    catalog, project_id = run.ui(lambda ctx: (ctx.project_catalog, ctx.active_project_id))
    if catalog is None:
        raise TaskError("UNAVAILABLE", "工程目录服务不可用。")
    snapshot = catalog.list_projects()
    run.check()
    projects = [
        {"project_id": item.project_id, "name": item.name, "is_active": item.project_id == project_id}
        for item in snapshot.projects
    ]
    return {**_page("projects", projects, params), "diagnostic_count": len(snapshot.diagnostics)}


def _variants(ctx, params):
    page = _page("variants", ctx.project_variants, params)
    page["variants"] = [
        {"variant_id": item["id"], "name": item["name"], "is_active": item["id"] == ctx.active_variant_id}
        for item in page["variants"]
    ]
    return page


def _file(key, slot, active_key):
    return {
        **collection_summary(key, slot, active_key),
        "name": PureWindowsPath(slot.reference_path).name if slot.reference_path else slot.content_name(key),
        "source_id": slot.source_id,
        "format_id": slot.format_id,
    }


def _files(ctx, params):
    page = _page("files", tuple(ctx.slots.items()), params)
    page["files"] = [_file(key, slot, ctx.active_key) for key, slot in page["files"]]
    return page


def _state(ctx):
    return {
        **workbench_state(ctx, ctx.filter_state),
        "project_id": ctx.active_project_id,
        "variant_id": ctx.active_variant_id,
        "file": _file(ctx.active_key, ctx.active_slot, ctx.active_key) if ctx.active_slot is not None else None,
        "dirty": ctx.dirty,
    }


def _statistics(run, action, params):
    read = run.ui(lambda ctx: ctx.workbench_statistics)
    keys = None if run.keys is None else frozenset(run.keys)
    statistics, library = read_stable_scope(run, lambda collection, labels: (read(collection, keys=keys), labels))
    if keys is not None and statistics.summary.total != len(keys):
        raise TaskError("READ_STALE", "部分词条已不属于当前来源，已停止统计。")
    if action == "labels.list":
        return _page("labels", label_catalog(library, statistics.labels), params)
    return statistics_summary(statistics)


def _label_input(ctx, *, create):
    """Freeze the source on the UI thread, leaving paged reads to the task worker."""
    if ctx.editable_projection() is None:
        raise TaskError("READ_ONLY", "当前工作台不可编辑。")
    # The Variant command receives exact changes only. Read prior memberships from the
    # pinned row source on the worker, never by projecting all entries onto the UI thread.
    before = {}, ctx.label_library
    read = None
    if not create:
        source = ctx.collection
        if source is None:
            raise TaskError("SOURCE_REQUIRED", "当前没有打开的翻译来源。")
        if hasattr(source, "freeze_query_rows"):
            read = source.freeze_query_rows()
        else:
            labels_for_entry = ctx.freeze_entry_labels()
            entries = iter(source)

            def read():
                return ((entry, entry_label_key(entry), labels_for_entry(entry)) for entry in entries)

    return before, SourceVersion.capture(ctx), read


def _target_rows(run, rows):
    """Validate all aliases before the label command can commit any change."""
    requested = None if run.keys is None else set(run.keys)
    if requested is not None and not requested:
        return
    aliases = LabelAliases()
    targets = set()
    for index, row in enumerate(rows):
        if index % 128 == 0:
            run.check()
        entry, key, _ = row
        aliases.observe(entry, key)
        if requested is not None:
            if entry.identity not in requested:
                continue
            requested.remove(entry.identity)
        targets.add(key)
        yield row
    if requested:
        raise TaskError("READ_STALE", "部分词条已不属于当前来源，未修改标签。")
    aliases.require_unique(targets)


def _change_label(run, action, params):
    create = action == "labels.create"
    if not create:
        if ("scope" in params) == ("refs" in params):
            raise TaskError("INVALID_ARGUMENT", "标签修改范围必须由 scope 或 refs 其中一项指定。")
        if run.keys is None and params.get("scope") != "source":
            raise TaskError("SCOPE_DENIED", "无法确定标签修改范围，未修改标签。")
        if ("label_id" in params) == ("name" in params):
            raise TaskError("INVALID_ARGUMENT", "标签 ID 和唯一名称必须且只能指定一项。")
    execution = run.execution()
    before, revision, read = run.ui(lambda ctx: _label_input(ctx, create=create))
    memberships, library = before

    def commit(labels, definitions, changes):
        def apply(ctx):
            run.require_editable(changes.keys())
            if SourceVersion.capture(ctx) != revision:
                raise TaskError("READ_STALE", "词条或标签已变化，未提交标签修改。")
            execution.commit_label_state(
                labels,
                definitions,
                before=before,
                expected_variant_revision=revision.variant_revision,
                exact_changes=changes,
            )
            return True

        return run.ui(apply)

    commands = WorkbenchLabels(commit)
    name = params.get("name", "").strip()
    if create:
        if not name:
            raise TaskError("INVALID_ARGUMENT", "标签名称为空。")
        if any(label.get("name") == name for label in library.values()):
            raise TaskError("INVALID_ARGUMENT", "同名标签已存在。")
        color = params.get("color", "#409EFF")
        _, updated = commands.create_many(memberships, library, {}, name, (color,))
        (label_id,) = updated.keys() - library.keys()
        return {"label_id": label_id, "name": name, "color": color}

    label_id = params.get("label_id") or resolve_label_id(library, name)
    if label_id not in library:
        raise TaskError("INVALID_ARGUMENT", "当前翻译版本中不存在该标签。")
    assign = action == "labels.assign"
    count = commands.toggle_rows(memberships, library, _target_rows(run, read()), label_id, checked=assign)
    if not count and run.ui(SourceVersion.capture) != revision:
        raise TaskError("READ_STALE", "词条或标签已变化，未提交标签修改。")
    return {"label_id": label_id, "assigned_count" if assign else "removed_count": count}


def execute(run, action: str, params: dict) -> Result:
    if action in NAVIGATION_ACTIONS:
        return Result(run.navigate(action, params))
    if action == "project.switch":
        return Result(run.switch(params["key"]))
    try:
        if action == "project.list":
            return Result(_projects(run, params))
        if action == "project.state":
            return Result(run.ui(_state))
        if action == "project.variants":
            return Result(run.ui(lambda ctx: _variants(ctx, params)))
        if action == "project.files":
            return Result(run.ui(lambda ctx: _files(ctx, params)))
        if action in ("project.statistics", "labels.list"):
            return Result(_statistics(run, action, params))
        if action in ("labels.create", "labels.assign", "labels.remove"):
            return Result(_change_label(run, action, params))
        raise TaskError("INVALID_ARGUMENT", "未知工程操作。")
    except (ValueError, RuntimeError, OSError) as exc:
        raise TaskError("PROJECT_ACTION_FAILED", f"工程操作异常：{diagnostic_exception_text(exc)}") from exc
