"""Editing rules and stale-row detection apply to every script batch."""

from dataclasses import replace

import pytest

from tests.conftest import make_entry
from transbridge.application.workbench_api.proposals import build_proposals, review_proposals
from transbridge.sdk.protocol import MAX_CHANGES, WorkbenchError


def _batch(count=3):
    before = {f"r{i}": make_entry(f"k{i}", "原文", f"旧译{i}", 1).snapshot() for i in range(count)}
    changes = [{"ref": ref, "translation": f"  译文{ref}  "} for ref in before]
    return build_proposals(before, changes), {row.entry_key: row for row in before.values()}


def test_proposals_use_workbench_rules_and_only_changed_rows():
    rows = {
        "new": make_entry("a").snapshot(),
        "clear": make_entry("b", translation="旧译", stage=5).snapshot(),
        "stage": make_entry("c", translation="  原值  ", stage=1).snapshot(),
        "both": make_entry("d").snapshot(),
        "same": make_entry("e", translation="旧译", stage=1).snapshot(),
    }
    proposals = build_proposals(
        rows,
        [
            {"ref": "new", "translation": "  新 token  "},
            {"ref": "clear", "translation": " （无译文） "},
            {"ref": "stage", "stage": 5},
            {"ref": "both", "translation": "  指定阶段  ", "stage": 2},
            {"ref": "same", "translation": " 旧译 "},
        ],
    )
    assert [(item.ref, item.after.translation, item.after.stage) for item in proposals] == [
        ("new", "新 token", 1),
        ("clear", "", 5),
        ("stage", "  原值  ", 5),
        ("both", "指定阶段", 2),
    ]
    assert build_proposals(rows, [{"ref": "same", "stage": 1}]) == ()
    assert all(
        item.before == rows[item.ref] and item.after.revision == item.before.revision.next() for item in proposals
    )


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"ref": "unknown", "stage": 1}, "SCOPE_DENIED"),
        ({"ref": "x", "translation": "duplicate"}, "DUPLICATE_TARGET"),
        ({"ref": "alias", "stage": 2}, "DUPLICATE_TARGET"),
        ({"ref": "y", "translation": None}, "INVALID_PARAMS"),
        ({"ref": "y", "translation": "ok", "original": "other"}, "INVALID_PARAMS"),
        ({"ref": "y", "stage": True}, "INVALID_PARAMS"),
        ({"ref": "y", "stage": 4}, "INVALID_STAGE"),
        ({"ref": "y", "reason": "missing value"}, "INVALID_PARAMS"),
    ],
)
def test_invalid_batch_including_alias_of_unchanged_target_is_rejected(change, code):
    row = make_entry("a").snapshot()
    with pytest.raises(WorkbenchError) as error:
        build_proposals({"x": row, "alias": row, "y": make_entry("b").snapshot()}, [{"ref": "x", "stage": 0}, change])
    assert error.value.code == code


def test_limit_precedes_read_or_conflict_disclosure():
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        build_proposals({}, [{"ref": str(i), "stage": 1} for i in range(MAX_CHANGES + 1)])


def test_changed_translation_or_revision_conflicts_even_if_only_two_of_thirty_rows_drift():
    proposals, current = _batch(30)
    first, second = proposals[:2]
    current[first.key] = replace(first.before, translation="用户改译")
    current[second.key] = replace(second.before, revision=second.before.revision.next())
    items = review_proposals(proposals, current)
    assert [item.proposal for item in items if item.conflict] == [first, second]
    assert items[0].current.translation == "用户改译"
    assert first.before.translation == "旧译0"


def test_identical_display_keys_are_separate_targets():
    rows = {
        ref: replace(make_entry("same", original=text), requires_original_match=True).snapshot()
        for ref, text in (("x", "第一句"), ("y", "第二句"))
    }
    proposals = build_proposals(rows, [{"ref": ref, "translation": "相同译文"} for ref in rows])
    assert proposals[0].key != proposals[1].key
    items = review_proposals(proposals, {row.entry_key: row for row in rows.values()})
    assert [item.current for item in items if not item.conflict] == list(rows.values())


def test_missing_draft_and_authority_conflicts_are_distinct():
    proposals, current = _batch()
    del current[proposals[0].key]
    rows = review_proposals(proposals, current, editing={proposals[1].key}, conflicts={proposals[2].key})
    assert all(item.conflict for item in rows)
    assert len({item.conflict for item in rows}) == 3


def test_script_text_and_reason_remain_literal():
    row = make_entry("a", "问候 <b>token</b>").snapshot()
    long_text = "<i>新译</i>" + "长句" * 1000 + " 末尾"
    reason = "<a href='test'>说明</a>"
    (proposal,) = build_proposals({"x": row}, [{"ref": "x", "translation": long_text, "reason": reason}])
    assert proposal.after.translation == long_text and proposal.reason == reason
