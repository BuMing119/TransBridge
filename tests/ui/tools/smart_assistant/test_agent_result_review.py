# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reviewing an investigation can only choose between evidence-backed suggestions."""

from dataclasses import replace
from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget
import pytest

from transbridge.application.assistant_agents.findings import Suggestion
from transbridge.application.assistant_requests.agent_findings import AgentFindings
from transbridge.application.assistant_requests.result_review import RecordedChange, RecordedOutcome, RequestReview
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.ui.tools.smart_assistant.agent_result_view import AgentResultView
from transbridge.ui.tools.smart_assistant.operation_preview import operation_summary
from transbridge.ui.tools.smart_assistant.request_progress_view import RequestProgressCard
from transbridge.ui.tools.smart_assistant.result_review import RequestResultReviewBinding, RequestReviewDialog
from transbridge.ui.tools.smart_assistant.theme_support import SmartAssistantTheme

pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]
_APP = QApplication.instance() or QApplication([])


def _sample():
    first = Suggestion(
        "source",
        "v1",
        EntryKey(SourceNamespace.legacy(), "key", "Sword"),
        "Sword",
        "甲",
        1,
        "<b>台词</b>",
        0,
        "剑",
        ("术语表", "人物身份"),
        ({"run_id": "left", "version": 4, "index": 0}, {"run_id": "right", "version": 4, "index": 1}),
        ("i",),
        conflict=True,
        execution_eligible=True,
    )
    second = replace(first, suggestion="刀", refs=({"run_id": "right", "version": 4, "index": 2},), reasons=("语境",))
    other = replace(
        first,
        entry_key=EntryKey(SourceNamespace.legacy(), "key", "Book"),
        original="Book",
        stale=True,
        conflict=False,
        execution_eligible=False,
        suggestion="书",
        refs=(),
    )
    return AgentFindings(
        suggestions=(first, second, other),
        coverage=(
            {"goal": "术语", "total": 120, "complete": 80, "partial": 5, "unread": 35, "run_id": "left"},
            {"goal": "语气", "total": None, "reason": "internal", "run_id": "right"},
        ),
        gaps=("缺少资料",),
        executable=True,
    )


@pytest.mark.parametrize("scale", [1, 1.5])
def test_review_shows_literal_evidence_preserves_focus_and_requires_explicit_choice(scale, own_window):
    findings = _sample()
    choices = []
    view = own_window(AgentResultView(findings, edits_enabled=True))
    view.choose.connect(choices.append)
    font = view.font()
    font.setPointSizeF(max(9, font.pointSizeF()) * scale)
    view.setFont(font)
    view.resize(320, 570)
    view.show()
    try:
        _APP.processEvents()
        assert view.table.model().rowCount() == 3 and view.detail.isReadOnly()
        assert view.table.isColumnHidden(3) and view.table.isColumnHidden(4)
        view.resize(870, 570)
        _APP.processEvents()
        assert not view.table.isColumnHidden(3) and not view.table.isColumnHidden(4)
        view.resize(320, 570)
        _APP.processEvents()
        assert "有分歧" == view.model.index(0, 0).data()
        coverage = view.coverage.toPlainText()
        assert "完整读取 80 条" in coverage and "未读 35 条" in coverage
        assert "范围未知" in coverage and "缺少资料" in coverage
        assert "部分读取 5 条" in coverage and "%" not in coverage and "检查完" not in coverage
        assert "internal" not in coverage
        detail = view.detail.toPlainText()
        assert all(text in detail for text in ("<b>台词</b>", "人物身份", "术语表", "来源 · 术语、语气", "词条 · key"))
        assert not any(token in detail for token in ("left", "right", "版本", "原文标识", "source", "legacy:v1"))
        view.table.selectRow(2)
        assert "Book" in view.detail.toPlainText() and view.select.isHidden()
        assert view.model.index(2, 0).data() == "已过期"
        view.table.selectRow(1)
        assert not choices and view.select.isVisible()
        assert view.select.geometry().right() <= view.width()
        view.select.setFocus()
        QTest.keyClick(view.select, Qt.Key.Key_Space)
        assert choices == [findings.suggestions[1].refs]
        view.select.click()
        assert len(choices) == 1
        view.display(replace(findings, selected_refs=choices[0]), chosen=choices[0])
        assert view.model.index(1, 0).data() == "已选定"
        assert not view.select.isEnabled() and "刀" in view.detail.toPlainText()
        assert view.notice.text() == "已选“刀”"
        view.unavailable()
        assert view.model.rowCount() == 0 and not view.detail.toPlainText() and not view.coverage.toPlainText()
    finally:
        view.close()


def test_recorded_changes_and_failures_are_distinct_from_suggestions_and_material_gaps(own_window):
    review = RequestReview(
        "r",
        "审查",
        (),
        changes=(RecordedChange("saved", "Book", "old", "new", 1, 1, "edit_translation"),),
        outcomes=(RecordedOutcome("edit_translation", "failed", "已跳过手动变更", "key"),),
    )
    dialog = own_window(RequestReviewDialog(review, findings=_sample(), failures_only=True))
    dialog.show()
    try:
        assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "操作记录"
        assert "已跳过手动变更" in dialog.outcomes.toPlainText()
        assert "已保存 1 条" in dialog.summary.text()
        dialog.tabs.setCurrentIndex(0)
        assert dialog.investigations.model.rowCount() == 3
        assert dialog.investigations.select.isHidden()
    finally:
        dialog.close()
    view = own_window(AgentResultView(AgentFindings(gaps=("材料失效",))))
    assert not view.model.rowCount() and "材料失效" in view.coverage.toPlainText()
    assert "没有可用" in view.notice.text() and view.select.isHidden()
    view.close()


@pytest.fixture
def review_case(composed, own_window):
    _, service, context = composed
    pending = []
    wake = []
    parent = own_window(QWidget())
    binding = SimpleNamespace(
        facade=parent,
        service=service,
        context=context,
        _closed=False,
        _turn_generation=0,
        session_loading=SimpleNamespace(preview=False),
        active=True,
        background=SimpleNamespace(submit=lambda work, received, **options: pending.append((work, received, options))),
        wake=lambda: wake.append(True),
    )
    review = RequestResultReviewBinding(binding)

    def open_dialog():
        review.show("r", investigation_revision=1)
        load, received, _ = pending.pop()
        received(load())
        return review.dialog.investigations

    try:
        yield SimpleNamespace(
            binding=binding,
            service=service,
            context=context,
            view=open_dialog,
            pending=pending,
            wake=wake,
            review=review,
        )
    finally:
        review.close()
        parent.close()


@pytest.mark.parametrize("execution", [True, False])
def test_inspection_writes_nothing_and_a_preference_never_approves_an_edit(composed, review_case, execution):
    from tests.application.assistant_requests.test_agent_findings import seed_findings

    entries = seed_findings(composed, execution=execution)
    case = review_case
    initial = case.service.state(case.context)
    view = case.view()
    assert case.service.state(case.context) == initial
    assert view.model.rowCount() == 2
    assert view.select.isHidden() is not execution
    if execution:
        view.table.selectRow(1)
        view.select.click()
        work, received, _ = case.pending.pop()
        received(work())
        state = case.service.state(case.context)
        assert state["agent_choices"]["r"]["refs"] == list(view.model.rows[1].refs)
        assert case.wake and "已选" in view.notice.text()
        assert not state.get("confirmations")
        assert not case.service.requests(state)[0].effects
    else:
        view.select.click()
        assert not case.pending and not case.wake and case.service.state(case.context) == initial
    assert entries[0].translation == "甲"


def test_revoke_or_close_before_delivery_never_selects_another_run(composed, review_case):
    from tests.application.assistant_requests.test_agent_findings import seed_findings

    seed_findings(composed)
    case = review_case
    view = case.view()
    view.select.click()
    work, received, options = case.pending.pop()
    case.review.dialog.close()
    received(work())
    assert not case.service.state(case.context).get("agent_choices") and not case.wake
    view = case.view()
    view.select.click()
    work, received, _ = case.pending.pop()
    case.binding._turn_generation += 1
    received(work())
    assert not case.service.state(case.context).get("agent_choices") and not case.wake
    view = case.view()
    view.select.click()
    work, received, options = case.pending.pop()
    case.service.agent_runtime.edits_enabled = False
    with pytest.raises(ValueError) as err:
        work()
    options["failed"](err.value)
    assert not view.model.rows and not view.detail.toPlainText() and not case.wake
    case.review.show("r", investigation_revision=1)
    load, received, _ = case.pending.pop()
    read = load()
    case.binding._turn_generation += 1
    received(read)
    assert case.review.dialog is None


def test_open_request_exposes_suggestion_review_before_final_confirmation(composed, own_window):
    from tests.application.assistant_requests.test_agent_findings import seed_findings

    seed_findings(composed)
    _, service, context = composed
    (request,) = service.requests(service.state(context))
    opened = []
    card = RequestProgressCard(
        request,
        control=None,
        timeline=None,
        undo=lambda: None,
        theme=SmartAssistantTheme(),
        review=lambda rid, failed: opened.append((rid, failed)),
    )
    own_window(card)
    try:
        assert not card.review.isHidden() and card.review.text() == "查看修改建议"
        card.review.click()
        assert opened == [("r", False)]
    finally:
        card.close()


def test_followup_review_limits_choices_to_authorized_findings_without_opening_source_pages(own_window):
    from transbridge.application.assistant_requests.models import ItemKind, RequestItem, UserRequest

    request = UserRequest(
        "edit",
        "s",
        "只改术语",
        (RequestItem("i", "改术语", ItemKind.EXECUTION),),
        related_to="original",
        source_message_ids=("message",),
        agent_edit_sources=(("left", 4), ("right", 4)),
    )
    sample = _sample()
    findings = replace(
        sample,
        suggestions=sample.suggestions[:2],
        coverage=tuple(dict(row, request_id="original", version=4, finding_count=2) for row in sample.coverage),
    )
    opened, choices, pages = [], [], []
    card = RequestProgressCard(
        request,
        control=None,
        timeline=None,
        undo=lambda: None,
        theme=SmartAssistantTheme(),
        review=lambda rid, failed: opened.append(rid),
    )
    own_window(card)
    dialog = RequestReviewDialog(
        RequestReview(request.request_id, request.goal, ()),
        findings=findings,
        choose=choices.append,
        read_page=lambda *args: pages.append(args),
    )
    own_window(dialog)
    try:
        assert not card.review.isHidden()
        card.review.click()
        assert opened == ["edit"] and dialog.evidence is None
        dialog.investigations.table.selectRow(1)
        dialog.investigations.select.click()
        assert choices == [findings.suggestions[1].refs] and not pages
    finally:
        card.close()
        dialog.close()


def test_missing_context_omitted_and_literal_none_preserved(own_window):
    sample = _sample()
    row = replace(sample.suggestions[0], context=None, original="None", translation="None")
    view = own_window(AgentResultView(replace(sample, suggestions=(row,))))
    try:
        detail = view.detail.toPlainText()
        assert "原文 · None" in detail and "检查时译文 · None" in detail
        assert "语境" not in detail
    finally:
        view.close()


def test_completed_check_without_suggestions_differs_from_unavailable_results(own_window):
    row = {
        "goal": "术语",
        "total": 2,
        "complete": 2,
        "partial": 0,
        "unread": 0,
        "status": "completed",
        "finding_count": 1,
    }
    view = own_window(AgentResultView(AgentFindings(coverage=(row,))))
    try:
        assert view.notice.text() == "检查已结束，没有修改建议。"
        view.display(AgentFindings(gaps=("检查中断",)))
        assert "检查已结束" not in view.notice.text() and "检查中断" in view.coverage.toPlainText()
    finally:
        view.close()


def test_serialized_entry_keys_are_displayed_locally_but_still_locate_original(own_window):
    key = EntryKey(SourceNamespace.legacy(), "INFO:123", "Sword").serialize()
    assert operation_summary({"tool": "edit_translation", "args": {"entry_id": key}}) == "目标词条：INFO:123"
    review = RequestReview(
        "r",
        "检查",
        (),
        changes=(RecordedChange(key, "Sword", "刀", "剑", 1, 1, "edit_translation"),),
        outcomes=(RecordedOutcome("edit_translation", "failed", "词条已改动", key),),
    )
    located = []
    dialog = own_window(RequestReviewDialog(review, locate=located.append))
    try:
        assert dialog.changes.model.index(0, 0).data() == "INFO:123"
        assert "legacy:v1" not in dialog.changes.full_text.toPlainText()
        assert "INFO:123" in dialog.outcomes.toPlainText() and "legacy:v1" not in dialog.outcomes.toPlainText()
        dialog.locate.click()
        assert located == [(key,)]
    finally:
        dialog.close()
