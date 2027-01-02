# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Preview and publish a single project-wide source update from either assistant."""

from dataclasses import asdict, dataclass, replace

from transbridge.application.contracts import RequestContext
from transbridge.application.nexus.contracts import NexusError
from transbridge.application.projects.source_update import ProjectSourceUpdateService
from transbridge.application.projects.source_update_models import BatchSourceUpdatePreview

from .migration_inputs import MigrationScope, migration_inputs
from .types import Action, Result, TaskError

_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
_CONFIRMED = {"type": "boolean", "const": True}
ACTIONS = {
    "nexus.preview_migration": Action(
        "Save the current project and preview upstream changes across all translation variants. Extract with "
        "download_task_id and output_dir, or provide archive_path, output_dir and the nexus.lookup task ID for "
        "the selected version as selection_task_id. For a manual archive or ambiguous matches, verify the version "
        "and files, then preview again with mapping_task_id, choices mapping source IDs to archive paths, and "
        "confirmed=true. For a single local file, pass source_id from nexus.bindings and replacement_path. "
        "Replacing it invalidates its adaptation record.",
        {
            "download_task_id": _TEXT,
            "output_dir": _TEXT,
            "archive_path": _TEXT,
            "selection_task_id": _TEXT,
            "mapping_task_id": _TEXT,
            "choices": {"type": "object", "minProperties": 1, "additionalProperties": _TEXT},
            "confirmed": _CONFIRMED,
            "source_id": _TEXT,
            "replacement_path": _TEXT,
        },
        inputs=("archive_path", "replacement_path"),
        outputs=("output_dir",),
    ),
    "nexus.migrate": Action(
        "After the user confirms a ready preview, use its task ID to back up and update all translation variants. "
        "No automatic translation or publication follows. After refresh, recheck the project in this "
        "window and use nexus.migration_status. Never repeat the migration to recover a missing receipt.",
        {"preview_task_id": _TEXT, "confirmed": _CONFIRMED},
        ("preview_task_id", "confirmed"),
    ),
    "nexus.migration_status": Action(
        "After refresh, check the migration that installed this project's current translation variant in "
        "this window. An unavailable status does not mean the migration failed. Never retry automatically.",
        {},
        write=False,
    ),
}


@dataclass(frozen=True, slots=True)
class CommittedMigration:
    """Public outcome only, with no dependency on the preview or submitting session."""

    variant_count: int
    backup_path: str | None

    def result(self, *, refreshed: bool) -> Result:
        return Result({
            "status": "committed",
            "backup_path": str(self.backup_path) if self.backup_path else None,
            "variant_count": self.variant_count,
            "refreshed": refreshed,
            "next": "可继续补译与复核。" if refreshed else "已提交。请重新打开工程刷新工作台，无需再次迁移。",
        })


@dataclass(slots=True)
class _Pending:
    """The queue serializes publication and cleanup of an unused preview."""

    scope: MigrationScope
    service: ProjectSourceUpdateService
    request: RequestContext
    preview: BatchSourceUpdatePreview
    released: bool = False

    def discard(self):
        if not self.released:
            self.service.discard(self.preview.token, self.request)
            self.released = True

    def commit(self, run):
        if self.released:
            raise TaskError("MIGRATION_STALE", "此预览已使用或已过期，请重新预览。")

        def verify_and_count(view) -> int:
            self.scope.check(run, view)
            if view.dirty:
                raise TaskError("MIGRATION_STALE", "预览后有新的未保存修改，请重新预览。")
            return self.preview.variant_count

        # Beginning the refresh retires the old project visit. Only this claimed,
        # owner-bound transaction may finish after that point.
        def publish():
            return self.service.commit(self.preview.token, self.request, cancelled=run.migration_cancelled)

        try:
            run.progress("正在备份工程并迁移所有翻译版本…")
            return run.migration.commit(run, publish, before_begin=verify_and_count)
        finally:
            self.discard()


def _value(result, message):
    if not result.is_success or result.value is None:
        code = result.diagnostics[0].code if result.diagnostics else "MIGRATION_FAILED"
        raise TaskError(code, message)
    return result.value


def _preview(run, params):
    scope = run.ui(lambda view: MigrationScope.capture(run, view))
    service = run.use_cases.resolve("project_source_updates")
    request = replace(run.request, project_id=run.project_id, variant_id=None, run_id=run.id)
    path = service.active_project_path(request)
    if not path:
        raise TaskError("MIGRATION_PROJECT", "请先打开本地翻译工程。")
    sources = _value(service.list_sources(path, request), "无法读取工程来源，请重新打开工程后再试。")
    inputs = migration_inputs(run, params, sources, scope)
    if isinstance(inputs, Result):
        return inputs
    pairs, adaptation = inputs
    run.ui(lambda view: scope.check(run, view))
    run.migration.save(run)
    run.ui(lambda view: scope.check(run, view))
    run.progress("正在比较全部翻译版本…")
    result = service.prepare_batch(path, pairs, request, cancelled=run.cancelled, nexus_adaptation=adaptation)
    if not result.is_success:
        run.check()
    preview = _value(result, "无法预览迁移，请核对已保存的来源、新版文件及配套资源。")
    pending = _Pending(scope, service, request, preview)
    try:
        run.check()
        run.ui(lambda view: scope.check(run, view))
        data = {
            "status": "ready",
            "variant_count": preview.variant_count,
            "version": adaptation.version if adaptation else None,
            "version_id": adaptation.version_id if adaptation else None,
            "differences": [
                {"source_id": source_id, **asdict(diff)}
                for (source_id, _), diff in zip(pairs, preview.differences, strict=True)
            ],
        }
        return Result(data, pending, cleanup=pending.discard)
    except Exception:
        pending.discard()
        raise


def _migrate(run, params):
    if params.get("confirmed") is not True:
        raise TaskError("MIGRATION_CONFIRM", "请先核对迁移预览并确认更新。")
    preview_id = params["preview_task_id"]
    pending = run.previous(preview_id, "nexus.preview_migration").private
    if not isinstance(pending, _Pending):
        raise TaskError("MIGRATION_PREVIEW", "请先完成文件配对并生成迁移预览。")
    run.consume(preview_id, "nexus.preview_migration")
    result, refreshed = pending.commit(run)
    committed = _value(result, "迁移未完成，请检查工程和源文件是否有修改，并重新预览。")
    return CommittedMigration(pending.preview.variant_count, committed.backup_path).result(refreshed=refreshed)


def execute(run, action: str, params: dict) -> Result:
    run.check()
    try:
        if action == "nexus.preview_migration":
            return _preview(run, params)
        if action == "nexus.migrate":
            return _migrate(run, params)
        if action == "nexus.migration_status":
            installed = run.migration.status(run)
            return installed.result(refreshed=True) if installed else Result({"status": "unavailable"})
    except NexusError as exc:
        run.check()
        raise TaskError("MIGRATION_INPUT", str(exc)) from exc
    raise TaskError("UNKNOWN_ACTION", "无法识别这个迁移操作。")
