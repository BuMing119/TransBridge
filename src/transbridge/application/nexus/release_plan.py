# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Publication decisions on immutable facts supplied by the catalog and local inspection."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
import hashlib
import json
from pathlib import Path
import re

from transbridge.application.preflight.operation import (
    DomainPreflightResult,
    OperationKind,
    OperationPreflightFacts,
    OperationPreflightResult,
    OperationPreflightService,
    PreflightCheckState,
    PreflightCheckStatus,
)

from .contracts import GAME_DOMAIN, ModFile, NexusAccount, NexusError, Selection
from .fomod import FomodSummary
from .privacy import safe_detail, validate_public_text
from .release_archive import ReleaseArchive, inspect_archive as inspect_archive, verified_copy


@dataclass(frozen=True, slots=True)
class ReleaseMetadata:
    name: str
    version: str
    category: str = "main"
    description: str = ""
    archive_previous: bool = False
    sync_version: bool = False
    changelog: str = ""
    summary: str | None = None
    page_description: str | None = None


@dataclass(frozen=True, slots=True)
class ReleaseScope:
    generation: int = 0
    project_id: str | None = None
    project_revision: int | None = None
    translation_version: str | None = None
    scheme_id: str | None = None
    source_ids: tuple[str, ...] = ()
    source_evidence: tuple[tuple[str, str], ...] = ()
    untranslated: int | None = None
    review: int | None = None
    adapted_versions: tuple[tuple[str, str], ...] = ()
    scheme_revision: str = ""
    variant_revision: int | None = None


@dataclass(frozen=True, slots=True)
class ReleasePlan:
    account: NexusAccount
    selection: Selection
    archive: ReleaseArchive
    metadata: ReleaseMetadata
    scope: ReleaseScope = ReleaseScope()
    confirmed_digest: str = field(default="", repr=False)

    def to_dict(self) -> dict:
        data = asdict(self)
        if self.archive.fomod is None:
            # Keep the original confirmation digest and record format for ordinary packages.
            del data["archive"]["fomod"]
        return data

    @property
    def request_digest(self) -> str:
        # OperationPreflightResult requires a 64-character digest covering
        # *all* confirmed facts, including the observations made before editing.
        facts = self.to_dict()
        del facts["confirmed_digest"]
        return hashlib.sha256(json.dumps(facts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _block(code: str, label: str, reason: str) -> PreflightCheckState:
    return PreflightCheckState(code, label, PreflightCheckStatus.BLOCKED, reason)


def _warn(code: str, label: str, reason: str) -> PreflightCheckState:
    return PreflightCheckState(code, label, PreflightCheckStatus.WARNING, reason)


def display_name_error(name: str) -> str:
    if not name.strip() or not re.fullmatch(r"[a-zA-Z0-9 _'().-]{1,50}", name):
        return "请用 1～50 个英文字母、数字、空格或 _ ' ( ) . -。本地文件名可以保留中文。"
    return ""


def _metadata_checks(plan: ReleasePlan) -> Iterator[PreflightCheckState]:
    value = plan.metadata
    try:
        for text in (
            value.name,
            value.version,
            value.description,
            value.changelog,
            value.summary,
            value.page_description,
        ):
            if text:
                validate_public_text(text)
    except NexusError as exc:
        yield _block("PRIVACY", "发布内容", str(exc))
    if problem := display_name_error(value.name):
        yield _block("NAME", "显示名称", problem)
    if not re.fullmatch(r"[a-zA-Z0-9.-]{1,50}", value.version):
        yield _block("VERSION", "版本号", "请使用 1～50 个英文字母、数字、点或短横线。")
    if value.category not in {"main", "optional", "miscellaneous"}:
        yield _block("CATEGORY", "文件分类", "请选择主文件、可选文件或其他文件。")
    if len(value.description) > 255:
        yield _block("DESCRIPTION", "文件描述", "请缩短至 255 个字符以内。")
    if value.archive_previous and plan.selection.file is None:
        yield _block("ARCHIVE", "归档旧版本", "添加新文件时请取消勾选。")
    if value.changelog and (not value.changelog.strip() or len(value.changelog) > 65535):
        yield _block("CHANGELOG", "更新日志", "请输入 1～65,535 个字符，或留空。")
    if value.summary is not None:
        if not value.summary.strip() or len(value.summary) > 350:
            yield _block("SUMMARY", "页面简介", "请输入 1～350 个字符。")
        elif plan.selection.page.summary is None:
            yield _block("SUMMARY", "页面简介", "读不到原简介，请刷新页面或取消修改。")
    if value.page_description is not None:
        if not value.page_description.strip():
            yield _block("PAGE_DESCRIPTION", "页面正文", "请填写正文或取消修改。")
        elif plan.selection.page.description is None:
            yield _block("PAGE_DESCRIPTION", "页面正文", "读不到原正文，请刷新页面或取消修改。")


def _target_checks(plan: ReleasePlan) -> Iterator[PreflightCheckState]:
    target = plan.selection
    page = target.page
    if plan.account.account_id <= 0 or not page.can_publish:
        yield _block("PERMISSION", "发布权限", "无法确认这个账号有权发布，请切换账号或汉化页面。")
    if page.game_domain != GAME_DOMAIN or page.page_id <= 0 or not page.mod_id:
        yield _block("PAGE", "汉化页面", "请选择《天际特别版》的汉化页面。")
    if any(item.mod_id != page.mod_id for item in target.files):
        yield _block("FILES", "文件列表", "有文件不属于此页面，请刷新。")
    if target.file is None:
        if target.version is not None or target.versions:
            yield _block("ADD", "添加新文件", "请先取消选择旧版本。")
        if _same_name_files(target, plan.metadata.name):
            yield _warn("DUPLICATE_NAME", "已有同名文件", "要替换旧版，请返回选择「更新已有文件」。")
        return
    if (
        target.file.mod_id != page.mod_id
        or not target.file.file_id
        or (target.files and target.file not in target.files)
        or not target.versions
        or any(item.file_id != target.file.file_id or not item.version_id for item in target.versions)
        or (target.version is not None and target.version not in target.versions)
    ):
        yield _block("FILE", "更新已有文件", "文件或版本与汉化页面不符，请重新选择。")
    if any(item.version == plan.metadata.version for item in target.versions):
        yield _warn("DUPLICATE_VERSION", "版本号重复", "这个版本号已用过，请确认是否仍要发布。")


def _fomod_checks(scope: ReleaseScope, summary: FomodSummary) -> Iterator[PreflightCheckState]:
    if scope != ReleaseScope(generation=scope.generation):
        yield _block("FOMOD_SCOPE", "安装包", "请单独发布 FOMOD 安装包，取消关联工程和翻译方案。")
    reasons = []
    if summary.untranslated:
        count = f"仍有 {summary.untranslated:,} 条未翻译"
        if summary.failed:
            count += f"，其中 {summary.failed:,} 条翻译失败"
        reasons.append(count + "。")
    if summary.partial:
        reasons.append("安装包已生成，但有步骤未完成。")
    reasons.extend(summary.notices)
    if reasons:
        yield _warn("FOMOD", "请核对安装包", "".join(reasons))


def _scope_checks(plan: ReleasePlan) -> Iterator[PreflightCheckState]:
    scope = plan.scope
    sources = set(scope.source_ids)
    if len(sources) != len(scope.source_ids) or (
        scope.source_evidence
        and (
            not scope.project_id
            or not scope.translation_version
            or len(scope.source_evidence) != len(sources)
            or {source for source, value in scope.source_evidence if value} != sources
        )
    ):
        yield _block("SOURCES", "汉化包", "源文件或翻译版本与导出时不同，请重新选择汉化包。")
    if not sources or sources != {source for source, version in scope.adapted_versions if version}:
        yield _warn("ADAPTATION", "适用版本待确认", "请确认汉化包适用于哪个版本的原版 Mod。")
    if plan.archive.fomod is not None:
        yield from _fomod_checks(scope, plan.archive.fomod)
    elif scope.untranslated is None and scope.review is None:
        yield _warn("COVERAGE", "翻译进度未知", "翻译进度未知，无法统计未翻译和待复核条目。")
    elif scope.untranslated != 0 or scope.review != 0:
        untranslated = f"{scope.untranslated:,} 条" if scope.untranslated is not None else "未知"
        review = f"{scope.review:,} 条" if scope.review is not None else "未知"
        coverage = f"未翻译 {untranslated}，待复核 {review}"
        yield _warn("COVERAGE", coverage, f"{coverage}。")
    yield _warn("LICENSE", "再分发许可", "若含原作资源，请确认作者允许分发。")


def _side_effects(plan: ReleasePlan) -> Iterator[str]:
    yield "添加新文件" if plan.selection.file is None else "更新已有文件"
    metadata = plan.metadata
    if metadata.archive_previous:
        yield "归档旧版本"
    if metadata.sync_version:
        yield "同步页面版本号"
    if metadata.changelog:
        yield "追加更新日志"
    if metadata.summary is not None:
        yield "修改页面简介"
    if metadata.page_description is not None:
        yield "修改页面正文"


def preflight(plan: ReleasePlan) -> OperationPreflightResult:
    """Adapt already inspected facts to the common operation plan. No filesystem or remote I/O."""
    archive = plan.archive
    target = plan.selection
    facts = OperationPreflightFacts(
        plan.request_digest,
        f"{target.page.mod_id}/{target.file.file_id if target.file else 'new'}",
        estimated_impact=(("files", len(archive.members)),),
        expected_side_effects=tuple(_side_effects(plan)),
        input_ready=bool(
            archive.members
            and archive.size > 0
            and Path(archive.path).suffix.casefold() in {".zip", ".7z"}
            and re.fullmatch("[0-9a-f]{64}", archive.sha256)
        ),
    )
    domain = DomainPreflightResult(
        (*_metadata_checks(plan), *_target_checks(plan), *_scope_checks(plan)),
        target_fingerprints=(("archive", archive.sha256), ("target", target)),
    )
    return OperationPreflightService().evaluate(OperationKind.NEXUS_RELEASE, facts, domain)


def confirm(plan: ReleasePlan, *, accepted: bool) -> ReleasePlan:
    if accepted is not True:
        raise NexusError("已取消发布，汉化包仍保存在本机。")
    checked = preflight(plan)
    if not checked.ready:
        raise NexusError(
            " ".join(item.reason for item in checked.checks if item.status == PreflightCheckStatus.BLOCKED)
        )
    return replace(plan, confirmed_digest=checked.request_digest)


def require_confirmation(plan: ReleasePlan) -> None:
    if not plan.confirmed_digest or plan.confirmed_digest != plan.request_digest:
        raise NexusError("尚未确认或发布内容已变化，请重新预览。")


def recheck(plan: ReleasePlan, *, account: NexusAccount, selection: Selection, scope: ReleaseScope) -> None:
    """Validate fresh observations before remote writes. File bytes are checked by stable_archive."""
    require_confirmation(plan)
    if plan.account != account or plan.scope.generation != scope.generation:
        raise NexusError("账号或授权已变化，请重新验证。")
    if plan.scope != scope:
        raise NexusError("工程、源文件或翻译设置已变化，请重新预览。")
    if not selection.page.can_publish:
        raise NexusError("无法确认发布权限，请到 Nexus Mods 查看。")
    before = _relevant(plan.selection, plan.metadata.name)
    after = _relevant(selection, plan.metadata.name)
    if before != after:
        previous, current = _summary(before, after), _summary(after, before)
        if previous != current:
            raise NexusError(f"汉化页面已变化，请重新预览。\n之前　{previous}\n现在　{current}")
        if before.page.summary != after.page.summary or before.page.description != after.page.description:
            raise NexusError("页面简介或正文已变化，请重新预览。")
        raise NexusError("汉化页面或文件信息已变化，请重新预览。")


def _same_name_files(target: Selection, name: str) -> tuple[ModFile, ...]:
    normalized = name.strip().casefold()
    return tuple(
        sorted(
            (item for item in target.files if item.name.strip().casefold() == normalized),
            key=lambda item: item.file_id,
        )
    )


def _relevant(target: Selection, name: str) -> Selection:
    # Independent files on a shared page can otherwise invalidate one another
    # during a batch. For a new file, observe only potential name conflicts.
    matching = _same_name_files(target, name) if target.file is None else ()
    versions = tuple(sorted(target.versions, key=lambda item: item.version_id))
    return replace(target, files=matching, versions=versions)


def _summary(target: Selection, other: Selection) -> str:
    chain = target.file.name if target.file else "添加新文件"
    if target.files:
        chain += "（同名文件 " + "、".join(item.name for item in target.files[:5]) + "）"
    other_versions = {item.version_id: item for item in other.versions}
    changed = [item for item in target.versions if other_versions.get(item.version_id) != item]
    versions = "、".join(item.version for item in (changed or target.versions)[:5])
    return safe_detail(" · ".join(filter(None, (target.page.name, target.page.version, chain, versions))))


@contextmanager
def stable_archive(plan: ReleasePlan) -> Iterator[str]:
    require_confirmation(plan)
    with verified_copy(plan.archive) as path:
        yield path
