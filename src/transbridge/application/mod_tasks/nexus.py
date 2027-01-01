# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Account-scoped Nexus browsing, checks and original downloads shared by both assistants."""

from dataclasses import dataclass, field
from pathlib import Path
from stat import S_ISREG

from transbridge.application.nexus.catalog import browse_page
from transbridge.application.nexus.contracts import NexusError, Selection
from transbridge.application.nexus.downloads import WebDownloadRequired, file_page
from transbridge.application.nexus.privacy import safe_detail, validate_public_text
from transbridge.application.nexus.update_check import compare_chain
from transbridge.application.tools.nexus_status import NexusStatusQuery, StatusGrant, StatusScope, StatusUnavailable

from . import nexus_binding
from .paths import absolute_path
from .types import Action, Result, TaskError

_ID = {"type": "string", "pattern": "^[a-zA-Z0-9][a-zA-Z0-9_-]*$", "maxLength": 256}
_PAGE = {"type": "integer", "minimum": 1, "maximum": 9_999_999_999}
_CHOICE = {"page_id": _PAGE, "file_id": _ID, "version_id": _ID}
_PROJECT_ID = {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"}
_SOURCES = {"type": "array", "items": _PROJECT_ID, "uniqueItems": True}
_BINDING = {
    "kind": {"type": "string", "enum": ["original", "translation"]},
    "page_id": _PAGE,
    "file_id": _ID,
    "source_ids": _SOURCES,
    "scheme_id": _PROJECT_ID,
}
_BINDING_REQUIRED = ("kind", "page_id", "source_ids")

ACTIONS = {
    "nexus.status": Action(
        "Read cached upstream updates and release status for the current project and translation variant. "
        "Report the check time.",
        {},
        write=False,
    ),
    "nexus.check": Action(
        "Check Nexus Mods for upstream updates and translation releases for the current project. "
        "If a check fails, flag any cached data as stale.",
        {},
        write=False,
    ),
    "nexus.team": Action(
        "List Skyrim Special Edition mods the current Nexus account manages, one page at a time. "
        "Use nexus.lookup to see files.",
        {"page": {"type": "integer", "minimum": 1}, "page_size": {"type": "integer", "minimum": 1, "maximum": 100}},
        write=False,
    ),
    "nexus.lookup": Action(
        "List files by Nexus page ID. Supply file_id to list versions and add version_id to select one for "
        "migration from a local archive. Always match by returned IDs. Names and version labels may repeat.",
        _CHOICE,
        ("page_id",),
        write=False,
    ),
    "nexus.download": Action(
        "Download the selected upstream version to the absolute local directory output_dir. "
        "Existing files are preserved. Use this task ID for migration.",
        {**_CHOICE, "output_dir": {"type": "string", "minLength": 1}},
        ("page_id", "file_id", "version_id", "output_dir"),
        outputs=("output_dir",),
    ),
    "nexus.bindings": Action(
        "List eligible project sources, tracked upstream files and the current account's release targets.",
        {},
        write=False,
    ),
    "nexus.bind": Action(
        "Save or replace a project binding. For original, supply file_id and source_ids. Changing the sources "
        "clears their adaptation record. For translation, publishing permission is required. File and terminology "
        "scheme are optional. An empty source_ids list covers the whole project.",
        _BINDING,
        _BINDING_REQUIRED,
    ),
    "nexus.unbind": Action(
        "Remove one binding by matching the page, file, source set and terminology scheme from nexus.bindings. "
        "Files are preserved.",
        _BINDING,
        _BINDING_REQUIRED,
    ),
    "nexus.adapt": Action(
        "Record adaptation only after the user explicitly confirms that the current sources already match the "
        "selected upstream version. This does not migrate files.",
        {**_CHOICE, "source_ids": {**_SOURCES, "minItems": 1}},
        ("page_id", "file_id", "version_id", "source_ids"),
    ),
}


@dataclass(frozen=True, slots=True)
class Downloaded:
    path: Path
    selection: Selection
    _stamp: tuple[int, ...] = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "_stamp", self._read_stamp())

    def _read_stamp(self) -> tuple[int, ...]:
        try:
            info = absolute_path(self.path).lstat()
        except OSError as exc:
            raise TaskError("DOWNLOAD_UNAVAILABLE", "找不到下载的压缩包，请核对文件位置。") from exc
        if not S_ISREG(info.st_mode):
            raise TaskError("DOWNLOAD_UNAVAILABLE", "原版压缩包已被替换，请重新下载。")
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    def check(self) -> None:
        if self._stamp != self._read_stamp():
            raise TaskError("DOWNLOAD_CHANGED", "下载的原版压缩包已变化，请重新下载或选择本地压缩包。")


def _status(run, *, refresh: bool) -> Result:
    def scope(ctx):
        if ctx.active_version_identity != (run.project_id, run.variant_id) or not ctx.nexus_binding:
            return None
        return StatusScope(
            run.project_id, run.variant_id, ctx.nexus_binding, ctx.project_revision, ctx.variant_revision
        )

    def grant():
        account = run.nexus.config.authorized_account(run.generation)
        return StatusGrant(account.account_id, run.generation) if account else None

    def read(_account_id, project_id):
        checks = run.nexus.checks(run.generation)
        result = checks.run(project_id=project_id, refresh=refresh, cancelled=run.cancelled)
        run.check()
        return result

    # Apply the desktop query's account, project, revision and row filters also to live results.
    details = NexusStatusQuery(grant, read).run(lambda: run.ui(scope))
    return Result({"cached": not refresh, "details": details})


def _team(run, params: dict) -> Result:
    page = run.nexus.catalog(run.generation).team(**params)
    run.check()
    return Result({
        "page": page.page,
        "page_size": page.page_size,
        "total": page.total_count,
        "has_next": page.has_next,
        "items": [
            {"page_id": item.page.page_id, "name": safe_detail(item.page.name), "affiliation": item.affiliation}
            for item in page.items
        ],
    })


def _select(run, params: dict, *, list_versions: bool = False, verify_owner: bool = False) -> Selection:
    file_id, version_id = params.get("file_id"), params.get("version_id")
    if version_id and not file_id:
        raise TaskError("FILE_REQUIRED", "请提供版本所属的文件编号 file_id。")
    catalog = run.nexus.catalog(run.generation)
    page, files = browse_page(catalog, params["page_id"], verify_owner=verify_owner)
    run.check()
    if not file_id:
        return Selection(page, files=files)
    file = next((f for f in files if f.file_id == file_id), None)
    if file is None:
        raise TaskError("FILE_NOT_FOUND", "页面上找不到这个文件，请重新查询并选择。")
    versions = catalog.versions(file_id) if list_versions or version_id else ()
    run.check()
    version = next((v for v in versions if v.version_id == version_id and v.file_id == file_id), None)
    if version_id and not version:
        raise TaskError("VERSION_NOT_FOUND", "所选文件没有这个版本，请重新查询并选择。")
    return Selection(page, file, versions, version, files)


def _lookup(choice: Selection) -> Result:
    page = choice.page
    data = {
        "page_id": page.page_id,
        "name": safe_detail(page.name),
        "version": safe_detail(page.version),
        "can_publish": page.can_publish,
        "files": [{"file_id": f.file_id, "name": safe_detail(f.name)} for f in choice.files],
    }
    if choice.file:
        chain = compare_chain(choice.file.file_id, choice.versions)
        data.update(
            file_id=choice.file.file_id,
            version_id=choice.version.version_id if choice.version else None,
            latest_version_id=chain.latest.version_id if chain.latest and chain.status != "待核实" else None,
            versions=[
                {
                    "version_id": v.version_id,
                    "version": safe_detail(v.version),
                    "name": safe_detail(v.name),
                    "category": safe_detail(v.category),
                    "uploaded_at": safe_detail(v.uploaded_at),
                    "size_in_bytes": v.size_in_bytes,
                }
                for v in choice.versions
            ],
        )
    return Result(data, choice)


def _download(run, params: dict) -> Result:
    validate_public_text(params["output_dir"])
    directory = absolute_path(params["output_dir"])
    choice = _select(run, params)
    version = choice.version
    if version is None:
        raise TaskError("VERSION_REQUIRED", "请选择要下载的原版文件版本。")
    last_percent = -1

    def progress(done, total):
        nonlocal last_percent
        percent = done * 100 // total
        if percent != last_percent:
            run.progress(f"正在下载原版文件 {percent}%")
            last_percent = percent

    try:
        path = run.nexus.downloader(run.generation).download(
            version, directory, cancelled=run.cancelled, progress=progress
        )
    except WebDownloadRequired as exc:
        raise TaskError(
            "WEB_DOWNLOAD_REQUIRED", f"请从官网下载原版后选择本地压缩包。{file_page(choice.page, version)}"
        ) from exc
    return Result(
        {
            "path": str(path),
            "page_id": choice.page.page_id,
            "file_id": version.file_id,
            "version_id": version.version_id,
            "version": safe_detail(version.version),
        },
        Downloaded(path, choice),
    )


def execute(run, action: str, params: dict) -> Result:
    run.check()
    try:
        if action in ("nexus.status", "nexus.check"):
            return _status(run, refresh=action == "nexus.check")
        if action == "nexus.team":
            return _team(run, params)
        if action == "nexus.lookup":
            return _lookup(_select(run, params, list_versions=True, verify_owner=True))
        if action == "nexus.download":
            return _download(run, params)
        if action in ("nexus.bindings", "nexus.bind", "nexus.unbind", "nexus.adapt"):
            project = run.ui(lambda ctx: nexus_binding.capture(ctx, run.project_id, run.variant_id))
            if action == "nexus.bindings":
                return nexus_binding.describe(run, project)
            choice = (
                None
                if action == "nexus.unbind"
                else _select(run, params, verify_owner=params.get("kind") == "translation")
            )
            return nexus_binding.commit(run, project, choice, params)
        raise TaskError("UNKNOWN_ACTION", "无法识别这项 Nexus Mods 操作。")
    except StatusUnavailable as exc:
        raise TaskError("NEXUS_STATUS_UNAVAILABLE", str(exc)) from exc
    except NexusError as exc:
        run.check()
        raise TaskError("NEXUS_FAILED", safe_detail(str(exc))) from exc
