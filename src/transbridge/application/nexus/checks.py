# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Inspect saved projects without activating a workbench or altering their revisions."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import Protocol

from transbridge.application.projects.nexus_binding import NexusTarget, NexusTrack
from transbridge.application.projects.recent_catalog import ProjectCatalogQuery

from .catalog import CatalogPort
from .contracts import FileVersion, NexusError
from .journal import ReleaseJournal, ReleaseRecord
from .observations import ChainKey, CheckCancelled, Observation, ObservationCache, Observations
from .progress import Mapping, SourceEvidence, TrackedProject, mappings, matching_release, publication_progress
from .update_check import ChainStatus


class TrackingCatalog(ProjectCatalogQuery, Protocol):
    def nexus_project(self, project_id: str) -> TrackedProject | None: ...

    def nexus_source_evidence(
        self,
        project_id: str,
        translation_version: str,
        source_ids: tuple[str, ...],
        *,
        expected_revision: int | None = None,
        expected_variant_revision: int | None = None,
    ) -> SourceEvidence: ...


@dataclass(frozen=True, slots=True)
class CheckRow:
    """Source and target details with counts for the whole saved translation version."""

    project_id: str
    project_name: str
    variant_id: str
    source_ids: tuple[str, ...]
    source_names: tuple[str, ...]
    track: NexusTrack | None
    target: NexusTarget | None
    latest: FileVersion | None
    adapted_version: str
    published_version: str
    checked_at: float | None
    update_status: str
    release_status: str
    reason: str
    error: str
    cached: bool = False
    translated: int | None = None
    total: int | None = None
    questionable: int | None = None
    proofread: int | None = None
    variant_name: str = ""
    scheme_name: str = ""
    original_name: str = ""
    target_name: str = ""
    original_page_name: str = ""
    target_page_name: str = ""


@dataclass(frozen=True, slots=True)
class CheckResult:
    rows: tuple[CheckRow, ...] = ()
    errors: tuple[str, ...] = ()
    cancelled: bool = False


class NexusChecks:
    """Run on a worker. The only possible writes are to the disposable observation cache."""

    def __init__(
        self,
        projects: TrackingCatalog,
        catalog: CatalogPort | None,
        cache: ObservationCache,
        journal: ReleaseJournal | None,
        account_id: int | None,
    ) -> None:
        self._projects = projects
        self._catalog = catalog
        self._cache = cache
        self._journal = journal
        self._account_id = account_id

    def run(
        self,
        *,
        project_id: str | None = None,
        file_id: str | None = None,
        cancelled: Callable[[], bool] = lambda: False,
        progress: Callable[[int, int], None] = lambda _done, _total: None,
        refresh: bool = True,
    ) -> CheckResult:
        if project_id is None:
            snapshot = self._projects.list_projects()
            projects = {entry.project_id: entry.name for entry in snapshot.projects if entry.available}
            errors = [
                "部分工程无法读取，请在开始页检查。"
                if item.code == "PROJECT_CATALOG_RECORD_UNAVAILABLE"
                else item.message
                for item in snapshot.diagnostics
            ]
        else:
            projects, errors = {project_id: ""}, []
        rows = []
        observations = Observations(self._catalog, self._cache, refresh=refresh, cancelled=cancelled)
        stopped = False
        for index, (identity, name) in enumerate(projects.items(), 1):
            if cancelled():
                stopped = True
                break
            try:
                project = self._projects.nexus_project(identity)
                if project:
                    rows.extend(self._rows(project, file_id, observations, refresh, cancelled))
            except NexusError as exc:
                errors.append(f"「{name}」{exc}" if name else str(exc))
            except CheckCancelled:
                stopped = True
                break
            progress(index, len(projects))
        return CheckResult(tuple(rows), tuple(dict.fromkeys([*errors, *observations.errors])), stopped)

    def _rows(
        self,
        project: TrackedProject,
        file_id: str | None,
        observations: Observations,
        refresh: bool,
        cancelled: Callable[[], bool],
    ) -> Iterator[CheckRow]:
        records: tuple[ReleaseRecord, ...] = ()
        journal_error = ""
        if self._account_id and any(t.account_id == self._account_id for t in project.binding.targets):
            if self._journal is None:
                journal_error = "无法读取发布记录，请检查数据文件夹。"
            else:
                try:
                    records = self._journal.list_records(self._account_id, project_id=project.project_id)
                except NexusError as exc:
                    journal_error = str(exc)
        evidence: dict[tuple[str, ...], SourceEvidence] = {}
        for mapping in mappings(project):
            if cancelled():
                raise CheckCancelled
            if file_id is not None and not any(
                item and item.file_id == file_id for item in (mapping.track, mapping.target)
            ):
                continue
            original = self._observation(mapping.track, observations, refresh)
            remote = self._observation(mapping.target, observations, refresh)
            record = matching_release(project, mapping, records)
            comparison = ()
            error = journal_error
            if record and record.state("file") == "done":
                sources = record.intent.plan().scope.source_ids
                try:
                    if sources not in evidence:
                        evidence[sources] = self._projects.nexus_source_evidence(
                            project.project_id,
                            project.variant_id,
                            sources,
                            expected_revision=project.revision,
                            expected_variant_revision=project.variant_revision,
                        )
                    comparison = evidence[sources]
                except NexusError as exc:
                    error = str(exc)
                    project = replace(project, statistics=None)
            yield self._row(project, mapping, original, remote, record, comparison, error, refresh)

    def _observation(
        self, item: NexusTrack | NexusTarget | None, observations: Observations, refresh: bool
    ) -> Observation:
        if not item or not item.file_id:
            return Observation()
        if not self._account_id:
            return Observation(error="请先连接 Nexus Mods。" if refresh else "")
        if isinstance(item, NexusTarget) and item.account_id != self._account_id:
            return Observation(error="请切换到发布这个汉化包的 Nexus Mods 账号。")
        return observations.get(ChainKey(self._account_id, item.page_id, item.mod_id, item.file_id))

    def _row(
        self,
        project: TrackedProject,
        mapping: Mapping,
        original: Observation,
        remote: Observation,
        record: ReleaseRecord | None,
        comparison: SourceEvidence,
        journal_error: str,
        refresh: bool,
    ) -> CheckRow:
        track, target = mapping.track, mapping.target
        adapted = track.evidence[0] if track and track.evidence else None
        if track:
            update = original.compare(
                track.file_id, adapted.version_id if adapted else "", adapted.version if adapted else ""
            )
        else:
            update = ChainStatus("未关联", None)
        release = publication_progress(
            project,
            mapping,
            update,
            account_id=self._account_id,
            record=record,
            evidence=comparison,
            remote=remote,
        )
        names = {
            sid: name if name and name != sid else f"来源 {index}"
            for index, (sid, name) in enumerate(project.sources, 1)
        }
        failures = tuple(dict.fromkeys(filter(None, (original.error, remote.error, journal_error if target else ""))))
        reasons = dict.fromkeys(
            filter(None, (update.reason, release.reason if not journal_error and not remote.error else ""))
        )
        stats = project.statistics
        scheme = (target.scheme_id if target else None) or project.selected_scheme
        previous = record.intent.plan() if record and record.state("file") == "done" else None
        return CheckRow(
            project.project_id,
            project.name,
            project.variant_id,
            mapping.source_ids,
            tuple(names.get(sid, "未命名文件") for sid in mapping.source_ids),
            track,
            target,
            update.latest,
            adapted.version if adapted else "",
            release.version,
            original.checked_at if track else remote.checked_at,
            update.status,
            "待核实" if journal_error and target else release.status,
            " ".join(reason for reason in reasons if reason not in failures),
            " ".join(failures),
            cached=not refresh,
            translated=stats.completed if stats else None,
            total=stats.total if stats else None,
            questionable=stats.needs_review if stats else None,
            proofread=stats.proofread if stats else None,
            variant_name=project.variant_name,
            scheme_name=dict(project.scheme_names).get(scheme, ""),
            original_name=original.file_name or (update.latest.name if update.latest else ""),
            target_name=remote.file_name or (previous.metadata.name if previous else ""),
            original_page_name=original.page_name,
            target_page_name=remote.page_name or (previous.selection.page.name if previous else ""),
        )
