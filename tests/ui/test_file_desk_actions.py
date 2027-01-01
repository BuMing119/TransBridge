import time
from types import SimpleNamespace

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QDialog, QWidget
import pytest

from tests.plugin_fixtures import write_plugin
from tests.smart_assistant.tools import test_source_import_authority as source_fixtures
from transbridge.application.io.identity import SourceNamespace
from transbridge.paratranz.project_upload import upload_namespaces
from transbridge.smart_assistant.tools.tool_parser import _tool_parse_esp
from transbridge.smart_assistant.tools.types import ExecutionContext
from transbridge.ui.shell.file_desk_actions import FileDeskActions
from transbridge.ui.workbench.translation_import_dialog import TranslationImportDialog

project = source_fixtures.project


@pytest.mark.parametrize("matched", [False, True])
def test_plain_plugin_export_continues_only_after_reference_commits(project, monkeypatch, matched):
    source = write_plugin(project.root / "sample.esp", [(0x800, "TestNpc", "Hello")])
    donor = write_plugin(project.root / "translated.esp", [(0x800 if matched else 0x812, "TestNpc", "你好")])
    parsed = _tool_parse_esp({"path": str(source)}, ExecutionContext(app_context=project.ctx))
    assert parsed.success, parsed.message
    opened, messages = [], []
    host = QWidget()
    host.context = project.ctx
    host.close_pending = False
    host.workers = []
    host.workbench = SimpleNamespace(show_step2_progress=lambda *_: None, hide_step2_progress=lambda: None)
    host.operation_coordinator = SimpleNamespace(
        write=lambda: opened.append(tuple(e.translation for e in host.context.collection))
    )
    host.start_foreground_task = lambda fn, **kw: (kw["on_result"](fn()), True)[1]
    host.show_message = lambda text, **_: messages.append(text)
    actions = FileDeskActions(host)
    actions._references.select(actions._identity(), str(donor), None)

    def accept_prefilled(dialog):
        assert dialog.source_input.text() == str(donor)
        assert dialog.strings_apply_all.isHidden()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(TranslationImportDialog, "exec", accept_prefilled)
    actions.run("export")
    deadline = time.monotonic() + 5
    while (actions.busy or any(w.isRunning() for w in host.workers)) and time.monotonic() < deadline:
        project.app.processEvents()
        time.sleep(0.005)
    project.app.processEvents()
    assert not actions.busy
    if matched:
        assert opened == [("你好",)]
        actions.run("export")
        assert opened == [("你好",), ("你好",)]
    else:
        assert not opened
        assert messages
    host.close()


def test_reference_selection_and_operation_scope_follow_source_and_variant(monkeypatch):
    a = SimpleNamespace(source_id="source-a")
    b = SimpleNamespace(source_id="source-b")
    context = SimpleNamespace(
        active_slot=a,
        active_key="slot-a",
        active_version_identity=("project", "v1"),
        config=SimpleNamespace(token="configured", user_id=12),
        resolve_paratranz_target=lambda: SimpleNamespace(is_executable=True),
    )
    ai, upload, download = [], [], []
    host = SimpleNamespace(
        context=context,
        tool_windows=SimpleNamespace(open_ai_translator=lambda **options: ai.append(options)),
        operation_plan_facade=SimpleNamespace(
            begin_download=lambda _, *, fixed_source_id: download.append(fixed_source_id),
            begin_upload=lambda _, **settings: upload.append(settings),
        ),
    )
    actions = FileDeskActions(host)
    actions._references.select(actions._identity(), "reference.xml", None)
    context.active_slot, context.active_key = b, "slot-b"
    assert not actions.reference_name
    actions.run("ai")
    actions.run("upload")
    actions.run("download")
    assert ai == [{"source_keys": ("slot-b",), "scope_preset": "untranslated"}]
    assert download == ["source-b"]
    assert upload == [{"batch": False, "choose_layout": True}]
    context.active_slot, context.active_key = a, "slot-a"
    assert actions.reference_name == "reference.xml"
    context.active_version_identity = ("project", "v2")
    assert not actions.reference_name


def test_upload_uses_source_metadata_without_loading_paged_rows():
    namespace = SourceNamespace("sample")

    class PagedCollection:
        source = SimpleNamespace(info=SimpleNamespace(namespace=namespace))

        def __len__(self):
            return 5000

        def __iter__(self):
            pytest.fail("Single-file upload must not read all text in the UI thread")

    assert upload_namespaces(PagedCollection()) == {namespace}


@pytest.mark.parametrize("completion", ["ready", "failed", "leave-and-return", "source-changed", "closed"])
def test_export_waits_for_preview_once_and_in_the_original_desk(completion):
    app = QApplication.instance() or QApplication([])

    class Profiles(QObject):
        write_readiness_changed = pyqtSignal()
        write_ready = False
        write_pending = True
        write_error = ""

    class Context(QObject):
        collection_changed = pyqtSignal(object)
        active_version_identity = ("project", "variant")
        active_key = "slot-a"

    class Collection(list):
        collection_revision = 1

    profiles = Profiles()
    ctx = Context()
    collection = Collection([SimpleNamespace(translation="你好", stage=1)])
    slot = ctx.active_slot = SimpleNamespace(source_id="source-a", collection=collection)
    opened, errors = [], []
    generation = 0
    host = SimpleNamespace(
        context=ctx,
        workbench=SimpleNamespace(terminology_profile_controller=profiles),
        close_pending=False,
        operation_coordinator=SimpleNamespace(write=lambda: opened.append(ctx.active_key)),
        start_foreground_task=lambda fn, **kw: (kw["on_result"](fn()), True)[1],
        show_message=lambda text, **_: errors.append(text),
    )
    actions = FileDeskActions(host, owner_scope=lambda: generation)
    actions.run("export")
    assert actions.busy and not opened
    if completion == "source-changed":
        ctx.active_slot = SimpleNamespace(source_id="source-b", collection=collection)
        ctx.collection_changed.emit(collection)
        ctx.active_slot = slot
    elif completion == "leave-and-return":
        generation += 2
    elif completion == "closed":
        host.close_pending = True
    profiles.write_pending = False
    profiles.write_ready = completion != "failed"
    profiles.write_error = "" if profiles.write_ready else "译名方案读取失败"
    profiles.write_readiness_changed.emit()
    profiles.write_readiness_changed.emit()
    app.processEvents()
    assert opened == (["slot-a"] if completion == "ready" else [])
    assert errors == (["译名方案读取失败"] if completion == "failed" else [])
    assert not actions.busy


@pytest.mark.parametrize("start_failed", [False, True])
def test_import_notice_scope_and_reset_on_new_action(monkeypatch, caplog, start_failed):
    a = SimpleNamespace(source_id="source-a")
    b = SimpleNamespace(source_id="source-b")
    context = SimpleNamespace(
        active_slot=a,
        active_key="slot-a",
        active_version_identity=("project", "v1"),
    )
    errors = []
    host = SimpleNamespace(
        context=context,
        close_pending=False,
        tool_windows=SimpleNamespace(open_ai_translator=lambda **_: None),
        show_message=lambda text, *, error: errors.append((text, error)),
    )
    actions = FileDeskActions(host)

    class _AcceptedDialog:
        def __init__(self, *_args, **_kwargs):
            self.source_input = SimpleNamespace(setText=lambda *_: None, text=lambda: "")
            self.format_combo = SimpleNamespace(findData=lambda *_: 0, setCurrentIndex=lambda *_: None)
            self.strings_apply_all = SimpleNamespace(hide=lambda: None)

        def exec(self):
            return QDialog.DialogCode.Accepted

        def get_config(self):
            return SimpleNamespace(import_source_path="donor.xml", import_format_hint="xml.xt")

        def deleteLater(self):
            pass

    def run_migration(_host, _slot, _config, on_finished):
        if start_failed:
            raise RuntimeError("private import diagnostic")
        on_finished(3)

    monkeypatch.setattr("transbridge.ui.shell.file_desk_actions.TranslationImportDialog", _AcceptedDialog)
    monkeypatch.setattr("transbridge.ui.shell.file_desk_actions.run_migration", run_migration)
    actions.run("import")
    assert actions.reference_name == "donor.xml" and not actions.busy
    if start_failed:
        assert actions.notice == ""
        assert errors == [("无法启动译文导入。已保留所选文件，请检查文件位置和格式。", True)]
        assert "RuntimeError: private import diagnostic" in caplog.text
        return
    assert not errors
    assert actions.notice == "已导入 3 条译文"
    context.active_slot, context.active_key = b, "slot-b"
    assert actions.notice == ""
    context.active_slot, context.active_key = a, "slot-a"
    assert actions.notice == "已导入 3 条译文"
    actions.run("ai")
    assert actions.notice == ""


@pytest.mark.parametrize("switch_file", [False, True])
def test_export_check_failure_only_notifies_the_original_file(caplog, switch_file):
    context = SimpleNamespace(
        active_slot=SimpleNamespace(source_id="source-a", collection=SimpleNamespace(collection_revision=1)),
        active_key="slot-a",
        active_version_identity=("project", "v1"),
    )
    callbacks = []
    errors = []
    host = SimpleNamespace(
        context=context,
        close_pending=False,
        start_foreground_task=lambda _fn, **kw: callbacks.append(kw["on_error"]) or True,
        show_message=lambda text, *, error: errors.append((text, error)),
    )
    actions = FileDeskActions(host)
    actions.run("export")
    assert actions.busy
    if switch_file:
        context.active_slot = SimpleNamespace(source_id="source-b")
        context.active_key = "slot-b"
    callbacks.pop()("private check diagnostic")
    assert not actions.busy
    assert errors == ([] if switch_file else [("无法检查当前文件的译文，尚未开始导出。请稍后再试。", True)])
    assert "private check diagnostic" in caplog.text
