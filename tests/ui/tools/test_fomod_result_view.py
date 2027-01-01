"""Visual progress and navigation on the FOMOD results page."""

from dataclasses import replace

from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QMessageBox

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from tests.ui.tools.smart_assistant.test_theme_migration import _snapshot
from transbridge.application.fomod.review import ReviewReport, ReviewRow
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.tools.fomod.result_view import ResultView

_SWORD = ReviewRow("1", "plugin", "Weapons.esp", "Sword", "剑", "old")


def test_progress_distinguishes_confirmation_and_failure_from_finished_translations(layout_app, own_window):
    rows = (
        _SWORD,
        replace(_SWORD, key="2", source="changed"),
        replace(_SWORD, key="3", source="failed", translation=""),
        replace(_SWORD, key="4", kind="xml", source="keep", translation=""),
        replace(_SWORD, key="5", kind="pair", source="manual"),
    )
    page = own_window(ResultView())
    page.resize(850, 435)
    selected = []
    page.filter_requested.connect(selected.append)
    page.show_report(ReviewReport(rows, notices=("需要原版",)), "ignored.zip")
    page.show()
    settle_layout(layout_app)
    assert page.bar.maximum() == 4 and page.bar.value() == 1
    assert page.percent.text() == "25%"
    assert page.open_directory.isHidden()
    assert page.verticalScrollBar().maximum() == 0
    assert len(page._choices) == 6
    for button in page._choices:
        button.click()
    assert set(selected) == {"pair", "changed", "failed", "notices", "keep", "old"}
    report = ReviewReport(
        (_SWORD,) * 4997 + (rows[1],) * 3,
        status="analysis",
        diff=(("added", 3), ("removed", 0)),
        files=({"action": "keep"}, {"action": "strip"}),
    )
    page.show_report(report)
    settle_layout(layout_app)
    assert page.percent.text() == "99.94%"
    assert len(page._choices) == 3
    assert "新增 3" in page.diff.text() and "删除" not in page.diff.text()
    page._choices[-1].click()
    assert selected[-1] == "files"
    assert "预览" in page.status.text()


def test_folder_action_only_available_for_a_published_archive(layout_app, own_window, tmp_path, monkeypatch):
    page = own_window(ResultView())
    page.resize(460, 420)
    path = tmp_path / ("A long translated archive name " * 4 + ".zip")
    report = ReviewReport((_SWORD,), status="published", scope="plugins")
    page.show_report(report, str(path))
    page.show()
    apply_layout_font(page, _snapshot(ThemeScheme.DARK, 1), 14)
    settle_layout(layout_app)
    assert page.title.full_text == path.name and path.name in page.title.toolTip()
    assert page.title.width() > 0 and page.title.width() < page.viewport().width()
    assert page.open_directory.isVisible()
    assert page.horizontalScrollBar().maximum() == 0
    assert page.scope.text() == "仅插件" and page.percent.text() == "100%"
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    page.open_directory.click()
    assert opened == [tmp_path.as_posix()]
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args))
    page.show_report(report, str(tmp_path / "removed" / "output.zip"))
    page.open_directory.click()
    assert len(errors) == 1 and len(opened) == 1
    page.show_report(ReviewReport(status="analysis"), str(path))
    settle_layout(layout_app)
    assert page.open_directory.isHidden()
    assert page.bar.isHidden() and page.percent.isHidden()
    assert not page._choices
    assert "没有" in page.numbers.text()
