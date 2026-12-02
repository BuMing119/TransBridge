from __future__ import annotations

from itertools import cycle
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QInputDialog, QLabel

from tests.ui.workbench.terminology_async_support import wait_until
from transbridge.application.terminology_profiles import (
    InMemoryTerminologyProfileRepository,
    ProfileEntryOverride,
    ProfileOccurrenceBinding,
    ProfileTermMapping,
    TerminologyProfileContent,
    TerminologyProfileService,
)
from transbridge.ui.tools.terminology_profiles import TerminologyProfileManagerDialog

_APP = QApplication.instance() or QApplication([])


def _service() -> tuple[TerminologyProfileService, str, TerminologyProfileContent]:
    identifiers = cycle(("profile-a", "profile-b", "profile-c"))
    service = TerminologyProfileService(
        InMemoryTerminologyProfileRepository(),
        new_id=lambda: next(identifiers),
    )
    profile = service.create("project-a", "官中")
    mapping = ProfileTermMapping("Dragon", "巨龙", "龙")
    content = TerminologyProfileContent(
        mappings=(mapping,),
        overrides=(ProfileEntryOverride("entry-a", "条目特例"),),
        bindings=(ProfileOccurrenceBinding("entry-a", mapping.term_key, 0, 1, "龙"),),
    )
    service.save_draft(profile.profile_id, content, expected_revision=0)
    return service, profile.profile_id, content


def test_manager_saves_mapping_without_dropping_overrides_or_bindings_and_publishes(monkeypatch) -> None:
    monkeypatch.setattr(
        "transbridge.ui.tools.terminology_profiles.manager_workflows.confirm_publication", lambda *_args: True
    )
    service, profile_id, original = _service()
    dialog = TerminologyProfileManagerDialog(service, "project-a")
    model = dialog.mapping_table.model()
    assert model.setData(model.index(0, 2), "神龙")

    dialog._save_draft()
    profile = next(item for item in service.list_profiles("project-a") if item.profile_id == profile_id)
    assert profile.draft.mappings[0].translation == "神龙"
    assert profile.draft.overrides == original.overrides
    assert profile.draft.bindings == original.bindings

    assert model.setData(model.index(0, 2), "远古巨龙")
    dialog._publish()
    wait_until(lambda: not dialog._workflows.active)
    service.select("project-a", "variant-a", profile_id)
    published = service.selected_revision("project-a", "variant-a")
    assert published is not None
    assert published.content.mappings[0].translation == "远古巨龙"
    assert published.content.overrides == original.overrides
    assert published.content.bindings == original.bindings
    profile = next(item for item in service.list_profiles("project-a") if item.profile_id == profile_id)
    assert profile.latest_published_revision == 1
    assert dialog.windowTitle() == "管理译名方案"
    assert "可选择" in dialog.profile_combo.currentText()
    assert "r1" not in dialog.profile_combo.currentText()
    assert dialog.save_button.text() == "保存修改"
    assert dialog.publish_button.text() == "预览并发布…"
    assert [model.headerData(index, Qt.Orientation.Horizontal) for index in range(3)] == [
        "原文术语",
        "当前译文中的叫法",
        "方案译名",
    ]
    dialog.close()
    _APP.processEvents()


def test_manager_create_copy_rename_and_archive(monkeypatch) -> None:
    monkeypatch.setattr("transbridge.ui.tools.terminology_profiles.manager_dialog.confirm_archive", lambda *_args: True)
    service, profile_id, _content = _service()
    dialog = TerminologyProfileManagerDialog(service, "project-a")
    answers = iter((("社区版", True), ("社区版副本", True), ("社区修订版", True)))
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: next(answers))

    dialog._create_profile()
    created = next(item for item in service.list_profiles("project-a") if item.name == "社区版")
    assert created.latest_published_revision is None

    dialog._copy_profile()
    copied = next(item for item in service.list_profiles("project-a") if item.name == "社区版副本")
    assert copied.draft == created.draft

    dialog._rename_profile()
    assert any(item.name == "社区修订版" for item in service.list_profiles("project-a"))
    dialog._archive_profile()
    remaining = service.list_profiles("project-a")
    assert all(item.name != "社区修订版" for item in remaining)
    assert any(item.profile_id == profile_id for item in remaining)
    dialog.close()
    _APP.processEvents()


def test_manager_explains_published_draft_and_archived_profile_states() -> None:
    service, profile_id, _content = _service()
    dialog = TerminologyProfileManagerDialog(service, "project-a")
    try:
        assert "保存草稿后，需发布才可预览或关联新修订。" in [label.text() for label in dialog.findChildren(QLabel)]
        assert dialog.status_label.text() == "尚未发布。"
        service.publish(profile_id, expected_draft_revision=dialog.current_profile.draft_revision)
        dialog._reload_profiles()
        assert dialog.status_label.text() == "当前修改已发布；保存为翻译版本后才会关联。"
        service.save_draft(
            profile_id, TerminologyProfileContent(), expected_revision=dialog.current_profile.draft_revision
        )
        dialog._reload_profiles()
        assert dialog.status_label.text() == "有未发布的修改；现有翻译版本保持各自已关联的修订。"
        service.archive(profile_id)
        dialog.show_archived.setChecked(True)
        assert (
            dialog.status_label.text() == "此方案已删除，可恢复。现有翻译版本保留原关联修订；恢复后可继续编辑和预览。"
        )
    finally:
        dialog.close()
