# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Mod task approvals use the existing desktop confirmation card and its worker."""

from types import SimpleNamespace

import pytest

from tests.ui.tools.smart_assistant.test_confirmation_lifecycle import _view
from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import _until
from transbridge.application.mod_tasks.types import TaskError
from transbridge.smart_assistant.tools import ExecutionContext, register_all


@pytest.fixture
def cards():
    register_all()
    view, parent, intents, _ = _view()
    try:
        yield view, intents
    finally:
        view.close()
        parent.close()


def test_release_confirmation_shows_target_and_full_text_before_approval(cards):
    view, intents = cards
    body = "正文" * 8000 + "最后一行"
    preview = {
        "ready": True,
        "account": "Translator",
        "page_id": 321,
        "page": "My mod",
        "archive": {"filename": "zh.zip"},
        "metadata": {
            "version": "2.0",
            "name": "Translation",
            "summary": "新简介",
            "page_description": body,
            "changelog": "追加说明",
        },
        "previous_summary": "旧简介",
        "warnings": ["包含未译项"],
        "description_diff": "正文改动",
    }

    def status(ctx, action, args):
        assert action == "tasks.status" and args == {"id": "p"}
        return {"action": "nexus.preview_release", "status": "completed", "result": preview}

    view._preview_loader.context_provider = lambda: ExecutionContext(
        SimpleNamespace(mod_tasks=SimpleNamespace(assistant=status))
    )
    step = {"tool": "nexus_publish", "args": {"preview_task_id": "p", "confirmed": True}}
    card = view.add_tool_card(step)
    _until(card._exec_btn.isEnabled, diagnostic=card._preview._summary.text)
    summary = card._preview._summary.text()
    assert all(text in summary for text in ("Translator", "My mod", "321", "zh.zip", "2.0", "包含未译项"))
    assert card._preview._toggle.isChecked()
    details = card._preview._details.toPlainText()
    assert all(text in details for text in ("旧简介", "新简介", "正文改动", "追加说明", body))
    card._exec_btn.click()
    assert intents == [("tool", step)]


@pytest.mark.parametrize("name", ["nexus_publish", "nexus_migrate"])
def test_stale_preview_never_enables_approval_for_an_opaque_task_id(cards, name):
    view, intents = cards

    def expired(*_):
        raise TaskError("TASK_NOT_FOUND", "原预览已过期")

    view._preview_loader.context_provider = lambda: ExecutionContext(
        SimpleNamespace(mod_tasks=SimpleNamespace(assistant=expired))
    )
    card = view.add_tool_card({"tool": name, "args": {"preview_task_id": "p", "confirmed": True}})
    _until(lambda: "原预览已过期" in card._preview._summary.text(), diagnostic=card._preview._summary.text)
    assert not card._exec_btn.isEnabled()
    card._exec_btn.click()
    assert not intents


def test_file_access_shows_each_path_even_with_no_workbench_entries(cards, tmp_path):
    view, _ = cards
    paths = [str(tmp_path / f"part-{n}.esp") for n in range(8)]
    view._preview_loader.context_provider = ExecutionContext
    card = view.add_tool_card({"tool": "nexus_preview_package", "args": {"paths": paths}})
    _until(card._exec_btn.isEnabled, diagnostic=card._preview._summary.text)
    assert "8 个文件" in card._preview._summary.text()
    assert card._preview._toggle.isChecked()
    assert all(path in card._preview._details.toPlainText() for path in paths)
