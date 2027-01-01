# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare and submit one Nexus release from either conversation surface."""

from dataclasses import asdict, replace
from pathlib import Path

from transbridge.application.nexus.contracts import NexusAccount, NexusError, Selection
from transbridge.application.nexus.journal import ReleaseConflict, ReleaseRecord
from transbridge.application.nexus.privacy import safe_detail, validate_public_text
from transbridge.application.nexus.release import ReleaseService
from transbridge.application.nexus.release_archive import ReleaseArchive, inspect_archive
from transbridge.application.nexus.release_plan import ReleaseMetadata, ReleasePlan, ReleaseScope, confirm, preflight
from transbridge.application.nexus.release_text import description_diff
from transbridge.application.nexus.update_check import compare_chain
from transbridge.application.preflight.operation import PreflightCheckStatus
from transbridge.application.tasks import TaskCancelled

from .paths import absolute_path
from .types import Action, Result, TaskError

_METADATA = {
    "name": {
        "type": "string",
        "minLength": 1,
        "maxLength": 50,
        "description": "Nexus display name using English letters or digits.",
    },
    "version": {"type": "string", "minLength": 1, "maxLength": 50},
    "category": {"type": "string", "enum": ["main", "optional", "miscellaneous"]},
    "description": {"type": "string", "maxLength": 255, "description": "File description."},
    "archive_previous": {"type": "boolean", "description": "Archive the previous version when updating a file."},
    "sync_version": {"type": "boolean", "description": "Set the mod page version to the file version."},
    "changelog": {"type": "string", "maxLength": 65535, "description": "Changelog entry to append."},
    "summary": {"type": "string", "maxLength": 350, "description": "Replace the page summary. Omit to keep it."},
    "page_description": {"type": "string", "description": "Replace the page description. Omit to keep it."},
}
_TASK_ID = {"type": "string", "minLength": 1}
_RELEASE_ID = {"type": "string", "pattern": "^[0-9a-f]{32}$", "description": "Release ID from local history."}
_MEMBERS_LIMIT = 50

ACTIONS = {
    "nexus.preview_release": Action(
        "Preview a translation release on an existing Nexus page. Supply exactly one archive path, package task ID "
        "or FOMOD task ID. Show the account, page, file, version, additional changes and warnings, then wait for "
        f"user confirmation. The preview lists up to {_MEMBERS_LIMIT} archive members.",
        {
            "page_id": {"type": "integer", "minimum": 1, "maximum": 9_999_999_999},
            "file_id": {"type": "string", "minLength": 1, "description": "File ID to update. Omit to add a new file."},
            "archive_path": {"type": "string", "minLength": 1, "description": "Absolute path to a ZIP or 7z package."},
            "package_task_id": {**_TASK_ID, "description": "ID of a successful nexus.package task."},
            "fomod_task_id": {
                **_TASK_ID,
                "description": "ID of a fomod.translate or fomod.resume task that built a package.",
            },
            **_METADATA,
        },
        ("page_id", "name", "version"),
        inputs=("archive_path",),
        write=False,
    ),
    "nexus.publish": Action(
        "Upload and publish publicly on Nexus Mods only after the user explicitly confirms this preview's target "
        "and changes. If the result is uncertain, check release history and avoid resubmitting.",
        {"preview_task_id": _TASK_ID, "confirmed": {"type": "boolean", "const": True}},
        ("preview_task_id", "confirmed"),
    ),
    "nexus.releases": Action(
        "Read local release history for the current Nexus account, optionally by release_id. No uploads are retried.",
        {
            "release_id": _RELEASE_ID,
            "limit": {"type": "integer", "minimum": 1, "maximum": 50},
        },
        write=False,
    ),
    "nexus.verify_release": Action(
        "Check uncertain release steps against Nexus Mods. Update local records only with sufficient evidence. "
        "This never retries an upload or publication.",
        {"release_id": _RELEASE_ID},
        ("release_id",),
        write=False,
    ),
}


def _archive(run, params: dict) -> ReleaseArchive:
    if sum(key in params for key in ("archive_path", "package_task_id", "fomod_task_id")) != 1:
        raise TaskError("INVALID_ARCHIVE", "请选择一个本地汉化包、打包任务或 FOMOD 成品任务。")
    if "package_task_id" in params:
        from .package import packaged_archive

        path, digest = packaged_archive(run, params["package_task_id"])
        return inspect_archive(absolute_path(path), expected_sha256=digest)
    if "fomod_task_id" in params:
        from .fomod import published_archive

        path, digest, summary = published_archive(run, params["fomod_task_id"])
        return inspect_archive(absolute_path(path), expected_sha256=digest, fomod=summary)
    return inspect_archive(absolute_path(params["archive_path"]))


def _target(run, page_id: int, file_id: str | None) -> Selection:
    catalog = run.nexus.catalog(run.generation)
    # refresh rechecks page ownership and fetches the original summary for the
    # comparison before upload. A missing file must never mean "create".
    page = catalog.lookup(page_id, verify_owner=False)
    if page.page_id != page_id:
        raise NexusError("页面编号不匹配，请重新选择。")
    run.check()
    selected = catalog.refresh(Selection(page))
    if file_id is None:
        return selected
    file = next((item for item in selected.files if item.file_id == file_id), None)
    if file is None:
        raise NexusError("没有在这个页面找到要更新的文件，请重新选择。")
    run.check()
    return replace(selected, file=file, versions=catalog.versions(file.file_id))


def _current(run, plan: ReleasePlan) -> bool:
    config = run.nexus.config
    return (
        not run.cancelled()
        and plan.scope.generation == run.generation
        and config.is_current(run.generation)
        and config.account == plan.account
    )


def _service(run) -> ReleaseService:
    return run.nexus.releases(run.generation, lambda candidate: _current(run, candidate))


def _artifact(plan: ReleasePlan) -> dict:
    archive = plan.archive
    result = {
        "filename": safe_detail(Path(archive.path).name),
        "size_bytes": archive.size,
        "file_count": len(archive.members),
        "untranslated": plan.scope.untranslated,
        "review": plan.scope.review,
    }
    if archive.fomod is not None:
        result["fomod"] = asdict(archive.fomod)
        result["untranslated"] = archive.fomod.untranslated
    return result


def _record(record: ReleaseRecord) -> dict:
    plan = record.intent.plan()
    step = record.next_step
    return {
        "release_id": record.release_id,
        "status": record.status,
        "published": record.state("file") == "done",
        "page_id": plan.selection.page.page_id,
        "url": plan.selection.page.url,
        "name": plan.metadata.name,
        "version": plan.metadata.version,
        "file_id": record.file_id or (plan.selection.file.file_id if plan.selection.file else None),
        "version_id": record.version_id or None,
        "archive": _artifact(plan),
        "updated_at": record.updated_at,
        "steps": {item.step: item.state for item in record.steps},
        "detail": safe_detail(step.detail) if step else "",
    }


def _preview(run, params: dict, account: NexusAccount) -> Result:
    run.progress("检查汉化包")
    archive = _archive(run, params)
    run.check()
    run.progress("核对 Nexus 页面和文件")
    selection = _target(run, params["page_id"], params.get("file_id"))
    metadata = ReleaseMetadata(**{key: params[key] for key in _METADATA if key in params})
    # These are external files with no verified project export. The task handles
    # bind the active project, but publication must not advance project coverage.
    plan = ReleasePlan(account, selection, archive, metadata, ReleaseScope(generation=run.generation))
    if not _current(run, plan):
        raise NexusError("账号、工程或翻译版本已变化，请重新选择汉化包。")
    checked = preflight(plan)
    if not checked.ready:
        raise NexusError(" ".join(i.reason for i in checked.checks if i.status == PreflightCheckStatus.BLOCKED))
    if previous := _service(run).conflict(plan):
        return Result({"ready": False, "existing": _record(previous), "reason": "已有发布记录，请先核对结果。"})
    page, file = selection.page, selection.file
    data = {
        "ready": True,
        "account": safe_detail(account.name),
        "page_id": page.page_id,
        "page": safe_detail(page.name),
        "url": page.url,
        "file_id": file.file_id if file else None,
        "file": safe_detail(file.name) if file else None,
        "archive": {
            **_artifact(plan),
            "members": [safe_detail(name) for name in archive.members[:_MEMBERS_LIMIT]],
            "members_truncated": len(archive.members) > _MEMBERS_LIMIT,
        },
        # preflight checks all new text. Preserve it exactly, including public
        # links. The queue rejects oversized results before enabling publication.
        "metadata": asdict(metadata),
        "side_effects": list(checked.expected_side_effects),
        "warnings": [i.reason for i in checked.checks if i.status == PreflightCheckStatus.WARNING],
    }
    if file:
        chain = compare_chain(file.file_id, selection.versions)
        if chain.latest and chain.status != "待核实":
            data["previous_version"] = safe_detail(chain.latest.version)
    if metadata.summary is not None:
        validate_public_text(page.summary or "")
        data["previous_summary"] = page.summary
    if metadata.page_description is not None:
        validate_public_text(page.description or "")
        data["description_diff"] = description_diff(page, metadata.page_description)
    return Result(data, plan)


def _publish(run, params: dict) -> Result:
    if params.get("confirmed") is not True:
        raise TaskError("CONFIRMATION_REQUIRED", "请先让用户核对发布预览并明确确认。")
    preview = run.consume(params["preview_task_id"], "nexus.preview_release").private
    if not isinstance(preview, ReleasePlan):
        raise TaskError("INVALID_PREVIEW", "请先核对已有记录，或重新预览。")
    plan = confirm(preview, accepted=True)
    if not _current(run, plan):
        raise NexusError("账号、工程或翻译版本已变化，请重新预览。")
    absolute_path(plan.archive.path)
    service = _service(run)
    if previous := service.conflict(plan):
        return Result({**_record(previous), "duplicate": True})

    def progress(label: str, current: int, total: int) -> None:
        run.progress(f"{label} {current * 100 // total}%" if total else label)

    try:
        record = service.publish(plan, cancelled=run.cancelled, progress=progress, run_id=run.id)
    except TaskCancelled as exc:
        run.check()
        raise TaskError("CANCELLED", "已取消发布。") from exc
    except ReleaseConflict as exc:
        raise TaskError("RELEASE_CONFLICT", "目标已有发布记录，请先核对结果，勿重复上传。") from exc
    return Result(_record(record))


def _history(run, action: str, params: dict, account: NexusAccount) -> Result:
    if run.nexus.config.authorized_account(run.generation) != account:
        raise TaskError("NEXUS_ACCOUNT", "请重新验证 Nexus Mods 账号后再查看发布记录。")
    if action == "nexus.verify_release":
        run.progress("核对 Nexus Mods 上的发布结果")
        record = _service(run).verify(params["release_id"], run_id=run.id)
        run.check()
        return Result(_record(record))
    records = run.nexus.journal().list_records(account.account_id)
    if "release_id" in params:
        records = [record for record in records if record.release_id == params["release_id"]]
    run.check()
    return Result({"records": [_record(record) for record in records[: params.get("limit", 10)]]})


def execute(run, action: str, params: dict) -> Result:
    run.check()
    config = run.nexus.config
    account = config.account
    if account is None or not config.is_current(run.generation):
        raise TaskError("NEXUS_ACCOUNT", "请先在设置中连接并验证 Nexus Mods 账号。")
    try:
        if action == "nexus.preview_release":
            return _preview(run, params, account)
        if action == "nexus.publish":
            return _publish(run, params)
        if action in ("nexus.releases", "nexus.verify_release"):
            return _history(run, action, params, account)
        raise TaskError("UNKNOWN_ACTION", "不支持该发布操作。")
    except NexusError as exc:
        run.check()
        raise TaskError("NEXUS_FAILED", safe_detail(str(exc))) from exc
