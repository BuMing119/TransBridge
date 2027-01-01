# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only evidence checks for interrupted Nexus publications."""

from .catalog import CatalogPort
from .contracts import FileVersion, ModPage, NexusError, Selection
from .journal import ReleaseRecord
from .privacy import validate_public_text
from .release_plan import ReleasePlan


def _current_target(catalog: CatalogPort, plan: ReleasePlan, *, for_write: bool) -> Selection:
    expected = plan.selection.page
    target = catalog.refresh(Selection(expected))
    page = target.page
    if (page.game_domain, page.page_id, page.mod_id) != (expected.game_domain, expected.page_id, expected.mod_id):
        raise NexusError("当前页面与发布记录不符。请打开记录中的汉化页面查看。")
    if for_write and not page.can_publish:
        raise NexusError("无法确认当前账号能否编辑汉化页面。请到官网检查账号权限。")
    return target


def changelog_entries(catalog: CatalogPort, plan: ReleasePlan) -> tuple[str, ...]:
    logs = catalog.changelogs(plan.selection.page.mod_id)
    matches = [log.entries for log in logs if log.version == plan.metadata.version]
    if len(matches) > 1:
        raise NexusError("同一版本有多条更新日志。请到汉化页面查看本次内容是否已保存。")
    return matches[0] if matches else ()


def check_file_target(plan: ReleasePlan, file_id: str) -> None:
    if plan.selection.file and plan.selection.file.file_id != file_id:
        raise NexusError("文件与本次选择的不符。请到汉化页面核对文件编号。")
    if not plan.selection.file and any(old.file_id == file_id for old in plan.selection.files):
        raise NexusError("这个文件在发布前已存在。请核对新增文件的编号。")


def _file_versions(catalog: CatalogPort, plan: ReleasePlan, target: Selection, file_id: str) -> tuple[FileVersion, ...]:
    page = plan.selection.page
    check_file_target(plan, file_id)
    if not any(f.file_id == file_id and f.mod_id == page.mod_id for f in target.files):
        raise NexusError("汉化页面上找不到这个文件，请核对文件编号。")
    versions = catalog.versions(file_id)
    if any(v.file_id != file_id for v in versions):
        raise NexusError("版本属于另一个文件。请到汉化页面核对文件编号。")
    return versions


def _matches_release(plan: ReleasePlan, version: FileVersion) -> bool:
    return (
        version.version == plan.metadata.version
        and version.version_id not in {v.version_id for v in plan.selection.versions}
        and version.size_in_bytes == plan.archive.size
        and version.name == plan.metadata.name
        and version.category == plan.metadata.category
    )


def verify_file(catalog: CatalogPort, record: ReleaseRecord) -> tuple[str, str] | None:
    """Without a server receipt a new label or even one new version is inconclusive."""
    plan = record.intent.plan()
    target = _current_target(catalog, plan, for_write=False)
    file_id = record.file_id or (plan.selection.file.file_id if plan.selection.file else "")
    if not file_id:
        return None
    versions = _file_versions(catalog, plan, target, file_id)
    if record.version_id:
        candidates = [v for v in versions if v.version_id == record.version_id]
    elif record.game_scoped_id:
        candidates = [v for v in versions if v.game_scoped_id == record.game_scoped_id]
    elif plan.selection.file is None and record.file_id:
        # A receipt for POST /mod-files identifies a newly created chain.
        candidates = versions
    else:
        return None
    if len(candidates) != 1 or not _matches_release(plan, candidates[0]):
        return None
    return file_id, candidates[0].version_id


def check_manual_file(catalog: CatalogPort, record: ReleaseRecord, file_id: str, version_id: str) -> None:
    plan = record.intent.plan()
    if not file_id or not version_id:
        raise NexusError("请对照汉化页面填写文件编号和版本编号。")
    if (record.file_id and file_id != record.file_id) or (record.version_id and version_id != record.version_id):
        raise NexusError("填写的编号与发布记录不符。请核对文件编号和版本编号。")
    target = _current_target(catalog, plan, for_write=False)
    matches = [v for v in _file_versions(catalog, plan, target, file_id) if v.version_id == version_id]
    if len(matches) != 1 or not _matches_release(plan, matches[0]):
        raise NexusError("找不到与本次发布相符的新版本。请核对文件名、分类、版本号和大小。")


def page_matches(plan: ReleasePlan, page: ModPage, *, after: bool) -> bool:
    metadata = plan.metadata
    original = plan.selection.page
    fields = (
        (metadata.summary, original.summary, page.summary),
        (metadata.page_description, original.description, page.description),
    )
    return all(new is None or actual == (new if after else old) for new, old, actual in fields)


def check_supplement(catalog: CatalogPort, record: ReleaseRecord, step: str) -> tuple[str, ...] | None:
    """Do not append to a different revision or overwrite a collaborator's new text."""
    plan = record.intent.plan()
    target = _current_target(catalog, plan, for_write=True)
    if not page_matches(plan, target.page, after=False):
        raise NexusError("汉化页面的内容已变化，未覆盖。请到官网查看最新内容。")
    versions = _file_versions(catalog, plan, target, record.file_id)
    before = {v.version_id for v in plan.selection.versions}
    if {v.version_id for v in versions} - before != {record.version_id}:
        raise NexusError("汉化页面上的文件版本有变化。请先查看最新版本。")
    if step == "page":
        return None
    previous = changelog_entries(catalog, plan)
    for entry in previous:
        validate_public_text(entry)
    if plan.metadata.changelog in previous:
        raise NexusError("汉化页面已有相同的更新日志，未重复添加。")
    return previous


def verify_supplement(catalog: CatalogPort, record: ReleaseRecord, step: str) -> bool:
    plan = record.intent.plan()
    target = _current_target(catalog, plan, for_write=False)
    if step == "page":
        return page_matches(plan, target.page, after=True)
    previous = record.previous_entries
    return previous is not None and changelog_entries(catalog, plan) == (*previous, plan.metadata.changelog)
