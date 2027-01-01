"""A local review binds approval to the exact edits the reader disclosed."""

from dataclasses import replace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
import pytest

from tests.conftest import make_entry
from transbridge.application.workbench_api.proposals import build_proposals, review_proposals
from transbridge.sdk.protocol import MAX_CHANGES, WorkbenchError
from transbridge.ui.workbench.external_control.edit_review import EditReview

_APP = QApplication.instance() or QApplication([])


def _batch(count=3):
    before = {f"r{i}": make_entry(f"k{i}", "原文", f"旧译{i}", 1).snapshot() for i in range(count)}
    changes = [{"ref": ref, "translation": f"  译文{ref}  "} for ref in before]
    return build_proposals(before, changes), {row.entry_key: row for row in before.values()}


def _dialog(own_window, items, events):
    dialog = own_window(
        EditReview(
            items,
            approve=events.append,
            reject=lambda: events.append("rejected"),
            cancel=lambda: events.append("cancelled"),
            locate=events.append,
            refresh=lambda: events.append("refresh"),
        )
    )
    dialog.show()
    _APP.processEvents()
    return dialog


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


def test_only_verified_subset_can_be_confirmed_and_visibility_does_not_change_targets(own_window):
    proposals, current = _batch(30)
    first, second = proposals[:2]
    current[first.key] = replace(first.before, translation="用户改译")
    current[second.key] = replace(second.before, revision=second.before.revision.next())
    events = []
    dialog = _dialog(own_window, review_proposals(proposals, current), events)
    assert not dialog.isModal() and "2 条冲突" in dialog.summary.text()
    assert "用户改译" in dialog.full_text.toPlainText()
    assert "旧译0" in dialog.full_text.toPlainText()
    assert "译文r0" in dialog.full_text.toPlainText()
    assert not dialog.model.setData(dialog.model.index(0, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    dialog.table.selectRow(29)
    dialog.locate_button.click()
    assert events == [proposals[-1].key]
    dialog.apply_button.click()
    dialog.apply_button.click()
    assert events == [proposals[-1].key, proposals[2:]]
    dialog.finish_review()
    assert not dialog.isVisible() and len(events) == 2
    assert current[first.key].translation == "用户改译"


def test_identical_display_keys_are_separate_targets_and_revocation_ends_review(own_window):
    rows = {
        ref: replace(make_entry("same", original=text), requires_original_match=True).snapshot()
        for ref, text in (("x", "第一句"), ("y", "第二句"))
    }
    proposals = build_proposals(rows, [{"ref": ref, "translation": "相同译文"} for ref in rows])
    assert proposals[0].key != proposals[1].key
    items = review_proposals(proposals, {row.entry_key: row for row in rows.values()})
    events = []
    dialog = _dialog(own_window, items, events)
    dialog.table.setCurrentIndex(dialog.model.index(0, 0))
    QTest.keyClick(dialog.table, Qt.Key.Key_Space)
    assert dialog.model.checked() == proposals[1:]
    dialog.table.selectRow(1)
    dialog.locate_button.click()
    assert events == [rows["y"].entry_key]
    dialog.finish_review()
    dialog.update_items(items)
    dialog.apply_button.click()
    dialog.locate_button.click()
    dialog.reject_button.click()
    assert events == [rows["y"].entry_key]


def test_refresh_does_not_recheck_deselected_or_changed_values(own_window):
    proposals, current = _batch()
    events = []
    dialog = _dialog(own_window, review_proposals(proposals, current), events)
    dialog.table.setCurrentIndex(dialog.model.index(1, 0))
    QTest.keyClick(dialog.table, Qt.Key.Key_Space)
    assert dialog.model.checked() == (proposals[0], proposals[2])
    dialog.refresh_button.click()
    assert not dialog.isEnabled() and events == ["refresh"]
    dialog.update_items(review_proposals(proposals, current, editing={proposals[0].key}))
    assert dialog.model.checked() == (proposals[2],)
    assert dialog.table.currentIndex().row() == 1
    dialog.apply_button.click()
    assert events[-1] == (proposals[2],)
    dialog.show_error("词条已变化，请重新核对。")
    assert dialog.apply_button.isEnabled() and "重新核对" in dialog.notice.text()
    dialog.toggle_button.click()
    assert dialog.model.checked() == proposals[1:]
    dialog.toggle_button.click()
    assert not dialog.apply_button.isEnabled()
    dialog.cancel_button.click()
    assert events[-1] == "cancelled"


def test_missing_draft_and_authority_conflicts_cannot_be_approved(own_window):
    proposals, current = _batch()
    del current[proposals[0].key]
    rows = review_proposals(proposals, current, editing={proposals[1].key}, conflicts={proposals[2].key})
    assert len({item.conflict for item in rows}) == 3
    events = []
    dialog = _dialog(own_window, rows, events)
    assert not dialog.apply_button.isEnabled() and not dialog.toggle_button.isEnabled()
    dialog.reject_button.click()
    assert events == ["rejected"]


def test_review_shows_untrusted_text_literally_and_escape_cancels(own_window):
    row = make_entry("a", "问候 <b>token</b>").snapshot()
    long_text = "<i>新译</i>" + "长句" * 1000 + " 末尾"
    proposals = build_proposals(
        {"x": row}, [{"ref": "x", "translation": long_text, "reason": "<a href='test'>说明</a>"}]
    )
    events = []
    dialog = _dialog(own_window, review_proposals(proposals, {row.entry_key: row}), events)
    dialog.resize(520, 450)
    _APP.processEvents()
    assert dialog.width() == 520 and dialog.table.horizontalScrollBar().maximum() > 0
    assert dialog.full_text.isReadOnly()
    raw = dialog.full_text.toPlainText()
    assert long_text in raw and "<a href='test'>说明</a>" in raw
    assert "未翻译 → 未翻译 → 已翻译" in raw
    QTest.keyClick(dialog.table, Qt.Key.Key_Escape)
    assert events == ["cancelled"]
