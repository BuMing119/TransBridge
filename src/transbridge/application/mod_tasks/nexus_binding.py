# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Translate an assistant's explicit selection into one existing project command."""

from dataclasses import dataclass, replace
from pathlib import Path

from transbridge.application.nexus.contracts import Selection
from transbridge.application.nexus.privacy import safe_detail
from transbridge.application.projects.nexus_binding import (
    NexusAdaptation,
    NexusBindingCommands,
    NexusProjectBinding,
    NexusProjectScope,
    NexusTarget,
    NexusTrack,
)

from .types import Result, TaskError


@dataclass(frozen=True, slots=True)
class BindingSnapshot:
    commands: NexusBindingCommands
    scope: NexusProjectScope
    binding: NexusProjectBinding


def capture(ctx, project_id: str, variant_id: str) -> BindingSnapshot:
    commands = ctx.nexus_commands
    scope = commands.capture() if commands else None
    if (
        not scope
        or scope.project_id != project_id
        or ctx.active_version_identity != (project_id, variant_id)
        or ctx.project_revision != scope.project_revision
    ):
        raise TaskError("NEXUS_PROJECT_STALE", "请打开并保存当前工程，核实翻译版本后重试。")
    return BindingSnapshot(commands, scope, ctx.nexus_binding or NexusProjectBinding())


def describe(run, project: BindingSnapshot) -> Result:
    sources = project.commands.sources()
    account = run.nexus.config.authorized_account(run.generation)
    run.check()
    if project.commands.capture() != project.scope:
        raise TaskError("NEXUS_PROJECT_STALE", "工程已更改，请重新查询关联。")
    return Result({
        "sources": [
            {
                "source_id": s["source_id"],
                "name": safe_detail(s.get("display_name") or Path(s.get("location") or "").name),
            }
            for s in sources
        ],
        "tracks": [
            {
                "page_id": t.page_id,
                "file_id": t.file_id,
                "source_ids": list(t.source_ids),
                "adapted_version_id": t.evidence[0].version_id if t.evidence else None,
                "adapted_version": safe_detail(t.evidence[0].version) if t.evidence else None,
            }
            for t in project.binding.tracks
        ],
        "targets": [
            {"page_id": t.page_id, "file_id": t.file_id, "source_ids": list(t.source_ids), "scheme_id": t.scheme_id}
            for t in project.binding.targets
            if account and t.account_id == account.account_id
        ],
    })


def _remove(binding: NexusProjectBinding, account_id: int, params: dict) -> NexusProjectBinding:
    def matches(item):
        return (
            item.page_id == params["page_id"]
            and item.file_id == params.get("file_id")
            and set(item.source_ids) == set(params["source_ids"])
        )

    if params["kind"] == "original":
        updated = replace(binding, tracks=tuple(t for t in binding.tracks if not matches(t)))
    else:
        targets = tuple(
            t
            for t in binding.targets
            if not (matches(t) and t.scheme_id == params.get("scheme_id") and t.account_id == account_id)
        )
        updated = replace(binding, targets=targets)
    if updated == binding:
        raise TaskError("NEXUS_NOT_BOUND", "没有找到完全匹配的关联，请重新查询当前工程的关联。")
    return updated


def _track(binding: NexusProjectBinding, choice: Selection, sources: tuple[str, ...]) -> NexusProjectBinding:
    if not choice.file or not sources:
        raise TaskError("NEXUS_SOURCE_REQUIRED", "跟踪原版时请选择原版文件和至少一个工程源文件。")
    track = NexusTrack(choice.page.page_id, choice.page.mod_id, choice.file.file_id, sources)
    old = next((t for t in binding.tracks if t.file_id == track.file_id), None)
    if old:
        if (old.page_id, old.mod_id) != (track.page_id, track.mod_id):
            raise TaskError("NEXUS_PAGE_CHANGED", "原版文件与已关联的页面不符，请重新核对。")
        if set(old.source_ids) == set(sources):
            return binding  # Repeating the same request must not discard adaptation evidence.
    return replace(binding, tracks=tuple(t for t in binding.tracks if t != old) + (track,))


def _target(binding: NexusProjectBinding, target: NexusTarget) -> NexusProjectBinding:
    remaining = []
    for existing in binding.targets:
        if existing.scheme_id != target.scheme_id or set(existing.source_ids) != set(target.source_ids):
            remaining.append(existing)
        elif existing.account_id != target.account_id:
            raise TaskError("NEXUS_ACCOUNT_CHANGED", "这组文件已关联其他账号的汉化页面，请先切换账号核实。")
        elif (existing.page_id, existing.mod_id, existing.file_id) == (target.page_id, target.mod_id, target.file_id):
            return binding
    return replace(binding, targets=(*remaining, target))


def _write(run, project: BindingSnapshot, choice: Selection | None, account_id: int, params: dict):
    sources = tuple(params["source_ids"])
    scheme = params.get("scheme_id")
    if params.get("kind") == "original" and scheme:
        raise TaskError("NEXUS_SCHEME_INVALID", "原版关联无需指定译名方案。")
    verified = ()
    if choice is None:
        binding = _remove(project.binding, account_id, params)
    elif choice.version and choice.file:
        adaptation = NexusAdaptation(
            choice.page.page_id,
            choice.page.mod_id,
            choice.file.file_id,
            choice.version.version_id,
            choice.version.version,
            sources,
        )
        return run.commit(lambda: project.commands.confirm_adaptation(adaptation, project.scope))
    elif params["kind"] == "original":
        binding = _track(project.binding, choice, sources)
    else:
        if not choice.page.can_publish:
            raise TaskError("NEXUS_TARGET_UNVERIFIED", "当前账号没有这个汉化页面的发布权限。")
        if scheme:
            run.nexus.projects.nexus_scheme_revision(run.project_id, run.variant_id, scheme)
        target = NexusTarget(
            choice.page.page_id,
            choice.page.mod_id,
            choice.file.file_id if choice.file else None,
            account_id,
            sources,
            scheme,
        )
        binding = _target(project.binding, target)
        verified = (target,)
    return run.commit(
        lambda: project.commands.save(binding, project.scope, account_id=account_id, verified_targets=verified)
    )


def commit(run, project: BindingSnapshot, choice: Selection | None, params: dict) -> Result:
    account = run.nexus.config.authorized_account(run.generation)
    if not account:
        raise TaskError("NEXUS_ACCOUNT_CHANGED", "请在设置中连接并验证 Nexus Mods 账号后重试。")
    try:
        result = _write(run, project, choice, account.account_id, params)
    except ValueError as exc:
        raise TaskError("NEXUS_BINDING_INVALID", "页面、文件或版本与工程关联不符，请核对后重试。") from exc
    if not result.is_success:
        messages = {
            "NEXUS_PROJECT_STALE": "工程已更改，请重新查询当前关联。",
            "NEXUS_SOURCE_SAVE_REQUIRED": "请先保存工程中的源文件变更。",
            "NEXUS_TARGET_UNVERIFIED": "请用有发布权限的账号重新选择汉化页面。",
        }
        code = result.diagnostics[0].code if result.diagnostics else ""
        if code in messages:
            raise TaskError(code, messages[code])
        raise TaskError("NEXUS_BINDING_FAILED", "未能保存关联，请核实原版和工程源文件是否匹配。")
    return Result({"project_revision": result.value["project_revision"]})
