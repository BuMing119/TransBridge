"""Use real desktop receipts, archive bytes and the Nexus job bridge without a network."""

from dataclasses import replace
import os
from pathlib import Path
from types import SimpleNamespace
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QPushButton, QScrollArea, QWidget
import pytest

from tests.ui.operations.test_export_json_dialog import _finish_export
from tests.ui.operations.test_strict_write_routes import (
    _context,
    _submit,
    feature as feature_fixture,
    qapp as qapp_fixture,
)
from tests.ui.operations.test_target_plugin_workflow import _wait_until
from tests.ui.operations.test_write_schemes import _schemes
from transbridge.application import fomod
from transbridge.application.contracts import Diagnostic, OperationOutcome, RequestContext
from transbridge.application.fomod.models import ArtifactRef
from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.application.nexus.release_plan import ReleaseScope
from transbridge.application.tasks import OwnerRef
from transbridge.config.nexus import NexusPreferences
from transbridge.ui.nexus.jobs import NexusJobs
from transbridge.ui.nexus.package_dialog import PackageDialog
from transbridge.ui.nexus.package_receipt import package_action
from transbridge.ui.operations import production
from transbridge.ui.operations.fomod_result import fomod_operation_result
from transbridge.ui.operations.production import build_operation_plan_facade
from transbridge.ui.operations.write_actions import add_package_action
from transbridge.ui.operations.write_schemes import PREFIX
from transbridge.ui.tools.fomod.fomod_panel import FomodPanel

feature = feature_fixture
qapp = qapp_fixture


@pytest.fixture
def desktop(feature, qapp, own_window):
    host = own_window(QWidget())
    handoffs, packages = [], []
    scope = ReleaseScope(
        generation=3,
        project_id="p",
        project_revision=2,
        translation_version="v",
        variant_revision=5,
        adapted_versions=(("src", "r"), ("other", "x")),
    )
    host.nexus_coordinator = SimpleNamespace(
        package=lambda *, receipt: packages.append(receipt),
        open_archive=lambda path, origin, **kwargs: handoffs.append((path, origin, kwargs)),
    )
    jobs = NexusJobs(host, feature.tasks, lambda: OwnerRef("gui", "gui.nexus"), lambda: 3)
    facade = build_operation_plan_facade(SimpleNamespace(tasks=feature.tasks), RequestContext("gui"), parent=host)

    def evidence(project_id, version, sources, *, expected_revision, expected_variant_revision):
        assert (project_id, version, sources, expected_revision) == ("p", "v", ("src",), 2)
        assert expected_variant_revision == 5
        return (("src", "saved"),)

    def open_dialog(receipt=None, *, preferences=None):
        dialog = PackageDialog(
            host,
            jobs=jobs,
            preferences=preferences or NexusPreferences(),
            scope=lambda: scope,
            on_release=host.nexus_coordinator.open_archive,
            receipt=receipt,
            evidence=evidence,
        )
        dialog.resize(420, 400)
        dialog.show()
        return dialog

    yield SimpleNamespace(
        host=host,
        facade=facade,
        handoffs=handoffs,
        packages=packages,
        jobs=jobs,
        open_dialog=open_dialog,
    )
    jobs.close()
    host.close()
    feature.tasks.close()


@pytest.mark.parametrize("kind", ["plugin.sse", "json.dsd", "json.paratranz"])
def test_export_produces_only_eligible_actions_and_scoped_archive(desktop, qapp, tmp_path, kind):
    context = _context(tmp_path)
    context.active_project_id = "p"
    context.active_variant_id = "v"
    context.project_revision = 2
    context.active_slot.source_id = "src"
    target = tmp_path / ("Export.esp" if kind == "plugin.sse" else "结果.json")
    export = desktop.facade.begin_write(context, output_format=kind, target_path=str(target))
    export._confirm_button.click()
    _finish_export(export, qapp)
    buttons = [b for b in export._write_actions if b.text() == "打包汉化…"]
    if kind == "json.paratranz":
        assert not buttons
        export.close()
        return
    assert len(buttons) == 1
    buttons[0].click()
    dialog = desktop.open_dialog(desktop.packages[0])
    archive = tmp_path / "汉化.zip"
    dialog.path.setText(str(archive))
    _wait_until(dialog.build.isEnabled)
    layout = "Export.esp" if kind == "plugin.sse" else "SKSE/Plugins/DynamicStringDistributor/source-0.esp/结果.json"
    assert layout == dialog.preview.item(0, 0).text()
    dialog.build.click()
    _wait_until(dialog.release.isVisible)
    assert not desktop.handoffs
    with zipfile.ZipFile(archive) as reader:
        assert reader.namelist() == [layout]
        assert reader.read(layout) == target.read_bytes()
    dialog.release.click()
    _wait_until(lambda: bool(desktop.handoffs))
    [(path, origin, opts)] = desktop.handoffs
    assert path == archive
    assert opts == {"expected_sha256": OsPublishFilesystem().fingerprint(str(path)).sha256}
    assert origin.source_ids == ("src",)
    assert origin.source_evidence == (("src", "saved"),)
    assert origin.adapted_versions == (("src", "r"),)
    assert (origin.untranslated, origin.review) == (0, 0)
    assert (origin.scheme_id, origin.scheme_revision) == (None, "")


def test_same_filename_two_schemes_release_only_the_chosen_one(desktop, qapp, tmp_path):
    context = _context(tmp_path)
    context.active_project_id, context.active_variant_id = "p", "v"
    context.project_revision, context.variant_revision = 2, 5
    context.active_slot.source_id = "src"
    schemes = _schemes()
    export = desktop.facade.begin_write(context, export_schemes=schemes)
    for scheme_id, _ in schemes.choices:
        export._field_edits[PREFIX + scheme_id].setChecked(True)
    export._field_edits["scheme_directory"].setText(str(tmp_path / "out"))
    export._confirm_button.click()
    _finish_export(export, qapp)
    next(b for b in export._write_actions if b.text() == "打包汉化…").click()
    dialog = desktop.open_dialog(desktop.packages[0])
    assert dialog.inputs.table.rowCount() == 2 and not dialog.inputs.selected()
    dialog.path.setText(str(tmp_path / "B.zip"))
    dialog.inputs.table.item(1, 0).setCheckState(Qt.CheckState.Checked)
    _wait_until(dialog.build.isEnabled)
    dialog.build.click()
    _wait_until(dialog.release.isVisible)
    dialog.release.click()
    _wait_until(lambda: bool(desktop.handoffs))
    [(path, origin, _)] = desktop.handoffs
    assert (origin.scheme_id, origin.scheme_revision) == (schemes.choices[1][0], "1")
    with zipfile.ZipFile(path) as reader:
        content = reader.read("source-0.esp")
        assert content == (tmp_path / "out/方案 B/source-0.esp").read_bytes()
        assert content != (tmp_path / "out/方案 A/source-0.esp").read_bytes()


def test_partial_export_must_choose_successes_and_stale_scope_cannot_handoff(desktop, tmp_path, feature):
    context = _context(tmp_path, 2, invalid_last=True)
    result = _submit(feature, feature.feature.create_draft(context, True, {"output_directory": str(tmp_path / "out")}))
    assert result.outcome is OperationOutcome.PARTIAL
    action = package_action(
        result, current=lambda: False, package=desktop.host.nexus_coordinator.package, open_archive=None
    )
    action.run()
    dialog = desktop.open_dialog(desktop.packages[0])
    dialog.path.setText(str(tmp_path / "partial.zip"))
    assert dialog.inputs.table.rowCount() == 1
    assert not dialog.build.isEnabled() and not dialog.inputs.selected()
    dialog.inputs.table.setCurrentCell(0, 0)
    QTest.keyClick(dialog.inputs.table, Qt.Key.Key_Space)
    _wait_until(dialog.build.isEnabled)
    dialog.build.click()
    _wait_until(dialog.release.isVisible)
    dialog.release.click()
    assert "重新导出" in dialog.status.text()
    assert not desktop.handoffs
    dialog.close()


def test_handpicked_files_are_external_and_never_advance_the_active_project(desktop, tmp_path, monkeypatch):
    context = _context(tmp_path)
    source = context.active_slot.esp_path
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([source], ""))
    dialog = desktop.open_dialog()
    dialog.path.setText(str(tmp_path / "独立.7z"))
    dialog.choose.click()
    _wait_until(dialog.build.isEnabled)
    assert dialog.minimumSizeHint().width() <= 420
    dialog.build.click()
    _wait_until(dialog.release.isVisible)
    dialog.release.click()
    [(path, scope, _)] = desktop.handoffs
    assert path.is_file() and scope is None


def test_offline_picker_preview_and_return_to_edit_on_narrow_screen(desktop, tmp_path, monkeypatch, qapp):
    source = Path(_context(tmp_path).active_slot.esp_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(source)], ""))
    output = tmp_path / "翻译输出"
    dialog = desktop.open_dialog(preferences=NexusPreferences(output_dir=str(output), archive_format="zip"))
    dialog.resize(330, 510)
    assert dialog.choose.isVisible() and not dialog.build.isVisible()
    assert not dialog.inputs.isVisible() and not dialog.path.isVisible()
    QTest.keyClick(dialog.choose, Qt.Key.Key_Space)
    _wait_until(dialog.build.isEnabled)
    assert not dialog.choose.isVisible() and dialog.inputs.isVisible()
    assert dialog.preview.isVisible() and dialog.preview.item(0, 0).text() == source.name
    assert dialog.preview.item(0, 1).text()
    assert not dialog.inputs.resources.isVisible()
    path = Path(dialog.path.text())
    assert path.parent == output and path.suffix == ".zip"
    assert dialog.findChild(QScrollArea).horizontalScrollBar().maximum() == 0
    assert dialog.preview.mapTo(dialog, dialog.preview.rect().topLeft()).y() > dialog.inputs.height()
    dialog.resize(800, 390)
    qapp.processEvents()
    assert dialog.preview.mapTo(dialog, dialog.preview.rect().topLeft()).x() > dialog.inputs.width()
    dialog.build.click()
    _wait_until(dialog.release.isVisible)
    assert path.is_file() and not desktop.handoffs
    assert not dialog.build.isVisible() and not dialog.path.isVisible()
    assert dialog._saved_name.text() == path.name and dialog._saved_dir.text() == str(output)
    dialog.back.click()
    assert not dialog.release.isVisible() and dialog.inputs.isVisible()
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "添加文件…").click()
    _wait_until(dialog.build.isEnabled)
    assert dialog.inputs.table.rowCount() == 1
    assert Path(dialog.path.text()) == path
    dialog.close()


def test_dsd_needs_an_explicit_activation_plugin_before_preview(desktop, tmp_path, monkeypatch):
    patch = tmp_path / "汉化.json"
    patch.write_text('[{"form_id":"0x812|Base.esm","type":"NPC_ FULL","string":"守卫"}]', encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(patch)], ""))
    dialog = desktop.open_dialog()
    dialog.choose.click()
    name = dialog.inputs.table.cellWidget(0, 1)
    assert name.isVisible() and not name.text()
    assert not dialog.preview.isVisible() and not dialog.build.isEnabled()
    QTest.keyClicks(name, "Patch.esp")
    _wait_until(dialog.build.isEnabled)
    assert dialog.preview.item(0, 0).text() == "SKSE/Plugins/DynamicStringDistributor/Patch.esp/汉化.json"
    name.clear()
    assert not dialog.preview.isVisible() and not dialog.build.isEnabled()
    dialog.close()


def test_decline_overwrite_keeps_saved_copy_and_editor_open(desktop, tmp_path, monkeypatch):
    source = _context(tmp_path).active_slot.esp_path
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(source)], ""))
    questions = []

    def decline(*args):
        questions.append(args)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", decline)
    dialog = desktop.open_dialog()
    dialog.choose.click()
    target = tmp_path / "existing.zip"
    target.write_bytes(b"old")
    dialog.path.setText(str(target))
    _wait_until(dialog.build.isEnabled)
    dialog.build.click()
    _wait_until(dialog.build.isEnabled)
    assert len(questions) == 1 and str(target) in questions[0][2]
    assert questions[0][-1] == QMessageBox.StandardButton.No
    assert target.read_bytes() == b"old"
    assert dialog.inputs.isVisible() and not dialog.release.isVisible()
    dialog.close()


def test_late_preview_result_cannot_overwrite_new_selection_or_closed_window(desktop, tmp_path, monkeypatch):
    source = _context(tmp_path).active_slot.esp_path
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(source)], ""))
    calls = []

    def capture(title, work, done, failed, *, job_type):
        assert job_type == "nexus.package"
        calls.append((done, failed))
        return lambda: None

    monkeypatch.setattr(desktop.jobs, "submit", capture)
    dialog = desktop.open_dialog()
    dialog.choose.click()
    _wait_until(lambda: len(calls) == 1)
    dialog.inputs.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    calls[0][1]("文件已变化")
    assert not dialog.status.isVisible() and not dialog.build.isEnabled()
    dialog.inputs.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    _wait_until(lambda: len(calls) == 2)
    dialog.close()
    calls[1][0](None)
    assert not desktop.handoffs


def test_cancel_before_saving_does_not_start_a_late_write(desktop, tmp_path, monkeypatch):
    source = _context(tmp_path).active_slot.esp_path
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(source)], ""))
    dialog = desktop.open_dialog()
    dialog.choose.click()
    _wait_until(dialog.build.isEnabled)
    target = tmp_path / "译文 v1.2"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_, **_opts: (str(target), "7z (*.7z)"))
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "另存为…").click()
    assert Path(dialog.path.text()).name == "译文 v1.2.7z"
    calls = []

    def capture(title, work, done, failed, *, job_type):
        calls.append(done)
        return lambda: None

    monkeypatch.setattr(desktop.jobs, "submit", capture)
    dialog.build.click()
    assert dialog.stop.isVisible()
    dialog.stop.click()
    calls[0](False)
    assert len(calls) == 1
    assert "取消" in dialog.status.text() and dialog.build.isEnabled()
    assert not Path(dialog.path.text()).exists()
    dialog.close()


@pytest.mark.parametrize("outcome", list(OperationOutcome))
def test_fomod_handoff_uses_only_verified_published_archive(tmp_path, desktop, monkeypatch, outcome):
    path = tmp_path / "installer.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", b"config")
    original = path.read_bytes()
    digest = OsPublishFilesystem().fingerprint(str(path)).sha256
    report = SimpleNamespace(
        run_id="run",
        outcome=outcome,
        artifacts=(
            ArtifactRef("archive", "published-archive", str(path), digest),
            ArtifactRef("manifest", "publish-manifest", "local.json"),
        ),
        diagnostics=(Diagnostic("FOMOD_CHECK_FAILED", "清单写入失败"),)
        if outcome in {OperationOutcome.PARTIAL, OperationOutcome.FAILED}
        else (),
    )
    action = package_action(
        fomod_operation_result(report),
        current=None,
        package=None,
        open_archive=desktop.host.nexus_coordinator.open_archive,
    )
    if outcome in {OperationOutcome.FAILED, OperationOutcome.CANCELLED}:
        assert action is None
        return
    dialog = QDialog(desktop.host)
    buttons = QDialogButtonBox(dialog)
    button = add_package_action(buttons, SimpleNamespace(result_action=lambda *_: action), None, None)
    dialog.show()
    if outcome is OperationOutcome.PARTIAL:
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
        button.click()
        assert not desktop.handoffs and dialog.isVisible()
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    button.click()
    assert desktop.handoffs == [(Path(path), None, {"expected_sha256": digest})]
    assert path.read_bytes() == original
    report.artifacts = (ArtifactRef("unverified", "published-archive", str(path), digest, verified=False),)
    assert package_action(fomod_operation_result(report), current=None, package=None, open_archive=None) is None


def test_fomod_success_releases_the_modal_panel_before_navigating(tmp_path, desktop, monkeypatch):
    source = tmp_path / "installer.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", b"config")
    draft = fomod.FomodTaskDraft
    monkeypatch.setattr(fomod, "FomodTaskDraft", lambda *a, **k: replace(draft(*a, **k), workspace_root=str(tmp_path)))

    def run(spec, _):
        Path(spec.output_archive).write_bytes(source.read_bytes())
        digest = OsPublishFilesystem().fingerprint(spec.output_archive).sha256
        return SimpleNamespace(
            run_id=spec.run_id,
            outcome=OperationOutcome.COMPLETED,
            diagnostics=(),
            artifacts=(ArtifactRef("archive", "published-archive", spec.output_archive, digest),),
        )

    monkeypatch.setattr(production, "_fomod_engine_factory", lambda *a, **k: lambda *_: SimpleNamespace(run=run))
    panel = FomodPanel(SimpleNamespace(), desktop.host, operation_plan_facade=desktop.facade)
    panel.prefill_new_archive(str(source))
    panel.open()
    panel._run_btn.click()
    dialog = panel._plan_dialog
    dialog._preflight_button.click()
    _wait_until(dialog._confirm_button.isEnabled)
    dialog._confirm_button.click()
    _wait_until(lambda: not dialog._execution_running)
    assert panel.isVisible() and not desktop.handoffs
    button = next(b for b in dialog.findChildren(QPushButton) if b.text() == "发布预览")
    button.click()
    assert not panel.isVisible()
    assert len(desktop.handoffs) == 1


def test_replaced_output_during_preview_keeps_previous_archive(tmp_path, desktop, monkeypatch):
    source = Path(_context(tmp_path).active_slot.esp_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(source)], ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    dialog = desktop.open_dialog()
    path = tmp_path / "existing.zip"
    path.write_bytes(b"old")
    dialog.path.setText(str(path))
    dialog.choose.click()
    _wait_until(dialog.build.isEnabled)
    source.write_bytes(b"changed")
    dialog.build.click()
    _wait_until(dialog.build.isEnabled)
    assert "预览后有改动" in dialog.status.text()
    assert path.read_bytes() == b"old"
    assert not dialog.release.isVisible() and not desktop.handoffs
    dialog.close()
