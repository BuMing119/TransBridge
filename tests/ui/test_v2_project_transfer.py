from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
)
import pytest

from tests.ui.fixtures.project_runtime import (
    project_window_dependencies,
    write_legacy_project_package,
    write_project_package,
)
from transbridge.application.contracts import Diagnostic, DomainError, ErrorCategory, OperationResult, RequestContext
from transbridge.application.projections import ProjectionSnapshot, ProjectionStore
from transbridge.application.projects import ProjectCatalogEntry, ProjectCatalogSnapshot, ProjectProvisioningRequest
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.bootstrap.runtime import UseCaseRegistry
from transbridge.persistence.project_store.format import UnsupportedProjectFormat
from transbridge.persistence.project_store.repository import ProjectStore
from transbridge.persistence.workspace import WorkspaceState
from transbridge.ui.context import AppContext
from transbridge.ui.coordinators.project_coordinator import ProjectCoordinator
from transbridge.ui.coordinators.project_transfer_coordinator import ProjectTransferCoordinator
from transbridge.ui.main_window import MainWindow
from transbridge.ui.project_package_dialogs import ImportedProjectDialog
from transbridge.ui.project_picker_dialog import ProjectPickerDialog
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.shell.start_center_projects import PROJECT_NAME_ROLE
from transbridge.ui.workbench.widget import WorkbenchWidget
from transbridge.ui.worker_registry import get_api_worker_registry


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def answer_import(dialog, button_text):
    button = next(button for button in dialog.findChildren(QPushButton) if button.text() == button_text)
    button.click()
    return dialog.result()


def host_for(root):
    services = build_persistence_v2_services(root, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now")
    host = QMainWindow()
    host.runtime_context = RequestContext("gui", run_id=uuid4().hex)
    host.project_commands = services.gui_project_commands
    host.context = AppContext(
        project_projection=services.project_projection,
        project_commands=host.project_commands,
        runtime_context=host.runtime_context,
    )
    host.app_runtime = SimpleNamespace(
        use_cases=UseCaseRegistry({
            "project_snapshots": services.project_snapshots,
            "project_archive": services.project_archive,
        })
    )
    host.messages = []
    host.show_message = lambda message, **_: host.messages.append(message)

    def start(fn, *, message, on_result=None, **_kwargs):
        result = fn()
        if on_result:
            on_result(result)
        return True

    host.start_foreground_task = start
    host.save_current_project_async = lambda *, on_finished: on_finished(
        host.project_commands.save(host.runtime_context).is_success
    )
    host.project_coordinator = SimpleNamespace(
        open_project_path=lambda path: services.current_project_opener.open_path(path, host.runtime_context)
    )
    return host, services


def test_manual_snapshot_write_failure_suggests_checking_storage(qapp, tmp_path, monkeypatch, caplog):
    host, _ = host_for(tmp_path)
    assert host.project_commands.create_project(ProjectProvisioningRequest("工程"), host.runtime_context).is_success
    qapp.processEvents()
    warnings = []
    failure = OperationResult.failed(DomainError(ErrorCategory.INTERNAL, "SNAPSHOT_SAVE_FAILED", "raw disk error"))
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: ("备份", True))
    monkeypatch.setattr(QMessageBox, "warning", lambda _host, _title, text: warnings.append(text))
    monkeypatch.setattr(host.project_commands, "save_snapshot", lambda *_args: failure)
    assert ProjectTransferCoordinator(host).save_snapshot()
    assert len(warnings) == 1
    assert all(term in warnings[0] for term in ("历史还原点列表", "写入权限", "可用空间"))
    assert "raw disk error" not in warnings[0] and "raw disk error" in caplog.text


def test_v2_ui_snapshots_and_archive_roundtrip_without_legacy_setters(qapp, tmp_path, monkeypatch):
    host, services = host_for(tmp_path / "first")
    assert host.project_commands.create_project(ProjectProvisioningRequest("UI工程"), host.runtime_context).is_success
    qapp.processEvents()
    assert host.context.uses_authoritative_projection
    assert host.project_commands.replace_labels({}, {"saved": {"name": "保存的标签"}}, host.runtime_context).is_success
    qapp.processEvents()
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: ("UI快照", True))
    monkeypatch.setattr(QInputDialog, "getItem", lambda _parent, _title, _label, items, *_args: (items[-1], True))
    monkeypatch.setattr(QMessageBox, "exec", lambda _box: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)
    coordinator = ProjectTransferCoordinator(host)
    coordinator.save_snapshot()
    assert len(services.project_snapshots.list(host.runtime_context)) == 1
    assert host.project_commands.replace_labels({}, {"changed": {"name": "后续标签"}}, host.runtime_context).is_success
    coordinator.load_snapshot()
    qapp.processEvents()
    restored = services.project_lifecycle.active.variant.snapshot().to_dto().envelope.data
    assert restored["label_library"] == {"saved": {"name": "保存的标签"}}
    assert host.context.dirty
    assert len(services.project_snapshots.list(host.runtime_context)) == 2
    target = tmp_path / "UI工程.transbridge"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda parent, *_args: (str(target), "") if parent is host else pytest.fail("wrong dialog parent"),
    )
    coordinator.export_transbridge()
    assert target.is_file() and not services.project_lifecycle.active.dirty

    other, imported = host_for(tmp_path / "second")
    monkeypatch.setattr(ImportedProjectDialog, "exec", lambda box: answer_import(box, "现在打开"))
    ProjectTransferCoordinator(other).import_transbridge(str(target))
    qapp.processEvents()
    assert other.context.active_project_id == host.context.active_project_id
    assert other.context.project_name == "UI工程"
    assert imported.project_lifecycle.active.variant.snapshot().to_dto().envelope.data == restored
    host.close()
    other.close()
    services.close()
    imported.close()


def test_project_bar_snapshot_actions_dispatch_real_shell_intents(qapp, monkeypatch):
    store = ProjectionStore(
        ProjectionSnapshot(
            "project:layout",
            0,
            0,
            {
                "project_id": "layout",
                "project_name": "测试工程",
                "variant_id": "default",
                "variants": [{"id": "default", "name": "默认"}],
            },
        )
    )
    context = AppContext(project_projection=store)
    widget = WorkbenchWidget(context)
    intents = []
    widget.intent_requested.connect(intents.append)

    def choose_snapshot_actions(menu, *_args):
        versions = next(action.menu() for action in menu.actions() if action.text() == "管理翻译版本")
        assert versions.isEnabled()
        snapshots = next(action.menu() for action in versions.actions() if action.text() == "管理快照")
        for action in snapshots.actions():
            action.trigger()

    monkeypatch.setattr(QMenu, "exec", choose_snapshot_actions)
    widget.project_bar._rename_btn.click()
    assert intents == [IntentId.PROJECT_SNAPSHOT_SAVE.value, IntentId.PROJECT_SNAPSHOT_LOAD.value]
    widget.close()
    context.close_projection()
    store.close()


@pytest.mark.parametrize("state", ["available", "diagnostic", "empty"])
def test_project_picker_hides_normal_status_and_displays_catalog_feedback(qapp, state):
    picker = ProjectPickerDialog(None, None, "")
    project = ProjectCatalogEntry("id", "本地工程", "project.sqlite3", active=False, available=True)
    picker.show()
    try:
        if state == "empty":
            picker._populate(ProjectCatalogSnapshot())
            assert "尚无本地工程。" in picker._status.text()
        else:
            diagnostics = (Diagnostic("CATALOG_PARTIAL", "private data path"),) if state == "diagnostic" else ()
            picker._populate(ProjectCatalogSnapshot((project,), diagnostics))
            assert picker.projects.count() == 1
            assert picker.projects.property("tbTaskList")
            assert picker.projects.item(0).toolTip() == f"{project.name}\n{project.path}"
            if diagnostics:
                assert "部分工程" in picker._status.text()
                assert diagnostics[0].message not in picker._status.text()
            else:
                assert picker._status.isHidden()
                assert picker._status.text() == ""
                picker._load_failed("OSError: private data path")
                assert "无法读取本地工程列表" in picker._status.text()
                assert "private data path" not in picker._status.text()
        assert picker._status.isVisible()
    finally:
        picker.close()


def test_unavailable_catalog_entry_keeps_the_name_but_hides_unreviewed_reasons(qapp):
    picker = ProjectPickerDialog(None, None, "")
    try:
        entry = ProjectCatalogEntry("id", "我的工程", "project.sqlite3", False, False, "private storage error")
        diagnostic = Diagnostic("PROJECT_CATALOG_RECORD_UNAVAILABLE", "private database detail")
        picker._populate(ProjectCatalogSnapshot((entry,), (diagnostic, diagnostic)))
        row = picker.projects.item(0)
        assert row.text() == "我的工程 · 暂时无法打开"
        assert "private" not in row.toolTip() and "private" not in picker._status.text()
        assert picker._status.text().count("部分工程无法读取") == 1
        picker.projects.setCurrentRow(0)
        assert not picker.open_button.isEnabled()
    finally:
        picker.close()


@pytest.mark.parametrize("has_catalog", [False, True])
def test_picker_load_failure_keeps_alternate_routes_without_exception_text(qapp, has_catalog, caplog):
    def unreadable():
        raise OSError("private catalog detail")

    catalog = SimpleNamespace(list_projects=unreadable) if has_catalog else None
    picker = ProjectPickerDialog(catalog, None, "")
    try:
        deadline = monotonic() + 5
        while get_api_worker_registry().busy and monotonic() < deadline:
            QTest.qWait(1)
        assert not get_api_worker_registry().busy
        message = picker._status.text()
        assert "无法读取本地工程列表" in message and "导入工程包" in message and "更多选项" in message
        assert "服务" not in message and "private catalog detail" not in message
        assert not picker.open_button.isEnabled()
        if has_catalog:
            assert "private catalog detail" in caplog.text
    finally:
        picker.close()


@pytest.mark.parametrize("from_picker", [False, True])
def test_import_chooser_installs_current_package_without_format_choice(qapp, tmp_path, monkeypatch, from_picker):
    package = write_project_package(tmp_path)
    before = package.read_bytes()
    host, services = host_for(tmp_path / "new")
    selections = []

    def select(*args):
        selections.append(args)
        return str(package), ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", select)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_args: pytest.fail("unexpected import format choice"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)

    def open_later(dialog):
        assert dialog.findChild(QLabel).text() == "GUI project 已加入本地工程。现在打开吗？"
        return answer_import(dialog, "稍后打开")

    monkeypatch.setattr(ImportedProjectDialog, "exec", open_later)
    try:
        host.project_transfer_coordinator = ProjectTransferCoordinator(host)
        if from_picker:
            host.current_project_opener = services.current_project_opener
            host.context.project_catalog = services.project_catalog
            ProjectCoordinator(host).open_project()
            picker = host.findChild(ProjectPickerDialog)
            assert picker is not None and picker.isVisible()
            deadline = monotonic() + 5
            while get_api_worker_registry().busy and monotonic() < deadline:
                QTest.qWait(1)
            assert "导入已有的 .transbridge 工程包" in picker.findChild(QLabel).text()
            button = next(b for b in picker.findChildren(QPushButton) if b.text() == "导入工程包…")
            assert button.isEnabled() and not picker.open_button.isEnabled()
            with monkeypatch.context() as cancelled:
                cancelled.setattr(QFileDialog, "getOpenFileName", lambda *_: ("", ""))
                button.click()
            assert picker.isVisible() and not services.project_catalog.list_projects().projects
            button.click()
        else:
            host.project_transfer_coordinator.import_transbridge()
        assert len(selections) == 1
        assert selections[0][-1] == "TransBridge 工程包 (*.transbridge)"
        assert "project.json" not in selections[0][1]
        assert services.project_lifecycle.active is None
        (entry,) = services.project_catalog.list_projects().projects
        project = ProjectStore(Path(entry.path)).summary()
        assert project.identity.value == entry.project_id
        assert project.name == entry.name == "GUI project"
        assert package.read_bytes() == before
        assert host.messages
    finally:
        host.close()
        services.close()


def test_legacy_package_refusal_preserves_active_project_and_original_bytes(qapp, tmp_path, monkeypatch):
    package = write_legacy_project_package(tmp_path)
    package_bytes = package.read_bytes()
    host, services = host_for(tmp_path / "target")
    try:
        created = host.project_commands.create_project(
            ProjectProvisioningRequest("Existing project"), host.runtime_context
        )
        assert created.is_success, created.diagnostics
        active = services.project_lifecycle.active
        catalog_before = services.project_catalog.list_projects()
        (existing,) = catalog_before.projects
        existing_path = Path(existing.path)
        existing_bytes = existing_path.read_bytes()
        paths_before = set((tmp_path / "target").rglob("*"))
        monkeypatch.setattr(QMessageBox, "question", lambda *_args: pytest.fail("unexpected import confirmation"))
        monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: pytest.fail("unexpected name prompt"))

        with pytest.raises(UnsupportedProjectFormat, match="不支持的项目格式"):
            services.project_archive.inspect_import(str(package), host.runtime_context)
        ProjectTransferCoordinator(host).import_transbridge(str(package))

        assert services.project_lifecycle.active is active
        assert services.project_catalog.list_projects() == catalog_before
        assert set((tmp_path / "target").rglob("*")) == paths_before
        assert existing_path.read_bytes() == existing_bytes
        assert package.read_bytes() == package_bytes
        assert len(host.messages) == 1 and "无法读取工程包" in host.messages[0]
        assert "Unsupported project format" not in host.messages[0]
    finally:
        host.close()
        services.close()


@pytest.mark.parametrize("conflict", ["identity", "name"])
@pytest.mark.parametrize("proceed", [False, True])
def test_package_import_conflicts_require_copy_or_name_and_preserve_existing_project(
    qapp, tmp_path, monkeypatch, conflict, proceed
):
    package = write_project_package(tmp_path)
    package_bytes = package.read_bytes()
    host, services = host_for(tmp_path / "target")
    try:
        context = host.runtime_context
        archive_identity = services.project_archive.inspect_import(str(package), context).project_id
        if conflict == "identity":
            path = services.project_archive.import_project(str(package), context)
            assert services.current_project_opener.open_path(path, context).is_success
        else:
            assert host.project_commands.create_project(ProjectProvisioningRequest("GUI project"), context).is_success
        active = services.project_lifecycle.active
        existing_path = Path(services.projects.path_for(active.project_ref))
        existing_bytes = existing_path.read_bytes()
        existing_summary = ProjectStore(existing_path).summary()
        catalog_before = services.project_catalog.list_projects()
        prompts = []

        def answer(_parent, title, *_args):
            prompts.append(title)
            if title == "工程已存在" and proceed:
                return QMessageBox.StandardButton.Yes
            return QMessageBox.StandardButton.No

        monkeypatch.setattr(QMessageBox, "question", answer)

        def open_later(dialog):
            assert dialog.findChild(QLabel).text() == "Imported copy 已加入本地工程。现在打开吗？"
            prompts.append(dialog.windowTitle())
            return answer_import(dialog, "稍后打开")

        monkeypatch.setattr(ImportedProjectDialog, "exec", open_later)
        monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: ("Imported copy", proceed))
        ProjectTransferCoordinator(host).import_transbridge(str(package))

        assert services.project_lifecycle.active is active
        assert existing_path.read_bytes() == existing_bytes
        assert package.read_bytes() == package_bytes
        catalog = services.project_catalog.list_projects()
        if not proceed:
            assert catalog == catalog_before
            assert not host.messages
            return
        assert len(catalog.projects) == 2
        assert catalog_before.projects[0] in catalog.projects
        imported = next(item for item in catalog.projects if item.name == "Imported copy")
        summary = ProjectStore(Path(imported.path)).summary()
        assert summary.identity.value == imported.project_id
        assert summary.identity != existing_summary.identity
        assert (imported.project_id != archive_identity) == (conflict == "identity")
        if conflict == "identity":
            assert [(variant.name, variant.revision) for variant in summary.variants] == [
                (variant.name, variant.revision) for variant in existing_summary.variants
            ]
            copied_ids = {variant.identity for variant in summary.variants}
            assert copied_ids.isdisjoint(variant.identity for variant in existing_summary.variants)
            assert summary.active_variant in copied_ids
            assert tuple(ProjectStore(Path(imported.path)).iter_entries(summary.active_variant)) == tuple(
                ProjectStore(existing_path).iter_entries(existing_summary.active_variant)
            )
            assert prompts == ["工程已存在", "导入完成"]
        else:
            assert prompts == ["导入完成"]
        assert host.messages
    finally:
        host.close()
        services.close()


@pytest.mark.parametrize(
    ("close_stage", "expected_prompts", "publishes"),
    [
        ("inspection", [], False),
        ("copy-confirmation", ["工程已存在"], False),
        ("name-input", ["工程已存在", "name"], False),
        ("publication", [], True),
        ("open-confirmation", ["导入完成"], True),
    ],
)
def test_package_import_stops_gui_continuation_when_closing(
    qapp, tmp_path, monkeypatch, close_stage, expected_prompts, publishes
):
    package = write_project_package(tmp_path)
    host, services = host_for(tmp_path / "target")
    host.close_pending = False
    prompts = []
    scheduled = []
    archive = services.project_archive
    context = host.runtime_context
    try:
        if not publishes:
            archive.import_project(str(package), context)
        before = services.project_catalog.list_projects().projects

        def start(operation, *, on_result, **_kwargs):
            result = operation()
            scheduled.append(result)
            if (close_stage, len(scheduled)) in {("inspection", 1), ("publication", 2)}:
                host.close_pending = True
            on_result(result)
            return True

        def question(_parent, title, *_args):
            prompts.append(title)
            if (close_stage, title) in {("copy-confirmation", "工程已存在"), ("open-confirmation", "导入完成")}:
                host.close_pending = True
            return QMessageBox.StandardButton.Yes

        def choose_name(*_args, **_kwargs):
            prompts.append("name")
            assert close_stage == "name-input"
            host.close_pending = True
            return "Copy", True

        host.start_foreground_task = start
        monkeypatch.setattr(QMessageBox, "question", question)

        def confirm_open(dialog):
            question(host, dialog.windowTitle())
            return answer_import(dialog, "现在打开")

        monkeypatch.setattr(ImportedProjectDialog, "exec", confirm_open)
        monkeypatch.setattr(QInputDialog, "getText", choose_name)

        ProjectTransferCoordinator(host).import_transbridge(str(package))

        assert host.close_pending
        assert prompts == expected_prompts
        assert len(scheduled) == (2 if publishes else 1)
        projects = services.project_catalog.list_projects().projects
        if publishes:
            assert [item.name for item in projects] == ["GUI project"]
        else:
            assert projects == before
        assert services.project_lifecycle.active is None
    finally:
        host.close()
        services.close()


@pytest.mark.parametrize("outcome", ["import", "import-later", "cancel", "failure", "legacy", "explicit-project"])
def test_main_window_startup_package_intent_does_not_restore_last_project(qapp, tmp_path, monkeypatch, outcome):
    monkeypatch.setattr(
        "transbridge.paratranz.config_manager.ParatranzConfig.create_or_load",
        lambda: SimpleNamespace(token="", user_id=None),
    )
    monkeypatch.setattr("transbridge.ui.shell.window_lifecycle.WindowLifecycle.restore_state", lambda _self: None)
    monkeypatch.setattr("transbridge.ui.shell.window_lifecycle.WindowLifecycle.close_event", lambda *_args: True)
    workspace_path = tmp_path / "workspace.json"
    workspace = WorkspaceState(workspace_path)
    workspace.last_session["filter_state"] = {"search_key": "saved filter"}
    workspace.save()
    monkeypatch.setattr("transbridge.ui.coordinators.project_coordinator.workspace_path", lambda: workspace_path)
    package = write_legacy_project_package(tmp_path) if outcome == "legacy" else write_project_package(tmp_path)
    if outcome == "failure":
        package.write_bytes(b"invalid archive")
    prior = project_window_dependencies(tmp_path / "target")
    try:
        commands = prior["runtime"].use_cases.resolve("gui_project_commands")
        name = "GUI project" if outcome == "cancel" else "Previously active"
        assert commands.create_project(ProjectProvisioningRequest(name), prior["runtime_context"]).is_success
        catalog = prior["runtime"].use_cases.resolve("project_catalog").list_projects()
        [old_project] = catalog.projects
    finally:
        prior["app_context"].close_projection()
        prior["runtime"].close()

    dependencies = project_window_dependencies(tmp_path / "target")
    opener = dependencies["runtime"].use_cases.resolve("current_project_opener")
    assert opener.has_active_reference
    restore_attempts = []
    prepare_active = opener.prepare_active

    def observe_restore(context):
        restore_attempts.append(context)
        return prepare_active(context)

    monkeypatch.setattr(opener, "prepare_active", observe_restore)
    choice = "稍后打开" if outcome == "import-later" else "现在打开"
    monkeypatch.setattr(ImportedProjectDialog, "exec", lambda box: answer_import(box, choice))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: ("", False))

    window = None
    registry = get_api_worker_registry()
    try:
        window = MainWindow(
            **dependencies,
            initial_import_path=str(package),
            initial_project_path=old_project.path if outcome == "explicit-project" else None,
        )
        window.show()
        assert window.context.workspace.last_session["filter_state"] == {"search_key": "saved filter"}
        assert window.workbench.preview.get_filter_state()["search_key"] == "saved filter"
        assert window.central_stack.currentWidget() is window._start_center

        qapp.processEvents()  # Deliver the startup timer before checking worker quiescence.
        deadline = monotonic() + 10
        while registry.busy and monotonic() < deadline:
            QTest.qWait(1)
        assert not registry.busy

        assert restore_attempts == []
        if outcome == "import":
            assert window.context.project_name == "GUI project"
            assert window.central_stack.currentWidget() is window.mode_tabs.widget(0)
        elif outcome == "explicit-project":
            assert window.context.active_project_id == old_project.project_id
            assert len(dependencies["runtime"].use_cases.resolve("project_catalog").list_projects().projects) == 1
        else:
            assert window.context.active_project_id is None
            assert window.central_stack.currentWidget() is window._start_center
            assert window._start_center._open_button.isEnabled()
            if outcome == "import-later":
                projects = window._start_center._project_list
                assert "GUI project" in [projects.item(row).data(PROJECT_NAME_ROLE) for row in range(projects.count())]
            if outcome in {"legacy", "failure"}:
                assert "无法读取工程包" in window._msg_label.toolTip()
                assert "Unsupported project format" not in window._msg_label.toolTip()
    finally:
        if window is not None:
            window.close_pending = True
            window._window_lifecycle.auto_saver.stop()
            window._status_presenter.close()
            window.close()
            window.deleteLater()
            qapp.processEvents()
        dependencies["app_context"].close_projection()
        dependencies["runtime"].close()
