# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reviewing an investigation can only choose between evidence-backed suggestions."""

from dataclasses import replace
from threading import Event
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
from transbridge.ui.tools.smart_assistant.request_list_view import RequestListView
from transbridge.ui.tools.smart_assistant.request_progress_view import RequestProgressCard, RequestProgressPresenter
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
            {"goal": "术语", "total": 1000, "complete": 20, "partial": 3, "unread": 977},
            {"goal": "语气", "total": None, "reason": "缺少关联对话"},
        ),
        gaps=("缺少资料",),
        executable=True,
    )


@pytest.mark.parametrize("scale", [1, 1.5])
def test_review_shows_literal_evidence_preserves_focus_and_requires_explicit_choice(scale):
    findings = _sample()
    choices = []
    view = AgentResultView(findings, edits_enabled=True)
    view.choose.connect(choices.append)
    font = view.font()
    font.setPointSizeF(max(9, font.pointSizeF()) * scale)
    view.setFont(font)
    view.resize(320, 570)
    view.show()
    try:
        _APP.processEvents()
        assert view.table.model().rowCount() == 3 and view.detail.isReadOnly()
        assert "有分歧" == view.model.index(0, 0).data()
        coverage = view.coverage.toPlainText()
        assert "完整读取 20 条" in coverage and "未读 977 条" in coverage
        assert "范围未知" in coverage and "缺少资料" in coverage
        assert all(text in view.detail.toPlainText() for text in ("<b>台词</b>", "人物身份", "术语表", "left", "right"))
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
        assert "确认卡" in view.notice.text()
        view.unavailable()
        assert view.model.rowCount() == 0 and not view.detail.toPlainText() and not view.coverage.toPlainText()
    finally:
        view.close()


def test_recorded_changes_and_failures_are_distinct_from_suggestions_and_material_gaps():
    review = RequestReview(
        "r",
        "审查",
        (),
        changes=(RecordedChange("saved", "Book", "old", "new", 1, 1, "edit_translation"),),
        outcomes=(RecordedOutcome("edit_translation", "failed", "已跳过手动变更", "key"),),
    )
    dialog = RequestReviewDialog(review, findings=_sample(), failures_only=True)
    dialog.show()
    try:
        assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "操作凭据"
        assert "已跳过手动变更" in dialog.outcomes.toPlainText()
        assert "已保存 1 条" in dialog.summary.text()
        dialog.tabs.setCurrentIndex(0)
        assert dialog.investigations.model.rowCount() == 3
        assert dialog.investigations.select.isHidden()
    finally:
        dialog.close()
    view = AgentResultView(AgentFindings(gaps=("材料失效",)))
    assert not view.model.rowCount() and "材料失效" in view.coverage.toPlainText()
    assert "没有可核验" in view.notice.text() and view.select.isHidden()
    view.close()


@pytest.fixture
def review_case(composed):
    _, service, context = composed
    pending = []
    wake = []
    parent = QWidget()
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
        assert case.wake and "已记录选择" in view.notice.text()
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


def test_open_request_exposes_suggestion_review_before_final_confirmation(composed):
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
    try:
        assert not card.review.isHidden() and card.review.text() == "审查建议"
        card.review.click()
        assert opened == [("r", False)]
    finally:
        card.close()


def test_undelegated_project_card_reviews_only_the_bound_target_and_releases_access(review_case, composed):
    from transbridge.application.assistant_requests.models import ItemKind, RequestItem, UserRequest

    case = review_case
    binding = case.binding
    services = composed[0]
    project = replace(case.context, session_id=None, project_id="project", variant_id="variant")
    assert services.gui_session_commands.create_and_activate("Project", project).is_success
    target = binding.context = replace(
        project, session_id=services.session_lifecycle.active.aggregate.ref.identity.value
    )
    scope = tuple((name, getattr(target, name)) for name in ("owner_id", "session_id", "project_id", "variant_id"))
    request = UserRequest("r", target.session_id, "检查", (RequestItem("i", "检查", ItemKind.ANSWER),), scope=scope)
    case.service.transact(target, lambda state: state.update(requests=[request.to_dict()]))
    released = Event()
    loaded = Event()
    calls = []

    def candidates(context, request_id):
        calls.append((context, request_id))
        loaded.set()
        return ()

    case.service.agent_runtime = SimpleNamespace(
        projects=SimpleNamespace(subscribe=lambda callback: released.set, result_candidates=candidates)
    )
    binding.view = RequestListView(binding.facade)
    binding.control = None
    binding.management = SimpleNamespace(show_timeline=None)
    binding.result_review = case.review
    messages = SimpleNamespace(attach=lambda *args: None, detach=lambda card: card.close())
    presenter = RequestProgressPresenter(binding, messages, SmartAssistantTheme())
    try:
        presenter.display((request,))
        card = presenter.cards["r"]
        assert not card.review.isHidden() and card.review.text() == "跨工程汇总"
        card.review.click()
        work, received, _ = case.pending.pop()
        received(work())
        dialog = case.review.dialog
        assert dialog.investigations is None
        assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "跨工程汇总"
        assert loaded.wait(2) and calls == [(target, "r")]
        dialog.close()
        assert released.wait(2)
        binding.context = replace(target, project_id="other")
        presenter.display((request,))
        assert card.review.isHidden()
    finally:
        presenter.close()
