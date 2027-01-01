"""词条键对齐迁移测试：键匹配继承 + 原文变化检测 + 键未命中。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.entry_mutations import update_entry
from transbridge.application.io.migration_target import MigrationTargetChanged
from transbridge.converter.translation_entry import STAGE_TRANSLATED, TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.migrator import migrate


def _mk(key, original, translation="", stage=0):
    return TranslationEntry(
        id=key,
        key=key,
        original=original,
        translation=translation,
        stage=stage,
        context="NPC_:FULL",
    )


def _col(*entries):
    c = TranslationEntryCollection()
    for e in entries:
        c.add(e)
    return c


def test_migrate_inherit_exact():
    """键命中且原文未变 → 继承译文。"""
    old = _col(_mk("K1", "Iron Armor", "铁甲", stage=1))
    new = _col(_mk("K1", "Iron Armor"))
    result = migrate(old, new)
    assert result.inherited == 1
    assert result.missed == 0
    assert result.needs_review == []
    # 新集合译文被填充
    assert list(new)[0].translation == "铁甲"


def test_migrate_original_changed():
    """键命中但原文变化 → 标记需复核，不套用。"""
    old = _col(_mk("K1", "Iron Armor", "铁甲", stage=1))
    new = _col(_mk("K1", "Iron Armor (Tempered)"))
    result = migrate(old, new)
    assert result.inherited == 0
    assert "K1" in result.needs_review
    # 新集合译文未被填充
    assert list(new)[0].translation == ""


def test_migrate_key_miss():
    """键未命中 → missed，保留待翻译。"""
    old = _col(_mk("K1", "Iron Armor", "铁甲", stage=1))
    new = _col(_mk("K2", "Steel Sword"))
    result = migrate(old, new)
    assert result.missed == 1
    assert result.inherited == 0


def test_migrate_empty_old():
    """旧集合为空 → 全部 missed。"""
    old = _col()
    new = _col(_mk("K1", "Iron Armor"))
    result = migrate(old, new)
    assert result.missed == 1


def test_migrate_normalize_whitespace():
    """原文规范化：换行/空白差异不算变化。"""
    old = _col(_mk("K1", "Hello\r\nWorld", "你好世界", stage=1))
    new = _col(_mk("K1", "Hello\nWorld"))
    result = migrate(old, new)
    assert result.inherited == 1


def test_migrate_replaces_only_changed_targets_in_one_batch(monkeypatch):
    old = _col(_mk("K1", "A", "甲", 1), _mk("K2", "B", "乙", 1), _mk("K3", "C", "丙", 1))
    first = replace(_mk("K1", "A"), revision=5, metadata=(("source", "new"),))
    second = _mk("K2", "B", "乙", 0)
    same = _mk("K3", "C", "丙", 1)
    new = _col(first, second, same)
    before = new.collection_revision
    batches = []
    publish = new.apply_import_translations

    def observe(states, *, expected_version):
        batches.append(tuple(states))
        return publish(states, expected_version=expected_version)

    monkeypatch.setattr(new, "apply_import_translations", observe)
    assert migrate(old, new).inherited == 3
    assert batches == [(first.identity, second.identity)]
    assert tuple(new) == (
        replace(first, translation="甲", stage=STAGE_TRANSLATED, revision=first.revision.next()),
        replace(second, stage=STAGE_TRANSLATED, revision=second.revision.next()),
        same,
    )
    assert first.translation == "" and second.stage == 0
    assert new.collection_revision == before.next().next()
    assert migrate(old, new).inherited == 3
    assert len(batches) == 1 and new.collection_revision == before.next().next()


def test_target_edit_during_matching_prevents_partial_migration():
    first, second = _mk("K1", "A"), _mk("K2", "B")

    class EditedDuringScan(TranslationEntryCollection):
        def __iter__(self):
            yield from super().__iter__()
            update_entry(self, second, translation="手工修改", stage=STAGE_TRANSLATED)

    old = _col(_mk("K1", "A", "甲", 1), _mk("K2", "B", "乙", 1))
    new = EditedDuringScan((first, second))
    before = new.collection_revision
    with pytest.raises(MigrationTargetChanged):
        migrate(old, new)
    assert new.get(first.identity) is first
    assert new.get(second.identity).translation == "手工修改"
    assert new.collection_revision == before.next()
