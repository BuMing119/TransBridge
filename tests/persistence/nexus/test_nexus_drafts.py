# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Portable permissions and prior confirmation never enter local editing drafts."""

from dataclasses import replace
import sqlite3
from zipfile import ZipFile

import pytest

from transbridge.application.nexus.contracts import ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.drafts import DraftTarget, ReleaseDraft, ReleasePreset
from transbridge.application.nexus.release_plan import (
    ReleaseMetadata,
    ReleasePlan,
    ReleaseScope,
    confirm,
    inspect_archive,
)
from transbridge.persistence.nexus.drafts import DraftStore


def test_restart_isolation_moved_or_replaced_artifact_and_live_defaults(tmp_path):
    db = tmp_path / "drafts.sqlite3"
    path = tmp_path / "成品.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("Chinese.esp", b"sample")
    account = NexusAccount(1, "Alice")
    selection = Selection(ModPage(2, "30", "中文", can_publish=True, description="existing"))
    scope = ReleaseScope(1, "project", 1, "cn", "alternate", ("b", "a"))
    target = DraftTarget.capture(account, selection, scope)
    fields = ReleaseMetadata("Chinese", "1.0", sync_version=True, changelog="译文", page_description="new")
    plan = confirm(ReleasePlan(account, selection, inspect_archive(path), fields, scope), accepted=True)
    DraftStore(db).save(target, ReleaseDraft.capture(plan))
    reopened = DraftStore(db)
    draft = reopened.load(DraftTarget.capture(account, selection, replace(scope, generation=4, source_ids=("a", "b"))))
    assert draft == ReleaseDraft.capture(plan)
    draft.check_archive()
    restored = draft.restore(ReleaseMetadata("", ""))
    assert restored == replace(fields, sync_version=False, page_description=None)
    restart = replace(target, source_ids=(), scheme_id=None)
    assert reopened.load(restart, without_receipt=True) == draft
    assert reopened.load(replace(restart, project_id="other"), without_receipt=True) is None
    reopened.save(replace(target, scheme_id="different"), replace(draft, description="另一个方案"))
    with pytest.raises(NexusError, match="多个方案"):
        reopened.load(restart, without_receipt=True)
    for changed in (
        replace(target, account_id=3),
        replace(target, mod_id="40"),
        replace(target, project_id="other"),
        replace(target, scheme_id="standard"),
        replace(target, file_id="new"),
    ):
        assert reopened.load(changed) is None
    with pytest.raises(NexusError, match="权限"):
        DraftTarget.capture(account, Selection(replace(selection.page, can_publish=False)), scope)
    assert b"confirmed_digest" not in db.read_bytes()
    assert b"can_publish" not in db.read_bytes()
    moved = path.rename(tmp_path / "moved.zip")
    with pytest.raises(NexusError, match="移动"):
        draft.check_archive()
    replace(draft, archive_path=str(moved)).check_archive()
    moved.write_bytes(b"X" * plan.archive.size)
    with pytest.raises(NexusError, match="变化"):
        replace(draft, archive_path=str(moved)).check_archive()


def test_preset_reuses_only_description_category_template_and_rejects_sensitive_or_unknown_fields(tmp_path):
    db = tmp_path / "drafts.sqlite3"
    store = DraftStore(db)
    assert store.load_preset() is None
    preset = ReleasePreset("optional", "说明", "[b]$name[/b]")
    store.save_preset(preset)
    current = ReleaseMetadata("Test", "1")
    assert DraftStore(db).load_preset().apply(current) == replace(current, category="optional", description="说明")
    for value in ("https://cdn.invalid/file?X-Amz-Signature=synthetic", "apikey=synthetic", "nxm://game?key=synthetic"):
        with pytest.raises(NexusError):
            store.save_preset(replace(preset, template=value))
    assert store.load_preset() == preset and b"synthetic" not in db.read_bytes()
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE release_drafts SET payload=?", ('{"confirmed":true}',))
    connection.close()
    with pytest.raises(NexusError, match="格式"):
        store.load_preset()
