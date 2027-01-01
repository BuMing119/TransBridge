from types import SimpleNamespace
import zipfile

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QPushButton
import pytest

from tests.persistence.task_store.test_fomod_results import sample_report
from tests.ui import test_desktop_task_navigation
from tests.ui.test_desktop_task_navigation import _panel, _record, _until
from transbridge.application.fomod.review import ReviewOptions
from transbridge.application.fomod.runtime import FomodTaskDraft
from transbridge.application.tasks import OwnerRef
from transbridge.fileops import FilterRules
from transbridge.persistence.task_store import TaskStore
from transbridge.ui.operations.plan_view import OperationKind
from transbridge.ui.tools.fomod.history_picker import HistoryPicker
from transbridge.ui.worker_registry import get_api_worker_registry

qapp = test_desktop_task_navigation.qapp
history_desktop = test_desktop_task_navigation.desktop


@pytest.mark.usefixtures("qapp")
def test_picker_reuses_verified_bilingual_rows_only(tmp_path):
    store = TaskStore(tmp_path).fomod()
    store.save(OwnerRef("user", "gui"), sample_report(), new_archive="data.zip")
    defaults = SimpleNamespace(load=lambda: SimpleNamespace(source_language="english"))
    picker = HistoryPicker(store, defaults, "zh_CN")
    picker.show()
    try:
        _until(lambda: picker._list.topLevelItemCount() == 1)
        picker._list.setCurrentItem(picker._list.topLevelItem(0))
        assert picker._use.isEnabled()
        picker._use.click()
        _until(lambda: picker.selected is not None)
        assert picker.selected == sample_report().review.rows[:2]
    finally:
        picker.close()
        picker.deleteLater()
        _until(lambda: not get_api_worker_registry().busy)


def test_stored_result_without_live_receipt_opens_from_desktop(history_desktop):
    desktop = history_desktop
    ref, _ = _record(desktop, kind="operation.fomod", failed=False)
    store = desktop.runtime.use_cases.resolve("task_store")
    owner = OwnerRef("gui-owner", "gui.operation-plan", "project-one", "variant-one")
    store.fomod().save(owner, sample_report(ref.run_id), new_archive="Data.zip")
    desktop.identity[0] = None
    desktop.host.context.collection = None
    panel = _panel(desktop, ref.run_id)
    assert panel._open_result.isEnabled()
    panel._open_result.click()
    dialog = desktop.composition._task_navigation._dialogs[-1]
    _until(lambda: dialog.results.isVisible())
    assert "Data.zip" in dialog.windowTitle()
    assert "private" not in dialog.results.title.full_text
    assert dialog.results.bar.value() == 6
    assert not dialog.results.open_directory.isVisible()
    assert any("查看译文" in button.text() for button in dialog.findChildren(QPushButton))
    visible = []

    def inspect_rows():
        rows = QApplication.activeModalWidget()
        visible.append((rows.filter.currentData(), rows.model.rowCount(), rows.continue_button.isVisible()))
        rows.reject()

    QTimer.singleShot(0, inspect_rows)
    dialog.results.filter_requested.emit("old")
    assert visible == [("old", 2, False)]
    assert len(desktop.runtime.tasks.list(desktop.actor)) == 1


def test_real_desktop_analysis_saves_local_history_without_output(history_desktop, tmp_path):
    desktop = history_desktop
    source = tmp_path / "Original.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", "<config><moduleName>Steel</moduleName></config>")
    feature = desktop.facade._features[OperationKind.FOMOD]
    request = FomodTaskDraft(
        str(source),
        "",
        "zh_CN",
        "cfg",
        workspace_root=str(tmp_path / "work"),
        ai_enabled=False,
        options=ReviewOptions(analyze_only=True),
    )
    draft = feature.create_draft(desktop.host.context, False, {"draft": request, "rules": FilterRules()})
    checked = feature.mapper.preflight(draft)
    tasks = desktop.runtime.tasks
    owner = OwnerRef("gui-owner", "gui.operation-plan")
    ref = feature.submit(draft, checked, owner, tasks)
    _until(lambda: tasks.get(ref, owner).is_terminal)
    history = desktop.runtime.use_cases.resolve("task_store").fomod().load(owner, ref.run_id)
    assert history.summary.status == "analysis"
    assert history.output_archive == ""
    assert [row.original for row in history.report.rows] == ["Steel"]
