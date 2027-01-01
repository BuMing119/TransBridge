# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind assistant edit requests to the captured rows and the workbench commands."""

from dataclasses import dataclass

from transbridge.application.translation.entry_alias import ai_entry_key
from transbridge.application.workbench_edits import (
    EntryEdit,
    changed_entry_states,
    stage_edit,
    translation_edit,
    validate_stage,
)

from ._project_tool_mutations import ProjectToolTarget
from .diagnostics import technical_error
from .types import ToolResult
from .undo_capture import capture_variant_command
from .workbench_rows import current_workbench_source


@dataclass(frozen=True, slots=True)
class PreparedEntryEdits:
    edits: tuple[EntryEdit, ...]
    missing: tuple[str, ...]


class _EditConflict(ValueError):
    def __init__(self, changed):
        super().__init__("目标词条已被其他操作修改，请重新载入后核对。")
        self.changed = changed


def translation_rows(args):
    additional = args.get("additional_edits", [])
    if (
        not isinstance(additional, list)
        or ("additional_edits" in args and not additional)
        or any(not isinstance(row, dict) or set(row) != {"entry_id", "new_translation"} for row in additional)
    ):
        raise ValueError("每条附加建议必须仅包含词条标识和建议译文。")
    return (args, *additional)


def prepare_entry_edits(tool, args, ctx, collection, *, projected=None) -> PreparedEntryEdits:
    captured = getattr(ctx, "_target_collection", None)
    source = captured if captured is not None else collection
    if source is None:
        raise ValueError("当前没有加载翻译集合")
    if tool == "edit_translation":
        if "additional_edits" in args:
            from ..agent_edit_review import needs_edit_card

            if not needs_edit_card(getattr(ctx, "assistant_gate", None)):
                raise ValueError("附加修改只能来自已确认的调查建议。")
        rows = translation_rows(args)
        ids = tuple(row["entry_id"] for row in rows)
    elif tool == "set_stage":
        validate_stage(args["stage"])
        ids = args["entry_ids"]
        if not ids:
            raise ValueError("entry_ids 不能为空")
    else:
        raise ValueError(f"未知的编辑工具：{tool}")
    edits = {}
    missing = []
    selected = getattr(ctx, "selected_entry_ids", ())
    for index, entry_id in enumerate(ids):
        if not isinstance(entry_id, str) or not entry_id:
            raise ValueError("条目标识必须为非空字符串。")
        entry = source.get(entry_id, reject_ambiguous=True)
        if entry is None:
            if tool == "edit_translation":
                raise ValueError(f"条目不存在: {entry_id}")
            if entry_id not in missing:
                missing.append(entry_id)
            continue
        if selected and ai_entry_key(entry) not in selected and entry.identity.serialize() not in selected:
            raise ValueError(f"词条不在已确认的选区内：{entry_id}")
        if entry.identity in edits:
            if tool == "edit_translation":
                raise ValueError("同一词条不能重复提交修改。")
            continue
        before = projected.get(entry.identity) if projected else None
        if before is None:
            before = entry.snapshot()
        edits[entry.identity] = (
            translation_edit(before, rows[index]["new_translation"], rows[index].get("new_stage"))
            if tool == "edit_translation"
            else stage_edit(before, args["stage"])
        )
    return PreparedEntryEdits(tuple(edits.values()), tuple(missing))


def _commit_edits(tool, ctx, prepared, warnings, *, agent=None):
    target = ProjectToolTarget.capture(ctx)
    app = target.app

    def commit():
        if agent is not None:
            if not getattr(ctx, "assistant_effect_id", "") or getattr(ctx, "assistant_gate", None) is None:
                raise ValueError("调查建议没有有效的请求执行许可。")
        expected = target.expected()
        current = current_workbench_source(ctx, app.collection)
        projection = app.entry_projection(edit.before.entry_key for edit in prepared.edits)
        changed = set()
        for index, edit in enumerate(prepared.edits):
            key = edit.before.entry_key
            if target.collection is None or target.collection.get(key) is None:
                raise ValueError("词条不在捕获的来源或选区内。")
            entry = None if current is None else current.get(key)
            if not projection.matches(edit.before, entry):
                changed.add(index)
        if changed:
            raise _EditConflict(changed)
        if agent is not None:
            agent.validate(ctx.assistant_gate, ctx, prepared.edits)
        states = changed_entry_states(prepared.edits)
        if not states:
            return
        if app.project_commands is None or app.runtime_context is None:
            raise ValueError("工程写入服务不可用，请重新打开工程后再试。")

        def command():
            if tool == "edit_translation" and len(prepared.edits) == 1:
                (edit,) = prepared.edits
                return app.update_projected_entry(
                    edit.before.entry_key, translation=edit.translation, stage=edit.stage, **expected
                )
            return app.project_commands.replace_entry_states(states, app.runtime_context, **expected)

        result = capture_variant_command(ctx, command, warnings=warnings)
        if not result.is_success:
            raise ValueError("；".join(item.message for item in result.diagnostics) or "词条修改未提交。")
        target.acknowledge_projection(preserve_scope=True)

    target.dispatch(commit)


def execute_entry_edit(tool, args, ctx, collection):
    warnings = []
    review = getattr(ctx, "entry_edit_review", None)
    agent = getattr(review, "agent", None)
    try:
        prepared = (
            review.resolve(tool, args, ctx) if review is not None else prepare_entry_edits(tool, args, ctx, collection)
        )
        if agent is None:
            from ..agent_edit_review import needs_edit_card

            if "additional_edits" in args or needs_edit_card(getattr(ctx, "assistant_gate", None)):
                raise ValueError("调查建议没有有效的请求确认卡。")
        _commit_edits(tool, ctx, prepared, warnings, agent=agent)
    except (RuntimeError, TypeError, ValueError, OSError) as exc:
        code = "EDIT_REVIEW_STALE" if isinstance(exc, _EditConflict) else None
        if agent is not None:
            failed = []
            for index, row in enumerate(translation_rows(review.args)):
                item = {"entry_id": row["entry_id"], "reason": "请核对操作记录。"}
                if isinstance(exc, _EditConflict):
                    if index in exc.changed:
                        item.update(status="changed", reason="词条已改动，请重新核对。")
                    else:
                        item.update(status="skipped", reason="同批其他词条已改动，未提交。")
                failed.append(item)
            return ToolResult.fail(technical_error(exc), failed_items=failed, error_code=code)
        return ToolResult.fail(technical_error(exc), error_code=code)
    if tool == "edit_translation":
        if len(prepared.edits) > 1:
            return ToolResult.ok(
                f"已提交 {len(prepared.edits)} 条修改建议",
                data={
                    "updated_count": len(prepared.edits),
                    "committed": [
                        {"entry_id": row["entry_id"], "finding_refs": list(proposal.refs)}
                        for row, proposal in zip(translation_rows(review.args), agent.suggestions, strict=True)
                    ],
                },
                warnings=warnings or None,
            )
        (edit,) = prepared.edits
        return ToolResult.ok(
            f"已更新 {args['entry_id']}" if edit.changed else f"{args['entry_id']} 的译文和状态已一致",
            data={
                **({"finding_refs": list(agent.suggestions[0].refs)} if agent is not None else {}),
                "entry_id": args["entry_id"],
                "old_translation": edit.before.translation[:100],
                "new_translation": edit.translation[:100],
                "stage": edit.stage,
                "stage_changed": edit.stage != edit.before.stage,
            },
            warnings=warnings or None,
        )
    updated = sum(edit.changed for edit in prepared.edits)
    message = f"已将 {updated} 条条目设为 stage={args['stage']}"
    if prepared.missing:
        result = ToolResult.partial_ok(
            f"{message}（{len(prepared.missing)} 条未找到）",
            data={"updated_count": updated, "not_found": list(prepared.missing)},
            failed_items=[{"entry_id": key, "reason": "条目不存在"} for key in prepared.missing],
        )
        result.warnings = warnings or None
        return result
    return ToolResult.ok(message, data={"updated_count": updated}, warnings=warnings or None)
