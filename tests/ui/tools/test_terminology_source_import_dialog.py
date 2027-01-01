from __future__ import annotations

from datetime import UTC, datetime
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel
import pytest

from transbridge.application.terminology.effective import EffectiveSnapshotStatus, EffectiveTerminologySnapshot
from transbridge.application.terminology.models import DecisionStatus, TermDecision, TermScope
from transbridge.application.terminology_profiles import (
    InMemoryTerminologyProfileRepository,
    TerminologyProfileImportPolicy,
    TerminologyProfileImportService,
    TerminologyProfileService,
    TerminologySourceEntry,
    TerminologySourceSnapshot,
)
from transbridge.application.terminology_profiles.existing_import import preview_existing_import
from transbridge.application.terminology_profiles.import_preview import ImportPreviewOutcome, ImportPreviewRow
from transbridge.ui.tools.terminology_profiles import TerminologyImportPolicyDialog, TerminologySourceImportDialog
from transbridge.ui.tools.terminology_profiles.import_preview_model import ImportPreviewTableModel

_APP = QApplication.instance() or QApplication([])


def test_ambiguous_import_explains_the_applicable_range_and_keeps_plugin_names():
    row = ImportPreviewRow(
        "key",
        "Sword",
        "剑",
        "剑",
        "project",
        None,
        ImportPreviewOutcome.SCOPE_AMBIGUOUS,
        base_scopes=("project", "plugin:Other.esp"),
    )
    model = ImportPreviewTableModel((row,))
    index = model.index(0, 4)
    assert "适用范围不明确" in index.data()
    assert "Other.esp" in index.data(Qt.ItemDataRole.ToolTipRole)


def test_import_destination_and_new_profile_name_are_explicit_and_editable():
    from PyQt6.QtWidgets import QDialogButtonBox

    selection = SimpleNamespace(
        label="术语文件", default_name="文件名", request=SimpleNamespace(file_path="terms.json")
    )
    target = SimpleNamespace(profile_id="existing", name="我的空方案")
    dialog = TerminologyImportPolicyDialog(selection, target=target)
    assert dialog.target_profile_id == "existing"
    assert "我的空方案" in dialog.target_combo.currentText()
    assert not dialog.name_edit.isEnabled()
    dialog.target_combo.setCurrentIndex(1)
    assert dialog.target_profile_id is None
    assert dialog.name_edit.isEnabled()
    dialog.name_edit.setText("自定义名称")
    assert dialog.profile_name == "自定义名称"
    buttons = dialog.findChild(QDialogButtonBox)
    assert buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
    dialog.name_edit.clear()
    assert not buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
    dialog.close()


@pytest.mark.parametrize("policy", tuple(TerminologyProfileImportPolicy))
def test_import_dialog_explains_full_import_and_freezes_policy(policy) -> None:
    profile_service = TerminologyProfileService(
        InMemoryTerminologyProfileRepository(),
        now=lambda: datetime(2026, 9, 6, tzinfo=UTC),
    )
    decision = TermDecision(
        "term-1",
        "project-1",
        "variant-1",
        "Whiterun",
        "whiterun",
        "雪漫城",
        TermScope.project(),
        DecisionStatus.ADOPTED,
    )
    base = EffectiveTerminologySnapshot(
        "project-1",
        "variant-1",
        EffectiveSnapshotStatus.READY,
        version_id="base-v1",
        content_digest="a" * 64,
        decisions=(decision,),
    )
    source = TerminologySourceSnapshot.capture(
        "json",
        "本地 JSON · terms.json",
        (TerminologySourceEntry("Whiterun", "白漫城"), TerminologySourceEntry("Riverwood", "河木镇")),
    )
    preview = TerminologyProfileImportService(profile_service).preview(
        "project-1", "variant-1", base, source, policy=policy
    )

    dialog = TerminologySourceImportDialog(preview, "社区方案")

    assert dialog.table.parentWidget().objectName() == "tbTableSurface"
    assert dialog.row_details.property("tbReadOnlyField") is True
    assert dialog.create_button.property("tbSemanticState") == "primary"
    assert dialog.profile_name == "社区方案"
    assert not dialog.select_after_create
    assert "导入结果将写入新方案，搜索和筛选不会改变导入范围。" in [
        label.text() for label in dialog.findChildren(QLabel)
    ]
    assert "新增 1 条术语" in dialog.summary_label.text()
    overwrite_count = 1 if policy is TerminologyProfileImportPolicy.USE_IMPORTED else 0
    assert f"覆盖已有译名 {overwrite_count} 条" in dialog.summary_label.text()
    rows = {dialog.table.model().index(row, 0).data(): row for row in range(2)}
    expected = "白漫城" if policy is TerminologyProfileImportPolicy.USE_IMPORTED else "雪漫城"
    assert dialog.table.model().index(rows["Whiterun"], 2).data() == expected
    assert dialog.table.model().index(rows["Riverwood"], 2).data() == "河木镇"
    assert dialog.table.model().index(rows["Riverwood"], 4).data() == "新增方案术语"
    assert not dialog.table.model().flags(dialog.table.model().index(0, 2)) & Qt.ItemFlag.ItemIsEditable
    policy_label = "保留已有译名" if policy is TerminologyProfileImportPolicy.KEEP_EXISTING else "采用导入译名"
    assert any(
        label.accessibleName() == "本次导入的批量处理方式" and label.text() == policy_label
        for label in dialog.findChildren(QLabel)
    )
    assert dialog.table.model().rowCount() == 2
    dialog.close()
    adoption = TerminologySourceImportDialog(preview, "社区术语", select_after_create=True)
    assert adoption.select_after_create
    assert adoption.create_button.text() == "创建并选用"
    adoption.select_check.setChecked(False)
    assert not adoption.select_after_create
    assert adoption.create_button.text() == "创建译名方案"
    adoption.close()
    target = profile_service.create("project-1", "已有方案")
    merged = preview_existing_import(
        profile_service, "project-1", "variant-1", base, source, target.profile_id, policy=policy
    )
    merge_dialog = TerminologySourceImportDialog(merged, target.name)
    assert merge_dialog.windowTitle() == "导入到方案：已有方案"
    assert "按所选规则合并到当前方案并保存新版本，搜索和筛选不会改变导入范围。" in [
        label.text() for label in merge_dialog.findChildren(QLabel)
    ]
    merge_dialog.close()
    _APP.processEvents()


def test_policy_dialog_selects_only_two_batch_policies_for_the_chosen_file():
    dialog = TerminologyImportPolicyDialog(
        SimpleNamespace(request=SimpleNamespace(file_path="D:/chosen/terms.csv"), label="terms.csv")
    )
    assert dialog.source_edit.text() == "terms.csv"
    assert dialog.source_edit.toolTip() == "D:/chosen/terms.csv"
    assert dialog.source_edit.isReadOnly()
    assert "来源内重复词条：保留时取首条，采用时取末条。" in [label.text() for label in dialog.findChildren(QLabel)]
    assert dialog.policy_combo.count() == 2
    assert dialog.policy_combo.currentText() == "保留已有译名"
    assert dialog.policy is TerminologyProfileImportPolicy.KEEP_EXISTING
    dialog.policy_combo.setCurrentIndex(1)
    assert dialog.policy_combo.currentText() == "采用导入译名"
    assert dialog.policy is TerminologyProfileImportPolicy.USE_IMPORTED
    dialog.close()
