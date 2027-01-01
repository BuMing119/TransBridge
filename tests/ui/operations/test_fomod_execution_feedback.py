"""Exercise the real plan/worker/runtime path with local synthetic FOMOD reports."""

from dataclasses import replace
import os
from pathlib import Path
from types import SimpleNamespace
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QCheckBox, QFileDialog, QPushButton
import pytest

from tests.ui.operations.test_production_facade import _Clock, _Ids
from tests.ui.operations.test_target_plugin_workflow import _wait_until
from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, OperationOutcome, RequestContext
from transbridge.application.fomod import PipelineResult
from transbridge.application.fomod.models import ArtifactRef, FomodStageId, StageResult
from transbridge.application.fomod.review import ReviewOptions, ReviewReport, ReviewRow
from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.application.tasks import CallbackThreadBackend, OwnerRef, TaskRuntime
from transbridge.bootstrap.runtime import UseCaseRegistry
from transbridge.fileops import FilterRules
from transbridge.persistence.task_store import TaskStore
from transbridge.ui.operations import production
from transbridge.ui.tools.fomod.fomod_panel import FomodPanel
from transbridge.ui.tools.fomod.result_view import ResultView


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def fomod_case(tmp_path, qapp, monkeypatch):
    source = tmp_path / "new.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("fomod/info.xml", "<fomod />")
    queued = []
    tasks = TaskRuntime(
        id_generator=_Ids(), clock=_Clock(), backend=CallbackThreadBackend(lambda _, fn: queued.append(fn))
    )
    facade = production.build_operation_plan_facade(SimpleNamespace(tasks=tasks), RequestContext("gui"))
    # Own all synthetic runtime files within pytest's temporary directory.
    import transbridge.application.fomod as fomod

    original_draft = fomod.FomodTaskDraft
    monkeypatch.setattr(
        fomod,
        "FomodTaskDraft",
        lambda *args, **kw: replace(original_draft(*args, **kw), workspace_root=str(tmp_path / "work")),
    )
    panel = FomodPanel(SimpleNamespace(), operation_plan_facade=facade)
    panel.prefill_new_archive(str(source))
    panel.show()
    case = SimpleNamespace(panel=panel, facade=facade, queued=queued, tasks=tasks, root=tmp_path)
    yield case
    _wait_until(lambda: not facade._coordinator._preflight_workers)
    if panel._plan_dialog is not None:
        panel._plan_dialog.set_execution_running(False)
    panel.close()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_cancelling_confirmation_restores_not_started(fomod_case):
    case = fomod_case
    case.panel._run()
    dialog = case.panel._plan_dialog
    assert dialog._preflight_button.text() == dialog._preflight_button.accessibleName() == "检查文件"
    assert dialog._checks.text() == "请先检查文件和输出位置。"
    assert "预检" not in dialog.accessibleDescription() + dialog._checks.accessibleDescription()
    assert dialog.window() is case.panel and dialog.isVisible()
    assert case.panel.workspace.pages.currentWidget() is dialog
    assert not case.panel._run_btn.isEnabled()
    dialog.reject()
    assert case.panel._result_text.property("tbStatusId") == "not-run"
    assert case.panel.workspace.pages.currentWidget() is case.panel.workspace.inputs
    assert case.panel._run_btn.isEnabled()
    assert not case.queued


@pytest.mark.parametrize("evicted", [False, True])
def test_changed_output_cannot_use_earlier_confirmation(fomod_case, monkeypatch, evicted):
    case = fomod_case
    if evicted:
        monkeypatch.setattr(production, "_trim_cache", lambda cache: cache.clear())
    output = Path(case.panel._out_edit.text())
    output.write_bytes(b"previous")
    case.panel._run()
    dialog = case.panel._plan_dialog
    dialog._field_edits["overwrite_confirmed"].setChecked(True)
    dialog._preflight_button.click()
    _wait_until(lambda: not case.facade._coordinator._preflight_workers)
    assert dialog._confirm_button.isEnabled()
    output.write_bytes(b"another program")
    dialog._confirm_button.click()
    assert not case.queued and output.read_bytes() == b"another program"
    assert not dialog._confirm_button.isEnabled()
    assert dialog._preflight_button.isEnabled()
    assert "重新检查" in dialog._checks.text() and "输出" in dialog._checks.text()
    assert "预检" not in dialog._checks.text() and "preflight" not in dialog._checks.text()
    assert dialog._checks.text() in case.panel._result_text.toPlainText()


@pytest.mark.parametrize("outcome", list(OperationOutcome))
def test_parent_and_plan_show_the_same_terminal_result(fomod_case, monkeypatch, outcome):
    case = fomod_case

    def engine_factory(*_args):
        def run(spec, _cancellation):
            diagnostics = (
                ()
                if outcome is OperationOutcome.COMPLETED
                else (
                    Diagnostic(
                        "FOMOD_CHECK_FAILED",
                        "归档检查未完整完成。",
                        severity=DiagnosticSeverity.WARNING
                        if outcome is OperationOutcome.CANCELLED
                        else DiagnosticSeverity.ERROR,
                        details=(("recovery_directory", str(case.root / "recovery")),),
                    ),
                )
            )
            artifacts = ()
            if outcome in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
                Path(spec.output_archive).write_bytes(b"synthetic archive")
                artifacts = (ArtifactRef("published", "published-archive", spec.output_archive),)
            stages = (StageResult(FomodStageId.PUBLISH, outcome, artifacts, diagnostics),)
            return PipelineResult(
                spec.run_id, spec.target_locale, spec.config_hash, outcome, stages, artifacts, diagnostics
            )

        return SimpleNamespace(run=run)

    monkeypatch.setattr(
        production,
        "_fomod_engine_factory",
        lambda _rules, *, dictionary_base_dir=None, encoding_defaults=None: engine_factory,
    )
    case.panel._run()
    dialog = case.panel._plan_dialog
    assert "typed pipeline" not in dialog._summary.text()
    assert "生成 ZIP" in dialog._summary.text()
    assert isinstance(dialog._field_edits["overwrite_confirmed"], QCheckBox)
    dialog._preflight_button.click()
    _wait_until(lambda: not case.facade._coordinator._preflight_workers)
    assert dialog._confirm_button.isEnabled(), dialog._checks.text()
    assert dialog._checks.text() == "✓ 检查通过"
    assert case.panel._result_text.property("tbStatusId") == "waiting"
    dialog._confirm_button.click()
    assert case.panel._result_text.property("tbStatusId") == "running"
    assert not case.panel.close()
    case.queued.pop()()
    _wait_until(lambda: not dialog._execution_running)
    assert dialog._checks.property("tbStatusId") == outcome.value
    assert case.panel._result_text.property("tbStatusId") == outcome.value
    assert case.panel._result_text.toPlainText() == dialog._checks.text()
    if outcome in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
        assert "new-translated.zip" in dialog._checks.text()
    if outcome is not OperationOutcome.COMPLETED:
        assert "未能检查完安装包" in dialog._checks.text()
        assert str(case.root / "recovery") in dialog._checks.text()
    job = case.tasks.list(OwnerRef("gui", "gui.operation-plan"))[0]
    assert dict(job.progress)["operation_outcome"] == outcome.value
    dialog.close()
    assert case.panel._run_btn.isEnabled()
    assert case.panel._result_text.property("tbStatusId") == outcome.value


def test_existing_output_requires_explicit_checkbox(fomod_case):
    case = fomod_case
    output = Path(case.panel._out_edit.text())
    output.write_bytes(b"previous")
    case.panel._run()
    dialog = case.panel._plan_dialog
    dialog._preflight_button.click()
    _wait_until(lambda: not case.facade._coordinator._preflight_workers)
    assert not dialog._confirm_button.isEnabled()
    assert "已有同名文件" in dialog._checks.text()
    assert dialog._checks.text().count("已有同名文件") == 1
    assert "FOMOD_OVERWRITE" not in dialog._checks.text()
    dialog._edit_button.click()
    dialog._field_edits["overwrite_confirmed"].setChecked(True)
    dialog._preflight_button.click()
    _wait_until(lambda: not case.facade._coordinator._preflight_workers)
    assert dialog._confirm_button.isEnabled()
    assert "备份" in dialog._checks.text() and "预检" not in dialog._checks.text()
    assert dialog._preflight.expected_side_effects == ("保存汉化包和文件清单",)
    assert output.read_bytes() == b"previous"
    assert not case.queued
    dialog.reject()
    assert not case.queued and output.read_bytes() == b"previous"


@pytest.mark.parametrize(("status", "save_error"), [("analysis", False), ("review", True), ("published", False)])
def test_one_click_delivers_review_without_publishing_a_preview(fomod_case, monkeypatch, status, save_error):
    case = fomod_case
    src = case.root / "new.zip"
    out = case.root / "result.zip"
    draft = production.FomodTaskDraft(
        str(src),
        "" if status == "analysis" else str(out),
        "zh_CN",
        "cfg",
        ai_enabled=False,
        workspace_root=str(case.root / "work"),
        options=ReviewOptions(analyze_only=status == "analysis", review_before_publish=status == "review"),
    )
    review = ReviewReport(
        rows=(ReviewRow("a", "xml", "info.xml", "untranslated"),),
        status=status,
        images={"a": b"private-image"},
    )

    def run(spec, _):
        artifacts = ()
        if status == "published":
            Path(spec.output_archive).write_bytes(b"published")
            artifacts = (ArtifactRef("archive", "published-archive", spec.output_archive),)
        return PipelineResult(
            spec.run_id, spec.target_locale, spec.config_hash, OperationOutcome.COMPLETED, (), artifacts, (), review
        )

    saved = []

    def save(owner, report, **kwargs):
        if save_error:
            raise OSError("history disk full")
        saved.append((owner.owner_id, report.review, kwargs["new_archive"]))

    store = SimpleNamespace(fomod=lambda: SimpleNamespace(save=save))
    runtime = SimpleNamespace(tasks=case.tasks, use_cases=UseCaseRegistry({"task_store": store}))
    facade = production.build_operation_plan_facade(runtime, RequestContext("gui"))
    monkeypatch.setattr(production, "_fomod_engine_factory", lambda *a, **k: lambda *_: SimpleNamespace(run=run))
    dialog = facade.begin_fomod(SimpleNamespace(), draft=draft, rules=FilterRules(), parent=case.panel)
    if status == "analysis":
        assert not dialog._field_edits and "预览" in dialog._summary.text()
    events = []
    dialog.review_ready.connect(events.append)
    dialog.execution_status_changed.connect(lambda state, _text: events.append(state))
    dialog.start_if_safe()
    _wait_until(lambda: bool(case.queued))
    case.queued.pop()()
    _wait_until(lambda: not dialog._execution_running)
    assert events == ["running", review, "completed"]
    text = dialog._checks.text()
    assert ("未能保存翻译记录" in text) == save_error
    assert "未译 1" in text
    assert ("尚未生成安装包" in text) == (status != "published")
    assert dialog._close_button.text() == ("关闭" if status == "published" else "返回检查翻译")
    assert out.exists() == (status == "published")
    assert saved == ([] if save_error else [("gui", review, str(src))])
    receipt = production.fomod_operation_result(
        PipelineResult("run", "zh_CN", "cfg", OperationOutcome.COMPLETED, (), (), (), review)
    )
    assert not receipt.artifact_refs and receipt.counts.succeeded == 0
    assert "已生成安装包" not in receipt.value["fomod_summary"]
    assert "private-image" not in repr(receipt.value)
    dialog.close()


@pytest.mark.parametrize(
    ("issue", "message"),
    [("missing_original", "以前的原版 MOD"), ("same_output", "不能覆盖原文件"), ("existing", "已有同名文件")],
)
def test_one_click_never_submits_blocked_inputs(fomod_case, issue, message):
    case = fomod_case
    src = case.root / "new.zip"
    out = case.root / "result.zip"
    if issue == "existing":
        out.write_bytes(b"existing")
    draft = production.FomodTaskDraft(
        str(src),
        str(src if issue == "same_output" else out),
        "zh_CN",
        "cfg",
        old_original_archive=str(case.root / "missing.zip") if issue == "missing_original" else None,
    )
    dialog = case.facade.begin_fomod(SimpleNamespace(), draft=draft, rules=FilterRules(), parent=case.panel)
    dialog.start_if_safe()
    _wait_until(lambda: dialog._checks.property("tbStatusId") == "blocked")
    assert message in dialog._checks.text()
    assert not case.queued
    dialog.reject()


def test_desktop_analysis_then_approved_xml_reaches_archive_and_task_history(fomod_case):
    case = fomod_case
    src = case.root / "new.zip"
    out = case.root / "result.zip"
    with zipfile.ZipFile(src, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", "<config><moduleName>New Mod</moduleName></config>")
    store = TaskStore(case.root / "tasks")
    runtime = SimpleNamespace(tasks=case.tasks, use_cases=UseCaseRegistry({"task_store": store}))
    facade = production.build_operation_plan_facade(runtime, RequestContext("gui"))

    def execute(options, target):
        draft = production.FomodTaskDraft(
            str(src),
            target,
            "zh_CN",
            "cfg",
            ai_enabled=False,
            workspace_root=str(case.root / "work"),
            options=options,
        )
        dialog = facade.begin_fomod(SimpleNamespace(), draft=draft, rules=FilterRules(), parent=case.panel)
        received = []
        dialog.review_ready.connect(received.append)
        dialog.start_if_safe()
        _wait_until(lambda: bool(case.queued))
        case.queued.pop()()
        _wait_until(lambda: not dialog._execution_running)
        assert received, dialog._details.toPlainText()
        dialog.close()
        return received[0]

    analyzed = execute(ReviewOptions(analyze_only=True), "")
    assert analyzed.status == "analysis" and not out.exists()
    (row,) = analyzed.rows
    published = execute(analyzed.resume([row.decide("use", "新模组")]), str(out))
    assert published.status == "published"
    with zipfile.ZipFile(out) as archive:
        assert "新模组" in archive.read("fomod/ModuleConfig.xml").decode("utf-8")
    actor = OwnerRef("gui", "gui.operation-plan")
    summaries = store.fomod().list(actor)
    assert {item.status for item in summaries} == {"analysis", "published"}
    final = next(item for item in summaries if item.status == "published")
    assert store.fomod().load(actor, final.run_id).baseline[0].translation == "新模组"


def test_analyze_button_runs_without_output_and_returns_to_review(fomod_case, monkeypatch):
    case = fomod_case
    panel = case.panel
    panel._out_edit.clear()
    assert panel._analyze_btn.isEnabled() and not panel._run_btn.isEnabled()

    def forbidden(*_args):
        raise AssertionError("仅分析不能读取模型配置")

    monkeypatch.setattr("transbridge.config.llm.LLMConfig.load_from_file", forbidden)
    panel._analyze_btn.click()
    dialog = panel._plan_dialog
    _wait_until(lambda: bool(case.queued))
    case.queued.pop()()
    _wait_until(lambda: not dialog._execution_running)
    assert "预览完成" in panel._result_text.toPlainText()
    assert not panel._review_btn.isEnabled()
    editor = panel.workspace.editor
    assert editor.window() is panel and editor.isVisible()
    assert not dialog.isVisible()
    editor.back_button.click()
    assert dialog.isVisible() and not editor.isVisible()
    dialog._close_button.click()
    assert panel._plan_dialog is None
    assert panel._review_btn.isVisible() and panel._review_btn.isEnabled()
    assert not (case.root / "new-translated.zip").exists()


def test_one_click_published_receipt_hands_verified_archive_to_release_ui(fomod_case):
    case = fomod_case
    handoffs = []
    case.panel.nexus_coordinator = SimpleNamespace(
        open_archive=lambda path, scope, **kwargs: handoffs.append((path, scope, kwargs)), package=None
    )
    facade = production.build_operation_plan_facade(
        SimpleNamespace(tasks=case.tasks), RequestContext("gui"), parent=case.panel
    )
    panel = FomodPanel(SimpleNamespace(), case.panel, operation_plan_facade=facade)
    panel.prefill_new_archive(str(case.root / "new.zip"))
    panel._ai_check.setChecked(False)
    panel.open()
    panel._run_btn.click()
    dialog = panel._plan_dialog
    _wait_until(lambda: bool(case.queued))
    case.queued.pop()()
    _wait_until(lambda: not dialog._execution_running)
    assert dialog._handoff is not None, dialog._details.toPlainText()
    assert not handoffs
    dialog._handoff.click()
    assert not panel.isVisible()
    [(path, scope, options)] = handoffs
    assert path == case.root / "new-translated.zip"
    assert scope is None
    assert options["expected_sha256"] == OsPublishFilesystem().fingerprint(path).sha256


def test_preview_edit_back_choose_destination_then_read_the_saved_zip(fomod_case, monkeypatch):
    case = fomod_case
    panel = case.panel
    archive = case.root / "new.zip"
    output = case.root / "my-mod.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("fomod/ModuleConfig.xml", "<config><moduleName>Weapons</moduleName></config>")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(output), ""))
    panel._ai_check.setChecked(False)
    panel._out_edit.clear()
    panel._analyze_btn.click()
    _wait_until(lambda: bool(case.queued))
    case.queued.pop()()
    _wait_until(lambda: panel.workspace.editor is not None)
    review = panel.workspace.editor
    assert review.isVisible() and review.window() is panel
    assert review.editor.original.toPlainText() == "Weapons"
    review.editor.text.setPlainText("武器")
    assert review.continue_button.text() == "选择保存位置"
    review.back_button.click()
    result_page = panel.workspace.pages.currentWidget()
    assert result_page.findChild(ResultView).isVisible() and not output.exists()
    next(b for b in result_page.findChildren(QPushButton) if b.text() == "检查翻译").click()
    assert panel.workspace.editor is review and review.editor.text.toPlainText() == "武器"
    review.continue_button.click()
    assert panel._out_edit.text() == str(output)
    assert not case.queued and not output.exists()
    review.continue_button.click()
    _wait_until(lambda: bool(case.queued))
    assert not review.isVisible()
    case.queued.pop()()
    _wait_until(lambda: panel._report.status == "published")
    assert panel.workspace.pages.currentWidget().findChild(ResultView).isVisible()
    with zipfile.ZipFile(output) as package:
        assert "武器" in package.read("fomod/ModuleConfig.xml").decode("utf-8")
    jobs = case.tasks.list(OwnerRef("gui", "gui.operation-plan"))
    assert {dict(job.progress)["fomod_stage"] for job in jobs} == {"publish", "filter"}
    panel._plan_dialog._close_button.click()
    assert panel._form_body.isVisible()
    assert case.facade.active_plan_count == 0


def test_stop_in_progress_does_not_save_or_close_the_translator(fomod_case):
    case = fomod_case
    case.panel._ai_check.setChecked(False)
    case.panel._run_btn.click()
    _wait_until(lambda: bool(case.queued))
    page = case.panel._plan_dialog
    assert page._stop.isVisible()
    page._stop.click()
    case.queued.pop()()
    _wait_until(lambda: not page._execution_running)
    assert page._checks.property("tbStatusId") == "cancelled"
    assert case.panel.isVisible() and not Path(case.panel._out_edit.text()).exists()
    page._close_button.click()
    assert case.panel._run_btn.isEnabled()
