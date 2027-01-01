# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Pair a tracked release with the project's saved sources, keeping choices tied to extraction."""

from dataclasses import dataclass

from transbridge.application.nexus.contracts import Selection
from transbridge.application.nexus.source_mapping import SourceMapping, extract_sources
from transbridge.application.projects.nexus_binding import NexusAdaptation, NexusProjectBinding

from .paths import absolute_path
from .types import Result, TaskError


@dataclass(frozen=True, slots=True)
class MigrationScope:
    identity: tuple[str, str]
    opened: int
    binding: NexusProjectBinding | None
    generation: int

    @classmethod
    def capture(cls, run, view):
        if (
            not run.project_id
            or not run.variant_id
            or view.active_version_identity != (run.project_id, run.variant_id)
            or view.project_opening
            or view.project_view_failed
        ):
            raise TaskError("MIGRATION_SCOPE", "请在当前工作台打开要更新的翻译工程。")
        return cls(view.active_version_identity, view.project_open_generation, view.nexus_binding, run.generation)

    def check(self, run, view):
        if self != self.capture(run, view):
            raise TaskError("MIGRATION_STALE", "工程、翻译版本、关联或账号已更改，请重新预览。")


@dataclass(frozen=True, slots=True)
class _Package:
    scope: MigrationScope
    mapping: SourceMapping
    adaptation: NexusAdaptation

    def select(self, choices: dict[str, str]):
        # The model names a listed archive member, never an arbitrary path on the host.
        selected = {
            item.source_id: item.path
            for item in self.mapping.candidates
            if choices.get(item.source_id) == item.relative_path
        }
        if selected.keys() != choices.keys():
            raise TaskError("MIGRATION_CHOICES", "请仅选择候选列表中与工程来源对应的文件。")
        return self.mapping.confirm(selected, version_confirmed=True), self.adaptation

    def review(self, manual):
        missing = self.mapping.missing
        return Result(
            {
                "status": "missing_sources" if missing else "needs_confirmation",
                "version": self.adaptation.version,
                "version_id": self.adaptation.version_id,
                "file_id": self.adaptation.file_id,
                "manual_archive": manual,
                "missing": list(missing),
                "ambiguous": list(self.mapping.ambiguous),
                "candidates": [
                    {
                        "source_id": item.source_id,
                        "member": item.relative_path,
                        "resources": list(item.resources),
                        "issue": item.issue,
                    }
                    for item in self.mapping.candidates
                ],
                "next": (
                    "缺少来源或配套资源，请检查安装选项并重新选择原版压缩包。"
                    if missing
                    else "请与用户核对版本和每个来源的文件，再以 mapping_task_id、choices 和 confirmed 重新预览。"
                ),
            },
            None if missing else self,
        )


def _adaptation(binding, selection: Selection) -> NexusAdaptation:
    page, file, version = selection.page, selection.file, selection.version
    if binding and file and version and version in selection.versions:
        for track in binding.tracks:
            if (
                track.game_domain == page.game_domain
                and track.page_id == page.page_id
                and track.mod_id == page.mod_id == file.mod_id
                and track.file_id == file.file_id == version.file_id
                and all(v.file_id == file.file_id for v in selection.versions)
            ):
                return NexusAdaptation(
                    page.page_id, page.mod_id, file.file_id, version.version_id, version.version, track.source_ids
                )
    raise TaskError("MIGRATION_BINDING", "请先关联这个原版文件，再选择对应的具体版本。")


def migration_inputs(run, params, sources, scope):
    """Prepare a complete set of replacements or return a reviewable package."""
    if params.keys() == {"source_id", "replacement_path"}:
        return ((params["source_id"], str(absolute_path(params["replacement_path"]))),), None
    if params.keys() == {"mapping_task_id", "choices", "confirmed"} and params["confirmed"] is True:
        package = run.previous(params["mapping_task_id"], "nexus.preview_migration").private
        if not isinstance(package, _Package) or package.scope != scope:
            raise TaskError("MIGRATION_STALE", "文件配对已失效，请重新选择原版压缩包。")
        return package.select(params["choices"])
    downloaded = None
    if params.keys() == {"download_task_id", "output_dir"}:
        downloaded = run.previous(params["download_task_id"], "nexus.download").private
        if downloaded is None:
            raise TaskError("MIGRATION_DOWNLOAD", "请先下载原版，或从官网取得压缩包并指定对应版本。")
        downloaded.check()
        archive, selection = downloaded.path, downloaded.selection
    elif params.keys() == {"selection_task_id", "archive_path", "output_dir"}:
        selection = run.previous(params["selection_task_id"], "nexus.lookup").private
        archive = absolute_path(params["archive_path"])
    else:
        raise TaskError("MIGRATION_INPUT", "请指定本地新版文件、原版下载任务、手选包与版本，或已核对的文件配对。")
    adaptation = _adaptation(scope.binding, selection)
    by_id = {source.source_id: source for source in sources}
    if not by_id.keys() >= set(adaptation.source_ids):
        raise TaskError("MIGRATION_BINDING", "工程中缺少关联的源文件，请重新核对关联。")
    run.progress("正在检查原版压缩包和配套资源…")
    mapping = extract_sources(
        archive,
        absolute_path(params["output_dir"]),
        tuple(by_id[key] for key in adaptation.source_ids),
        version=selection.version,
        cancelled=run.cancelled,
    )
    if downloaded is not None:
        downloaded.check()
    run.check()
    package = _Package(scope, mapping, adaptation)
    if not downloaded or mapping.missing or mapping.ambiguous:
        return package.review(downloaded is None)
    return package.select({item.source_id: item.relative_path for item in mapping.candidates})
