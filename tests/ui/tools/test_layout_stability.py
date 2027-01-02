from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QSizePolicy, QWidget
import pytest

from tests.ui.tools.ai_read_projection_support import wait_for
from transbridge.infra.llm_request_config import TRANSLATION_OUTPUT_TOKENS
from transbridge.ui.tools.ai_translator._llm_log_viewer import _LLMLogViewer
from transbridge.ui.tools.ai_translator.config_view import AITranslatorView


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _assert_horizontal_stable(qapp, widget, action_widget, mutate, *, width: int) -> None:
    widget.resize(width, max(300, widget.sizeHint().height()))
    widget.show()
    qapp.processEvents()
    before = (widget.minimumSizeHint().width(), action_widget.x(), action_widget.width())

    mutate()
    qapp.processEvents()

    assert (widget.minimumSizeHint().width(), action_widget.x(), action_widget.width()) == before
    widget.close()


class _Callbacks:
    def __getattr__(self, _name):
        return lambda *_args, **_kwargs: None


def test_output_token_zero_documents_automatic_limits_for_each_provider(qapp) -> None:
    parent = QWidget()
    view = AITranslatorView(parent, _Callbacks())

    view._output_tokens_spin.setValue(0)

    assert view._output_tokens_spin.specialValueText() == "自动"
    hint = view._output_tokens_spin.toolTip()
    assert f"Anthropic 使用 {TRANSLATION_OUTPUT_TOKENS:,} Token" in hint
    assert "OpenAI 兼容服务使用服务端默认值" in hint
    parent.close()


def test_ai_footer_long_reason_does_not_move_start_button(qapp) -> None:
    parent = QWidget()
    view = AITranslatorView(parent, _Callbacks())
    text = "运行条件失败：" + "超长原因" * 200

    def mutate() -> None:
        view.controls.preflight_label.set_full_text(text)
        view.controls.preflight_label.setToolTip(text)
        view.controls.preflight_label.setAccessibleDescription(text)

    _assert_horizontal_stable(qapp, parent, view.controls.start_btn, mutate, width=680)
    assert view.controls.preflight_label.toolTip() == text
    assert view.controls.preflight_label.accessibleDescription() == text


def test_ai_scope_estimates_wrap_inside_horizontal_scroll_free_view(qapp) -> None:
    parent = QWidget()
    view = AITranslatorView(parent, _Callbacks())

    for label in (view.controls.estimate_lbl, view.controls.mixed_estimate_lbl):
        label.setText("预计：" + "很长的完整范围估算；" * 100)
        assert label.wordWrap()
        assert label.sizePolicy().horizontalPolicy() is QSizePolicy.Policy.Ignored
        assert label.heightForWidth(320) > label.fontMetrics().height()

    parent.close()


def test_log_viewer_long_path_keeps_toolbar_stable(qapp) -> None:
    short = _LLMLogViewer("C:/logs")
    long_path = "C:/" + "/very-long-directory" * 200
    long = _LLMLogViewer(long_path)
    short.resize(900, 640)
    long.resize(900, 640)
    short.show()
    long.show()
    qapp.processEvents()

    assert long.minimumSizeHint().width() == short.minimumSizeHint().width()
    assert long._refresh_btn.x() == short._refresh_btn.x()
    assert long._path_label.full_text == long_path
    assert long._path_label.toolTip() == long_path
    short.close()
    long.close()


def test_llm_log_viewer_refreshes_list_manually_and_loads_only_selection(qapp, tmp_path: Path) -> None:
    (tmp_path / "proofread_call_001.log").write_text("first log", encoding="utf-8")
    (tmp_path / "workflow.log").write_text("workflow log", encoding="utf-8")
    viewer = _LLMLogViewer(str(tmp_path))
    viewer.show()
    wait_for(lambda: viewer._text_edit.toPlainText() == "workflow log")

    assert viewer._log_selector.count() == 2
    assert viewer._text_edit.toPlainText() == "workflow log"

    viewer._log_selector.setCurrentIndex(0)
    wait_for(lambda: viewer._text_edit.toPlainText() == "first log")
    assert viewer._text_edit.toPlainText() == "first log"

    (tmp_path / "proofread_call_002.log").write_text("second log", encoding="utf-8")
    qapp.processEvents()
    assert viewer._log_selector.count() == 2

    viewer._refresh_btn.click()
    wait_for(lambda: viewer._log_selector.count() == 3)
    assert viewer._log_selector.count() == 3
    assert viewer._text_edit.toPlainText() == "first log"
    viewer.close()
