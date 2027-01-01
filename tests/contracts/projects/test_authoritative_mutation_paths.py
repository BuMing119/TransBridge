"""Guard the UI/task adapters that historically bypassed the V2 aggregate."""

import ast
from pathlib import Path

_ROOT = Path(__file__).parents[3] / "src" / "transbridge"


def _source(relative: str) -> str:
    return (_ROOT / relative).read_text(encoding="utf-8")


_MUTATION_FILES = (
    "smart_assistant/tools/_dictionary_application.py",
    "smart_assistant/tools/tool_editor.py",
    "smart_assistant/tools/types/execution_context.py",
    "smart_assistant/tools/types/hitl.py",
    "smart_assistant/tools/types/tool_result.py",
    "application/sync/download_merge.py",
    "ui/tools/ai_translator/task_session.py",
    "ui/tools/dictionary_lookup.py",
    "ui/workbench/step2.py",
    "ui/workbench/entry_state_commit.py",
    "ui/workbench/inline_edit.py",
    "ui/workbench/translation_reset.py",
    "ui/workbench/translation_stage_action.py",
)


class _ProjectionWriteVisitor(ast.NodeVisitor):
    def __init__(self, relative: str) -> None:
        self.relative = relative
        self.functions: list[str] = []
        self.writes: set[tuple[str, str, str]] = set()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.functions.append(node.name)
        self.generic_visit(node)
        self.functions.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._record(target)
        self.generic_visit(node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._record(node.target)
        if node.value is not None:
            self.generic_visit(node.value)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self._record(node.target)
        self.generic_visit(node.value)

    def _record(self, target: ast.expr) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                self._record(item)
            return
        if isinstance(target, ast.Attribute) and target.attr in {"collection", "translation", "stage"}:
            self.writes.add((self.relative, ".".join(self.functions), target.attr))


def test_known_translation_adapters_commit_or_fail_closed_for_v2_projects() -> None:
    assert "lambda: plan.commit(" in _source("smart_assistant/tools/_dictionary_application.py")
    assert "commands.replace_entry_states(" in _source("application/projects/dictionary_apply.py")
    assert "return merge_saved_results(" in _source("smart_assistant/tools/translation_task_results.py")
    assert "commands.merge_entry_states(" in _source("smart_assistant/tools/translation_task_merge.py")
    assert "commands.merge_entry_states(" in _source("application/sync/download_merge.py")
    for action in ("translation_stage_action", "translation_reset"):
        source = _source(f"ui/workbench/{action}.py")
        assert "self._commit = EntryStateCommit(" in source
        assert "return self._commit.apply(" in source
    assert "commands.replace_entry_states(" in _source("ui/workbench/entry_state_commit.py")
    assert "self.context.update_projected_entry(" in _source("ui/workbench/inline_edit.py")

    task_ai = _source("ui/tools/ai_translator/task_session_merge.py")
    assert "persistence.freeze_merge_translation(" in task_ai
    assert "commit_mutation=session.commit_mutation" in task_ai
    assert "commands.merge_entry_states(" in _source("ui/version_persistence.py")


def test_download_card_requires_the_shared_plan_without_direct_projection_writes() -> None:
    download_card = _source("ui/workbench/cards/download_card.py")
    assert 'self._dispatch_planned("download", self._ctx)' in download_card
    assert "return self.download()" in download_card
    assert "download_to_collection" not in download_card
    assert "collection_changed.emit" not in download_card


def test_materialized_projection_divergence_guard_delegates_to_consistency_tracker() -> None:
    assert "return self._project_view.diverged()" in _source("ui/context.py")
    assert "return self._consistency.diverged(" in _source("ui/project_view_binding.py")


def test_translation_adapters_do_not_write_directly_to_projection_rows() -> None:
    writes: set[tuple[str, str, str]] = set()
    for relative in _MUTATION_FILES:
        visitor = _ProjectionWriteVisitor(relative)
        visitor.visit(ast.parse(_source(relative), filename=relative))
        writes.update(visitor.writes)

    assert not writes
