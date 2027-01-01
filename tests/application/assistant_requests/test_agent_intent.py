# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The router may propose a check, never authorize one by inventing or narrowing an instruction."""

import pytest

from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    RequestItem,
    UserRequest,
)
from transbridge.application.assistant_requests.routing import (
    RoutingBatch,
    RoutingSource,
    apply_proposal,
    parse_proposal,
)
from transbridge.application.assistant_requests.routing_commit import direct_replies


def _check(name="术语检查", *, completed=False):
    execution = AssistantExecutionRef("parent", 1, ("review",), "attempt", name, "turn", "session")
    grant = Delegation("batch", 0, "selection", name, ("read_entries",), result_ref="evidence" if completed else "")
    return ExecutionDispatch(
        name,
        execution,
        "job-" + name,
        "private-" + name,
        status="completed" if completed else "running",
        last_sequence=7 if completed else -1,
        delegation=grant,
    )


def _route(checks, text, action, *, excerpt=None, paused=(), parent_action=None):
    parent = UserRequest("parent", "session", "复核台词", (RequestItem("review", "检查"),), dispatches=checks)
    batch = RoutingBatch("batch", "session", (RoutingSource("source", text),))
    start = text.index(excerpt) if excerpt else 0
    directive = {
        "message_id": "source",
        "local_id": "control",
        "span": [start, start + len(excerpt or text)],
        "target_id": parent.request_id,
        "expected_revision": parent.revision,
        "action": parent_action or "RESUME",
    }
    if not parent_action:
        directive["investigation"] = {"run_id": checks[0].run_id, "version": checks[0].last_sequence, "action": action}
    proposal = parse_proposal({"protocol_version": 1, "directives": [directive]})
    result = apply_proposal((parent,), batch, proposal, agent_controls={d.run_id: {"paused": True} for d in paused})
    if result.batch.receipts[0].status == "clarified":
        assert result.requests == (parent,)
        (reply,) = direct_replies(result.batch.to_dict())
        assert "private-" not in reply["content"]
    return result.batch.receipts[0]


@pytest.mark.parametrize(
    "text",
    [
        "不再检查术语",
        "不能重查术语",
        "不重查术语",
        "我没有让你重查术语",
        "只显示你重查术语的依据。",
        "重查术语了吗",
        "如果重查术语会怎样",
        "请解释“重查术语”",
        "我想查看重查术语的证据",
    ],
)
def test_non_authorizing_language_cannot_be_reduced_to_a_recheck(text):
    checks = (_check(completed=True),)
    assert _route(checks, text, "recheck").status == "clarified"
    if "重查术语" in text:
        assert _route(checks, text, "recheck", excerpt="重查术语").status == "clarified"


@pytest.mark.parametrize("text", ["他说“先等等，重查术语，然后回复”", '他打字说"先等等，重查术语，然后回复"'])
def test_a_complete_clause_inside_a_quotation_is_still_only_a_quote(text):
    receipt = _route((_check(completed=True),), text, "recheck", excerpt="重查术语")
    assert receipt.status == "clarified"


@pytest.mark.parametrize(
    "text",
    [
        "只发给术语检查：大人是敬称",
        "这段背景不要给语气检查",
        "谢谢",
        "改为检查整个工程",
        "只发给术语检查：语气要正式些",
        "语气检查的依据是什么？",
    ],
)
def test_a_single_live_check_does_not_authorize_unrelated_material(text):
    checks = (_check("语气检查"),)
    assert _route(checks, text, "supplement").status == "clarified"
    if "：" in text:
        assert _route(checks, text, "supplement", excerpt=text.split("：")[1]).status == "clarified"


def test_context_without_a_named_destination_is_only_delivered_to_one_candidate():
    tone = _check("语气检查")
    text = "这段里的“大人”是对领主的敬称。"
    assert _route((tone,), text, "supplement").status == "applied"
    assert _route((tone, _check()), text, "supplement").status == "clarified"


@pytest.mark.parametrize(
    ("text", "action"), [("不停止术语", "cancel"), ("不继续术语", "resume"), ("不要暂停术语", "pause")]
)
def test_negated_child_control_never_becomes_a_parent_operation(text, action):
    check = _check()
    paused = (check,) if action == "resume" else ()
    assert _route((check,), text, action, paused=paused).status == "clarified"
    assert _route((check,), text, action, parent_action=action.upper()).status == "clarified"


def test_ambiguous_continue_names_only_the_two_possible_actions():
    tone = _check("语气检查")
    terms = _check(completed=True)
    receipt = _route((tone, terms), "继续", "resume", paused=(tone,))
    assert receipt.status == "clarified"
    assert "语气" in receipt.diagnostic and "术语" in receipt.diagnostic
    assert _route((tone, terms), "继续语气检查", "resume", paused=(tone,)).status == "applied"


def test_named_stop_cannot_be_widened_to_a_parent_cancel():
    checks = (_check(), _check("语气检查"))
    assert _route(checks, "停掉术语检查", "cancel", parent_action="CANCEL").status == "clarified"
    assert _route(checks, "暂停术语检查", "pause").status == "applied"


def test_late_context_identifies_the_finished_destination_and_never_switches_to_a_live_sibling():
    checks = (_check(completed=True), _check("语气检查"))
    receipt = _route(checks, "术语补充：大人是敬称", "supplement")
    assert receipt.status == "clarified"
    assert "术语检查" in receipt.diagnostic and "没有收到" in receipt.diagnostic


def test_two_conflicting_controls_in_one_batch_cannot_overwrite_the_same_pending_signal():
    check = _check()
    parent = UserRequest("parent", "session", "复核台词", (RequestItem("review", "检查"),), dispatches=(check,))
    sources = (RoutingSource("one", "暂停术语检查"), RoutingSource("two", "停止术语检查"))
    batch = RoutingBatch("batch", "session", sources)
    directives = [
        {
            "message_id": source.message_id,
            "local_id": source.message_id,
            "span": [0, len(source.text)],
            "target_id": parent.request_id,
            "expected_revision": parent.revision,
            "action": "RESUME",
            "investigation": {"run_id": check.run_id, "version": check.last_sequence, "action": action},
        }
        for source, action in zip(sources, ("pause", "cancel"))
    ]
    proposal = parse_proposal({"protocol_version": 1, "directives": directives})
    result = apply_proposal((parent,), batch, proposal)
    assert result.requests == (parent,)
    assert [r.status for r in result.batch.receipts] == ["clarified", "clarified"]
