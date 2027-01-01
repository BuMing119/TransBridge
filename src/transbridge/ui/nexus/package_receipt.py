# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route explicit, retained export evidence to the package and release windows."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from transbridge.application.contracts import OperationOutcome, OperationResult
from transbridge.application.mod_package import (
    PackageError,
    PackageManifest,
    PackageMember,
    plugin_candidates,
    plugin_manifest,
)
from transbridge.application.mod_package.dsd import dsd_member, dsd_member_from_outcome
from transbridge.application.nexus.fomod import from_dict as read_fomod_summary
from transbridge.application.nexus.release_plan import ReleaseScope
from transbridge.parser.localized_resources import STRINGS_SUFFIXES
from transbridge.ui.operations.fomod_result import valid_archive_digest

_REVIEW_FIELDS = frozenset({"fomod_status", "fomod", "fomod_summary", "review"})


@dataclass(frozen=True, slots=True)
class PackageChoice:
    path: Path
    scheme_id: str = ""
    dsd: dict | None = None
    exported_plugin: bool = False
    untranslated: int | None = None
    review: int | None = None
    has_resources: bool = False

    @property
    def needs_plugin(self) -> bool:
        return self.path.suffix.lower() == ".json" and (not self.dsd or not self.dsd["dsd"].get("plugin_name"))

    def member(self, plugin_name: str) -> PackageMember:
        if self.dsd:
            return dsd_member_from_outcome(self.dsd, plugin_name=plugin_name)
        path = self.path
        suffix = path.suffix.casefold()
        if suffix == ".json":
            return dsd_member(path, plugin_name)
        if suffix in STRINGS_SUFFIXES:
            return PackageMember(path, f"Strings/{path.name}", kind="strings")
        return PackageMember(path, path.name, kind="bsa" if suffix == ".bsa" else "plugin")


@dataclass(frozen=True, slots=True)
class PackageReceipt:
    result: OperationResult
    choices: tuple[PackageChoice, ...]
    current: Callable[[], bool]
    partial: bool


@dataclass(frozen=True, slots=True)
class PackageAction:
    label: str
    run: Callable[[], None]
    warning: str = ""


def _archive_action(result: OperationResult, open_archive, *, has_review: bool) -> PackageAction | None:
    data = result.value
    digest = data.get("archive_sha256")
    if len(result.artifact_refs) != 1 or not valid_archive_digest(digest):
        return None
    path = Path(result.artifact_refs[0])
    if path.suffix.casefold() not in {".zip", ".7z"}:
        return None
    partial = result.outcome is OperationOutcome.PARTIAL
    label = "发布预览"
    options = {"expected_sha256": digest}
    if has_review:
        # Only the legacy single-archive format has no review fields. Missing or
        # inconsistent review evidence cannot use its less specific handoff.
        if data.get("fomod_status") != "published" or "review" in data:
            return None
        try:
            summary = read_fomod_summary(data.get("fomod"))
        except ValueError:
            return None
        if summary.partial != partial:
            return None
        options["fomod"] = summary
        label = "确认并前往 Nexus 发布中心"
    return PackageAction(
        label,
        lambda: open_archive(path, None, **options),
        "安装包已保存，但部分步骤失败。请先查看详情。仍要前往 Nexus 发布中心吗？" if partial else "",
    )


def package_action(result, *, current, package, open_archive) -> PackageAction | None:
    if not result or result.outcome not in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
        return None
    data = result.value if isinstance(result.value, dict) else {}
    has_review = not _REVIEW_FIELDS.isdisjoint(data)
    if "archive_sha256" in data or has_review:
        return _archive_action(result, open_archive, has_review=has_review)
    candidates = plugin_candidates(result)
    plugins = tuple(
        PackageChoice(
            Path(p.target),
            p.scheme_id,
            exported_plugin=True,
            untranslated=p.untranslated,
            review=p.review,
            has_resources=len(p.artifacts) > 1,
        )
        for p in candidates
    )
    patches = tuple(
        PackageChoice(
            Path(item["object_ref"]),
            item["dsd"].get("scheme_id", ""),
            item,
            untranslated=item["dsd"].get("untranslated"),
            review=item["dsd"].get("review"),
        )
        for item in data.get("outcomes", ())
        if isinstance(item, dict)
        and item.get("status") == "succeeded"
        and isinstance(item.get("dsd"), dict)
        and item.get("object_ref") in result.artifact_refs
    )
    if not (plugins or patches):
        return None
    covered = {path for candidate in candidates for path in candidate.artifacts}
    covered.update(item.dsd["object_ref"] for item in patches)
    receipt = PackageReceipt(
        result, plugins + patches, current, not result.is_success or covered != set(result.artifact_refs)
    )
    return PackageAction("打包汉化…", lambda: package(receipt=receipt))


def preview_package(
    receipt: PackageReceipt | None,
    selected: tuple[tuple[PackageChoice, str], ...],
    *,
    resources_only: bool,
) -> PackageManifest:
    if not selected:
        raise PackageError("请勾选要打包的文件。")
    if receipt and any(choice.exported_plugin for choice, _ in selected):
        if not all(choice.exported_plugin for choice, _ in selected):
            raise PackageError("请分别打包插件和 DSD 补丁。")
        return plugin_manifest(
            receipt.result,
            selected_targets=tuple(str(choice.path) for choice, _ in selected),
            resources_only=resources_only,
        )
    return PackageManifest(tuple(choice.member(plugin_name) for choice, plugin_name in selected))


def release_scope(
    manifest: PackageManifest, scope: ReleaseScope, evidence, choices: tuple[PackageChoice, ...]
) -> ReleaseScope | None:
    """Keep local files external. Bind only the selected outputs of an identified export."""
    first = manifest.members[0]
    if not first.project_id:
        return None
    if first.project_id != scope.project_id or first.variant_id != scope.translation_version:
        raise PackageError("导出后已切换工程或翻译版本。请回到原工程重新导出。")
    sources = tuple(dict.fromkeys(member.source_id for member in manifest.members))
    if (
        not all(sources)
        or not first.variant_id
        or evidence is None
        or scope.project_revision is None
        or scope.variant_revision is None
    ):
        raise PackageError("无法确认文件来自哪个工程。请保存工程后重新导出，或在发布页选择汉化包。")
    untranslated = [c.untranslated for c in choices]
    review = [c.review for c in choices]
    return replace(
        scope,
        source_ids=sources,
        scheme_id=first.scheme_id or None,
        scheme_revision=first.scheme_revision,
        source_evidence=evidence(
            first.project_id,
            first.variant_id,
            sources,
            expected_revision=scope.project_revision,
            expected_variant_revision=scope.variant_revision,
        ),
        adapted_versions=tuple(pair for pair in scope.adapted_versions if pair[0] in sources),
        untranslated=sum(untranslated) if None not in untranslated else None,
        review=sum(review) if None not in review else None,
    )
