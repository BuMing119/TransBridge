# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Pure drafts from known page text and committed source-change counts."""

from __future__ import annotations

from dataclasses import dataclass, replace
from difflib import unified_diff
from string import Template
from typing import TYPE_CHECKING

from .contracts import ModPage, NexusError
from .drafts import DraftTarget

if TYPE_CHECKING:
    from transbridge.application.projects.source_update_models import BatchSourceUpdatePreview

    from .journal import ReleaseRecord
    from .release_plan import ReleaseMetadata, ReleasePlan


def render_description(template: str, page: ModPage, metadata: ReleaseMetadata) -> str:
    """A fixed vocabulary of literal substitutions. No attribute access or expression evaluation."""
    try:
        rendered = Template(template).substitute(
            mod=page.name,
            author=page.author,
            name=metadata.name,
            version=metadata.version,
            description=metadata.description,
        )
    except (ValueError, KeyError) as exc:
        raise NexusError("无法识别模板中的字段，请用“插入”选择。要显示 $，请输入 $$。") from exc
    if not rendered.strip():
        raise NexusError("正文不能为空，请补充模板内容。")
    return rendered


def description_diff(page: ModPage, rendered: str) -> str:
    if page.description is None:
        raise NexusError("无法读取页面正文，请刷新汉化页面后重试。")
    changes = unified_diff(page.description.split("\n"), rendered.split("\n"), lineterm="")
    # Omit only the two generated file headers. Even a line starting with
    # "---" or "+++" can be genuine user text and must remain visible.
    next(changes, None)
    next(changes, None)
    lines = []
    for line in changes:
        if line.startswith("@@"):
            if lines:
                lines.append("…")
        else:
            lines.append(line)
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class MigrationCounts:
    """Retain aggregate counts only, without preview tokens, translations or original paths."""

    project_id: str
    source_ids: tuple[str, ...]
    version_id: str
    added: int
    changed: int
    removed: int
    unverified: int

    @classmethod
    def committed(
        cls, project_id: str, source_ids: tuple[str, ...], preview: BatchSourceUpdatePreview
    ) -> MigrationCounts:
        adaptation = preview.nexus_adaptation
        if (
            not project_id
            or not source_ids
            or len(source_ids) != len(preview.differences)
            or not adaptation
            or set(adaptation.source_ids) != set(source_ids)
        ):
            raise NexusError("更新的原版文件与工程不符，无法统计词条变化。")
        return cls(
            project_id,
            source_ids,
            adaptation.version_id,
            sum(row.added for row in preview.differences),
            sum(row.changed for row in preview.differences),
            sum(row.removed for row in preview.differences),
            sum(row.unverified for row in preview.differences),
        )


def _archive_change(plan: ReleasePlan, records: tuple[ReleaseRecord, ...]) -> str:
    if not plan.selection.file or not records:
        return ""
    target = DraftTarget.capture(plan.account, plan.selection, plan.scope)
    for record in records:
        previous = record.intent.plan()
        if record.file_id != target.file_id or record.state("file") != "done":
            continue
        prior = DraftTarget.capture(previous.account, previous.selection, previous.scope)
        if replace(prior, file_id=record.file_id) != target:
            continue
        if not record.version_id or not any(v.version_id == record.version_id for v in plan.selection.versions):
            continue
        prefix = f"与 {previous.metadata.version} 版相比，"
        if previous.archive.sha256 == plan.archive.sha256:
            return prefix + "汉化包没有变化。"
        before = set(previous.archive.members)
        after = set(plan.archive.members)
        if before == after:
            return prefix + "汉化包有变化，文件清单不变。"
        return prefix + f"包内新增 {len(after - before)} 个文件，移除 {len(before - after)} 个文件。"
    return ""


def changelog_draft(
    plan: ReleasePlan,
    migration: MigrationCounts | None = None,
    *,
    records: tuple[ReleaseRecord, ...] = (),
) -> str:
    """Describe the selected artifact and the last matching migration without claiming translation completion."""
    scope = plan.scope
    title = f"{plan.metadata.name} {plan.metadata.version}".strip()
    lines = [
        f"{title} · 汉化包共 {len(plan.archive.members)} 个文件。"
        if title
        else f"汉化包共 {len(plan.archive.members)} 个文件。"
    ]
    if changes := _archive_change(plan, records):
        lines.append(changes)
    if (
        migration
        and migration.project_id == scope.project_id
        and set(migration.source_ids) == set(scope.source_ids)
        and set(scope.adapted_versions) == {(source, migration.version_id) for source in scope.source_ids}
    ):
        lines.append(
            f"原版更新后，原文新增 {migration.added} 条，修改 {migration.changed} 条，"
            f"移除 {migration.removed} 条，另有 {migration.unverified} 条待确认。"
        )
    if scope.untranslated is not None:
        lines.append(f"所选译文中有 {scope.untranslated} 条未翻译。")
    if scope.review is not None:
        lines.append(f"所选译文中有 {scope.review} 条待复核。")
    return "\n".join(lines)
