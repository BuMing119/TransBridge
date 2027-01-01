# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Join local evidence and a verified release without guessing from version labels."""

from dataclasses import dataclass

from transbridge.application.projects.nexus_binding import NexusProjectBinding, NexusTarget, NexusTrack
from transbridge.application.workbench_statistics import StatisticsSummary

from .journal import ReleaseRecord
from .observations import Observation
from .update_check import ChainStatus

type SourceEvidence = tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class TrackedProject:
    project_id: str
    name: str
    revision: int
    variant_id: str
    binding: NexusProjectBinding
    sources: tuple[tuple[str, str], ...]
    selected_scheme: str | None = None
    selected_revision: str = ""
    scheme_revisions: tuple[tuple[str, str], ...] = ()
    variant_revision: int | None = None
    variant_name: str = ""
    scheme_names: tuple[tuple[str, str], ...] = ()
    statistics: StatisticsSummary | None = None


@dataclass(frozen=True, slots=True)
class ReleaseProgress:
    status: str
    version: str = ""
    reason: str = ""


@dataclass(frozen=True, slots=True)
class Mapping:
    track: NexusTrack | None
    target: NexusTarget | None
    source_ids: tuple[str, ...]


def mappings(project: TrackedProject) -> tuple[Mapping, ...]:
    result = []
    covered = set()
    for track in project.binding.tracks:
        remaining = set(track.source_ids)
        for target in project.binding.targets:
            ids = tuple(s for s in track.source_ids if not target.source_ids or s in target.source_ids)
            if ids:
                covered.add(target)
                remaining.difference_update(ids)
                result.append(Mapping(track, target, ids))
        if remaining:
            result.append(Mapping(track, None, tuple(s for s in track.source_ids if s in remaining)))
    for target in project.binding.targets:
        if target not in covered:
            result.append(Mapping(None, target, target.source_ids))
    return tuple(result)


def matching_release(
    project: TrackedProject, mapping: Mapping, records: tuple[ReleaseRecord, ...]
) -> ReleaseRecord | None:
    """Records are newest first. An unresolved submission shadows earlier successes."""
    target = mapping.target
    if target is None:
        return None
    for record in records:
        plan = record.intent.plan()
        page = plan.selection.page
        scope = plan.scope
        file_id = record.file_id or (plan.selection.file.file_id if plan.selection.file else None)
        if (
            plan.account.account_id != target.account_id
            or page.game_domain != target.game_domain
            or page.page_id != target.page_id
            or page.mod_id != target.mod_id
            or project.project_id != scope.project_id
            or (file_id != target.file_id if target.file_id else plan.selection.file is not None)
        ):
            continue
        # A writer using a different variant of this project may also have
        # changed the same file. Do not silently fall back to an old success.
        if target.file_id and record.state("file") in {"unknown", "sending"}:
            return record
        if (
            project.variant_id == scope.translation_version
            and scope.scheme_id == (target.scheme_id or project.selected_scheme)
            and (not target.source_ids or set(scope.source_ids) == set(target.source_ids))
            and set(mapping.source_ids).issubset(scope.source_ids)
            and record.state("file") in {"unknown", "sending", "done"}
        ):
            return record
    return None


def publication_progress(
    project: TrackedProject,
    mapping: Mapping,
    update: ChainStatus,
    *,
    account_id: int | None,
    record: ReleaseRecord | None,
    evidence: SourceEvidence,
    remote: Observation,
) -> ReleaseProgress:
    target = mapping.target
    if not target:
        return ReleaseProgress("未关联")
    if target.account_id != account_id:
        return ReleaseProgress("待核实", reason="请切换到发布这个汉化包的 Nexus Mods 账号。")
    if remote.error:
        version = record.intent.plan().metadata.version if record and record.state("file") == "done" else ""
        return ReleaseProgress("待核实", version, remote.error)
    if record is None:
        if mapping.track and mapping.track.evidence and update.status in {"有更新", "已适配"}:
            return ReleaseProgress("待发布", reason="还没有找到这份汉化的发布记录。")
        return ReleaseProgress("未确认")
    if record.state("file") != "done" or not record.file_id or not record.version_id:
        return ReleaseProgress("待核实", reason="上次发布的结果还不确定，请查看发布记录。")
    plan = record.intent.plan()
    version = plan.metadata.version
    if not target.file_id:
        return ReleaseProgress("已发布", version, "请在工程中关联刚发布的文件，方便以后检查更新。")
    online = remote.compare(target.file_id, record.version_id, version)
    if online.status != "已适配" or record.status == "unknown":
        return ReleaseProgress("待核实", version, "请对照发布记录，检查汉化页面上的版本和更新内容。")
    scope = plan.scope
    if not evidence or set(dict(scope.source_evidence)) != set(scope.source_ids):
        return ReleaseProgress("待核实", version, "无法确认汉化包包含哪些文件，请查看发布记录。")
    if dict(evidence) != dict(scope.source_evidence):
        return ReleaseProgress("待发布", version, "原版文件或译文有变化，请重新打包。")
    if mapping.track and any(
        (item.source_id, item.version_id) not in scope.adapted_versions
        for item in mapping.track.evidence
        if item.source_id in mapping.source_ids
    ):
        return ReleaseProgress("待核实", version, "无法确认上次发布的汉化包适用于哪一版。")
    if scope.scheme_id:
        revision = (
            project.selected_revision
            if scope.scheme_id == project.selected_scheme
            else dict(project.scheme_revisions).get(scope.scheme_id)
        )
        if not revision or not scope.scheme_revision:
            return ReleaseProgress("待核实", version, "无法确认上次发布时用的是哪一版译名方案。")
        if revision != scope.scheme_revision:
            return ReleaseProgress("待发布", version, "译名方案已更新。")
    if update.status == "已适配" and record.status == "done":
        return ReleaseProgress("已同步", version)
    return ReleaseProgress("已发布", version)
