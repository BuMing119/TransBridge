from types import SimpleNamespace

from PyQt6.QtTest import QSignalSpy
from PyQt6.QtWidgets import QApplication

from tests.plugin_fixtures import write_plugin
from transbridge.ui.context import AppContext
from transbridge.ui.workbench.step1 import Step1SourceWidget


def test_batch_parse_keeps_successes_and_starts_the_next_batch_empty(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("transbridge.ui.context.ParatranzConfig.create_or_load", lambda: SimpleNamespace(token=""))
    first = str(write_plugin(tmp_path / "first.esp", [(0x800, "EDID", "Original")]))
    last = str(write_plugin(tmp_path / "empty.esp", []))
    missing = str(tmp_path / "missing.esp")
    context = AppContext()
    view = Step1SourceWidget(context)
    finished = QSignalSpy(view.parse_finished)
    try:
        view._source_view.esp_paths = [first, missing, last]
        view._parse_btn.click()
        assert finished.wait(5000)
        assert tuple(context.slots) == (first, last)
        assert context.active_key == last
        assert len(context.collection) == 0
        assert finished[0][0] is context.collection
        assert context.active_slot.strings_lang == view._strings_lang.currentText()
        assert view._status_lbl.text() == "批量解析完成：成功 2 个，失败 1 个"

        view._new_btn.click()
        view._source_view.esp_paths = [missing, str(tmp_path / "missing2.esp")]
        view._parse_btn.click()
        assert finished.wait(5000)
        assert tuple(context.slots) == (first, last)
        assert context.active_key == last
        assert finished[1][0] is context.collection
        assert view._status_lbl.text() == "批量解析完成：成功 0 个，失败 2 个"
    finally:
        view.close()
        context.close_projection()
        app.processEvents()
