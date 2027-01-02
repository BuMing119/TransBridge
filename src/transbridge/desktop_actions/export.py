# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Write the selected sources through the desktop's validated publication pipeline."""

from dataclasses import dataclass
from pathlib import Path

from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.contracts import DomainError, RequestContext
from transbridge.application.io import FormatId
from transbridge.application.io.json_export import (
    JSON_EXPORT_FORMATS,
    JsonExportDraft,
    JsonExportWorkload,
    preflight_json_export,
)
from transbridge.application.io.native_write import ORIGINAL, directory_output_filename, native_write_draft
from transbridge.application.io.publish import ImmediateCommitGuard
from transbridge.application.io.write_back import publication_receipt
from transbridge.application.mod_tasks.paths import absolute_path
from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.security import diagnostic_exception_text
from transbridge.smart_assistant.tools.file_undo_capture import authorize_file_outputs, capture_file_command
from transbridge.smart_assistant.tools.text_encoding import effective_text_encodings
from transbridge.smart_assistant.tools.write_back_preparation import (
    capture_write_sources,
    prepare_write_back,
    project_plugin_sources,
    registered_plugin,
    write_preflight_service,
)

from .paths import file_request

_PATH = {"type": "string", "minLength": 1}
_OUTPUTS = {
    "source_keys": {
        "type": "array",
        "items": {"type": "string", "minLength": 1},
        "uniqueItems": True,
        "minItems": 1,
        "description": "Exact keys from project.files. Omit for the active source unless using auto.",
    },
    "output_dir": {**_PATH, "description": "Absolute local output directory. Required for batch save-as."},
    "path": {**_PATH, "description": "Absolute local output path for a single non-plugin file."},
    "overwrite": {"type": "boolean", "description": "Allow replacing existing outputs with backups only on request."},
}
ACTIONS = {
    "export.write_back": Action(
        "Write selected files with validation and backups. Use auto with source_keys for native formats. "
        "Native plugins retain their names. Use output_dir to save copies, or destination_mode=original "
        "and overwrite=true to replace verified plugins. Check result.outcome, artifacts and batch outcomes.",
        {
            **_OUTPUTS,
            "target": {"enum": ["auto", "esp", "eet", "xt", "strings", "sst"]},
            "destination_mode": {"enum": ["directory", "original"]},
            "input_plugin": {**_PATH, "description": "Matching input plugin for one source. Temporary by default."},
            "input_plugins": {"type": "object", "additionalProperties": _PATH},
            "remember_plugins": {
                "type": "boolean",
                "default": False,
                "description": "Only on explicit request, save each matching input_plugin or input_plugins path "
                "to the project after its output passes preflight, before writing files.",
            },
            "pack_bsa": {"type": "boolean", "description": "Pack localized STRINGS into BSA instead of loose files."},
        },
        ("target",),
        inputs=("input_plugin",),
        outputs=("output_dir", "path"),
    ),
    "export.json": Action(
        "Export ParaTranz JSON or DSD JSON through the desktop exporter. DSD requires plugin or DSD sources. "
        "Check result.outcome, artifacts and batch outcomes.",
        {**_OUTPUTS, "target": {"enum": sorted(fmt.value for fmt in JSON_EXPORT_FORMATS)}},
        ("target",),
        outputs=("output_dir", "path"),
    ),
}


def _request(ctx, params, sources):
    request = ctx.request_context
    directory, path = params.get("output_dir"), params.get("path")
    original = params.get("destination_mode") == ORIGINAL
    if sum(map(bool, (directory, path, original))) != 1:
        raise TaskError("WRITE_DESTINATION_INVALID", "输出目录、输出文件和原插件必须且只能指定一项。")
    if path and len(sources) > 1:
        raise TaskError("WRITE_BATCH_PATH_INVALID", "批量导出需要输出目录 output_dir，不能指定单个文件。")
    if original and not params.get("overwrite"):
        raise TaskError("OVERWRITE_CONFIRMED", "写回原插件需要先明确授权覆盖。")
    remember = params.get("remember_plugins", False)
    if remember and not (params.get("input_plugin") or params.get("input_plugins")):
        raise TaskError("WRITE_PLUGIN_INPUT_INVALID", "保存来源路径需要提供 input_plugin 或 input_plugins。")
    project = None
    roots = []
    if not original:
        output = absolute_path(directory) if directory else absolute_path(path).parent
        while not output.exists() and output != output.parent:
            output = output.parent
        roots.append(output)
    if params["target"] in {"esp", "strings", "auto"}:
        for source in sources:
            snapshot = source.snapshot
            if snapshot.format_id is not FormatId.PLUGIN_SSE:
                continue
            plugin = params.get("input_plugin") or params.get("input_plugins", {}).get(source.key)
            automatic = not plugin and (original or snapshot.content is None)
            if source.source_id and project is None and (automatic or remember):
                project = project_plugin_sources(ctx, request)
            if remember and plugin and not (source.source_id and project is not None):
                raise TaskError("WRITE_PLUGIN_INPUT_INVALID", f"来源 {source.key} 未登记，无法保存插件路径。")
            if automatic:
                # A loaded slot can predate a path repair made by the desktop or a previous job.
                if project is not None and source.source_id:
                    plugin = registered_plugin(project, source, snapshot).reference_path
                else:
                    plugin = source.reference_path or snapshot.source.uri
                if not Path(plugin).is_absolute():
                    raise TaskError("WRITE_PLUGIN_INPUT_REQUIRED", f"来源 {source.key} 没有匹配插件的绝对路径。")
            if plugin:
                location = absolute_path(plugin)
                if not location.is_file():
                    raise TaskError("WRITE_PLUGIN_INPUT_REQUIRED", f"来源 {source.key} 的匹配插件文件不可用。")
                roots.append(location.parent)
    return file_request(request, *roots), project


@dataclass(frozen=True, slots=True)
class _Publication:
    run: object
    revision: tuple
    cancellation: object
    ref: RequestContext

    def active(self):
        return not self.run.cancelled() and self.run.ui(
            lambda app: (app.project_revision, app.variant_revision) == self.revision
        )

    def publish_commit_guard(self):
        # Each batch member needs its own single-use permit. A later refusal
        # must preserve the receipts for any siblings already published.
        return ImmediateCommitGuard(self.run.id, active=self.active)

    def check_reference(self, source):
        def matches(app):
            slot = app.slots.get(source.key)
            return (
                (app.project_revision, app.variant_revision) == self.revision
                and slot is not None
                and slot.source_id == source.source_id
                and slot.source_namespace == source.namespace
                and slot.source_snapshot is source.snapshot
                and slot.collection.collection_revision.value == source.revision
            )

        if not self.run.ui(matches):
            raise TaskError("WRITE_SOURCE_CHANGED", "来源或工程版本已变化，已停止后续导出。")
        self.run.check()

    def publish(self, ctx, paths, workload):
        self.run.check()
        if not self.active():
            raise TaskError("WRITE_SOURCE_CHANGED", "当前工程内容已变化，已停止后续导出。")
        self.run.progress("正在写出、回读校验并保存文件")
        return capture_file_command(ctx, paths, lambda: workload(self))


def _native(publication, ctx, params, sources, project):
    prepared = prepare_write_back(
        params,
        ctx,
        sources=sources,
        remember_plugins=params.get("remember_plugins", False),
        check_path=absolute_path,
        project=project,
        before_remember=publication.check_reference,
    )
    if not prepared.capture_paths and not prepared.is_batch:
        blocked = prepared.blocked()
        raise TaskError(blocked[0][1], "；".join(f"{key}：{message}" for key, _code, message in blocked))
    result = publication.publish(ctx, prepared.capture_paths, prepared.workload())
    return prepared.receipt(result)


def _json(publication, ctx, params, sources):
    target = FormatId(params["target"])
    encodings = effective_text_encodings(ctx, ctx.request_context)
    drafts = []
    for source in sources:
        publication.run.check()
        snapshot = source.read_template()
        path = params.get("path")
        if not path:
            filename = directory_output_filename(snapshot.source.display_name or snapshot.source.uri, target)
            path = str(Path(params["output_dir"]) / filename)
        drafts.append(
            native_write_draft(
                snapshot,
                tuple(entry.snapshot() for entry in source.read_entries()),
                source.revision,
                ctx.request_context,
                snapshot.format_id,
                str(absolute_path(path)),
                encodings=encodings,
                overwrite=params.get("overwrite", False),
                pack_bsa=False,
                source_id=source.source_id or "",
                reference_path=source.reference_path,
            )
        )
    paths = authorize_file_outputs(ctx, [draft.target_path for draft in drafts])
    draft = JsonExportDraft(tuple(drafts), target, params.get("output_dir", ""), is_batch=len(drafts) > 1)
    checked = preflight_json_export(draft, write_preflight_service(ctx))
    if not checked.ready:
        blocked = [item for item in checked.checks if not item.passed and not item.warning]
        raise TaskError(blocked[0].code, "；".join(item.message for item in blocked))
    result = publication.publish(ctx, paths, JsonExportWorkload(checked))
    return publication_receipt(result, [source.key for source in sources], list(map(str, paths)))


def execute(run, action, params):
    if action not in ACTIONS:
        raise TaskError("INVALID_ARGUMENT", "未知导出操作。")
    ctx = run.execution()
    run.progress("正在核对来源、输出位置和译名方案")
    try:
        revision, sources = run.ui(
            lambda app: ((app.project_revision, app.variant_revision), capture_write_sources(params, ctx))
        )
        ctx.request_context, project = _request(ctx, params, sources)
        publication = _Publication(run, revision, ctx.cancellation_token, ctx.request_context)
        if action == "export.write_back":
            return Result(_native(publication, ctx, params, sources, project))
        return Result(_json(publication, ctx, params, sources))
    except RequestError as exc:
        raise TaskError(exc.code, str(exc)) from exc
    except DomainError as exc:
        raise TaskError(exc.code, exc.message) from exc
    except (OSError, ValueError) as exc:
        raise TaskError("EXPORT_FAILED", diagnostic_exception_text(exc)) from exc
