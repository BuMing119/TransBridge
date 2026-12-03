"""Committed page input and responsive controls in the two management filters."""

from types import SimpleNamespace

from PyQt6.QtCore import QDate, QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton
import pytest

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from tests.ui.test_paratranz_panel_polish import _Context, _Worker
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemeService
from transbridge.ui.paratranz import contribution_tab, terms_tab


@pytest.mark.parametrize("kind", ["terms", "contribution"])
@pytest.mark.parametrize("mode", [ThemeMode.LIGHT, ThemeMode.DARK])
def test_committed_page_requests_once_at_500px_and_14pt(layout_app, monkeypatch, kind, mode):
    module, tab_type = (
        (terms_tab, terms_tab.TermsTab) if kind == "terms" else (contribution_tab, contribution_tab.ContributionTab)
    )
    calls = []

    def fetch(project, **criteria):
        calls.append((project, criteria))
        return {"rowCount": 100000, "data": []}

    api_name = "ParatranzTermsAPI" if kind == "terms" else "ParatranzScoresAPI"
    monkeypatch.setattr(module, api_name, lambda **kwargs: SimpleNamespace(list_terms=fetch, get_scores=fetch))
    monkeypatch.setattr(module, "ApiWorker", _Worker)
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=mode, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    service.start()
    ctx = _Context()
    tab = tab_type(ctx)
    apply_layout_font(tab, service.snapshot(), 14)
    tab.resize(500, 480)
    tab.show()
    try:
        ctx.select({"id": 7})
        tab._workers[-1].complete()
        settle_layout(layout_app)
        assert tab.width() == 500
        assert tab._page_spin.font().pointSizeF() == 14
        assert len(calls) == 1 and calls[0][1]["page"] == 1
        if kind == "contribution":
            assert calls[0][1]["start"] is None and calls[0][1]["end"] is None
            tab._start_enabled.click()
            tab._end_enabled.click()
            tab._start_date.setDate(QDate(2025, 1, 2))
            tab._end_date.setDate(QDate(2025, 12, 31))
            tab._uid_input.setText("1234")
            tab._op_combo.setCurrentIndex(tab._op_combo.findData("edit"))
            for date in (tab._start_date, tab._end_date):
                assert date.width() >= date.sizeHint().width()
            action = next(b for b in tab.findChildren(QPushButton) if b.text() == "查询")
            controls = (tab._start_date, tab._end_date, tab._op_combo, tab._lbl_count, tab._lbl_total_scores)
            summary_positions = tuple(label.pos() for label in (tab._lbl_count, tab._lbl_total_scores))
            tab._lbl_count.setText("条数：999999")
            tab._lbl_total_scores.setText("总贡献值：-9999999999.99")
            settle_layout(layout_app)
            assert tuple(label.pos() for label in (tab._lbl_count, tab._lbl_total_scores)) == summary_positions
            for label in (tab._lbl_count, tab._lbl_total_scores):
                assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
        else:
            action = tab._jump_btn
            controls = (tab._prev_btn, tab._next_btn, tab._page_label)
        for control in (*controls, tab._page_spin, action):
            assert tab.rect().contains(control.rect().translated(control.mapTo(tab, QPoint())))
        for page, by_keyboard in [(123, True), (42, False)]:
            initial = len(tab._workers)
            tab._page_spin.setFocus()
            tab._page_spin.selectAll()
            QTest.keyClicks(tab._page_spin, str(page))
            assert len(tab._workers) == initial
            assert tab._page_spin.value() != page
            if by_keyboard:
                QTest.keyClick(tab._page_spin, Qt.Key.Key_Return)
            else:
                QTest.mouseClick(action, Qt.MouseButton.LeftButton)
            settle_layout(layout_app)
            assert len(tab._workers) == initial + 1
            tab._workers[-1].complete()
            assert calls[-1][0] == 7 and calls[-1][1]["page"] == page
        if kind == "contribution":
            assert calls[-1][1]["start"] == "2025-01-02T00:00:00Z"
            assert calls[-1][1]["end"] == "2025-12-31T23:59:59Z"
            assert calls[-1][1]["uid"] == 1234 and calls[-1][1]["operation"] == "edit"
        else:
            for button, page in [(tab._prev_btn, 41), (tab._next_btn, 42)]:
                initial = len(tab._workers)
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                assert len(tab._workers) == initial + 1
                tab._workers[-1].complete()
                assert calls[-1] == (7, {"page": page, "page_size": 50})
    finally:
        tab.close()
        tab.deleteLater()
        service.close()
