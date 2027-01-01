# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Turn a committed plugin export into one or more selectable, complete bundles."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
import re

from transbridge.application.contracts import OperationOutcome, OperationResult
from transbridge.parser.localized_resources import STRINGS_SUFFIXES

from .manifest import PackageManifest, PackageMember
from .validation import PLUGIN_SUFFIXES, PackageError


@dataclass(frozen=True, slots=True)
class PluginCandidate:
    target: str
    artifacts: tuple[str, ...]
    artifact_sha256: tuple[str, ...]
    source_id: str
    project_id: str
    variant_id: str
    variant_revision: int
    scheme_id: str
    scheme_revision: str
    untranslated: int | None = None
    review: int | None = None


def _successful_rows(result: OperationResult):
    if not isinstance(result.value, Mapping):
        return
    if result.value.get("is_batch"):
        for item in result.value.get("outcomes", ()):
            if (
                isinstance(item, Mapping)
                and item.get("status") == "succeeded"
                and item.get("outcome") == OperationOutcome.COMPLETED
            ):
                yield item.get("plugin"), item.get("artifact_refs", ())
    elif result.is_success:
        yield result.value.get("plugin"), result.artifact_refs


def plugin_candidates(result: OperationResult) -> tuple[PluginCandidate, ...]:
    """Only enumerate committed exports. No disk reads on the UI thread."""
    outputs = set(result.artifact_refs)
    candidates = []
    for data, paths in _successful_rows(result):
        if not isinstance(data, Mapping) or not paths or not isinstance(paths, (tuple, list)):
            continue
        digests = data.get("artifact_sha256")
        if (
            not isinstance(digests, (tuple, list))
            or len(paths) != len(digests)
            or any(not isinstance(d, str) or not re.fullmatch("[0-9a-f]{64}", d) for d in digests)
            or any(not isinstance(path, str) or path not in outputs for path in paths)
            or Path(paths[0]).suffix.casefold() not in PLUGIN_SUFFIXES
        ):
            continue
        candidates.append(
            PluginCandidate(
                paths[0],
                tuple(paths),
                tuple(digests),
                data.get("source_id", ""),
                data.get("project_id", ""),
                data.get("variant_id", ""),
                data.get("variant_revision", 0),
                data.get("scheme_id", ""),
                data.get("scheme_revision", ""),
                data.get("untranslated"),
                data.get("review"),
            )
        )
    return tuple(candidates)


def _bundle_members(candidate: PluginCandidate, *, resources_only: bool):
    plugin = Path(candidate.target)
    if resources_only and len(candidate.artifacts) == 1:
        raise PackageError(f"「{plugin.name}」没有单独的 Strings 或 BSA。请改为打包插件。")
    for name, digest in zip(candidate.artifacts, candidate.artifact_sha256, strict=True):
        path = Path(name)
        if path == plugin:
            if resources_only:
                continue
            kind = "plugin"
        elif path.suffix.casefold() in STRINGS_SUFFIXES:
            if (
                path.parent.parent != plugin.parent
                or path.parent.name.casefold() != "strings"
                or path.stem.rpartition("_")[0].casefold() != plugin.stem.casefold()
            ):
                raise PackageError(f"「{path.name}」的名称或位置与「{plugin.name}」不符。请重新导出插件和 Strings。")
            kind = "strings"
        elif path.suffix.casefold() == ".bsa" and path.parent == plugin.parent:
            kind = "bsa"
        else:
            raise PackageError(f"无法把「{path.name}」与「{plugin.name}」一起打包。请重新导出插件。")
        yield PackageMember(
            path,
            f"Strings/{path.name}" if kind == "strings" else path.name,
            candidate.source_id,
            candidate.variant_id,
            candidate.scheme_id,
            kind,
            artifact_sha256=digest,
            project_id=candidate.project_id,
            scheme_revision=candidate.scheme_revision,
            variant_revision=candidate.variant_revision,
        )


def plugin_manifest(
    result: OperationResult,
    *,
    source_ids: tuple[str, ...] = (),
    variant_id: str = "",
    scheme_id: str = "",
    selected_targets: tuple[str, ...] | None = None,
    resources_only: bool = False,
) -> PackageManifest:
    """Require explicit narrowing for incomplete batches and non-plugin outputs."""
    candidates = plugin_candidates(result)
    if selected_targets is None:
        covered = {path for candidate in candidates for path in candidate.artifacts}
        if not result.is_success or covered != set(result.artifact_refs):
            raise PackageError("这次导出的文件无法全部打包。请只勾选已成功导出的插件。")
    else:
        targets = {Path(path) for path in selected_targets}
        candidates = tuple(c for c in candidates if Path(c.target) in targets)
        if not candidates or len(candidates) != len(targets) or {Path(c.target) for c in candidates} != targets:
            raise PackageError("无法确定要使用哪份导出文件。请从成功导出的插件中重新选择。")
    if variant_id and any(c.variant_id != variant_id for c in candidates):
        raise PackageError("所选插件来自其他翻译版本。请切回原版本或重新导出。")
    if scheme_id and any(c.scheme_id != scheme_id for c in candidates):
        raise PackageError("所选插件使用了其他译名方案。请按当前方案重新导出。")
    if source_ids and set(source_ids) != {c.source_id for c in candidates}:
        raise PackageError("所选来源与导出时不同。请重新选择来源并导出。")
    return PackageManifest(
        tuple(
            member for candidate in candidates for member in _bundle_members(candidate, resources_only=resources_only)
        )
    )
