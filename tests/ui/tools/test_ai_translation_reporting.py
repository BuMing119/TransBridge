from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from transbridge.ai_translator.report_history import parse_report_filename
from transbridge.ai_translator.translator import TranslationResult
from transbridge.application.translation import build_translation_report_snapshot
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.paratranz.config_manager import LLMConfig
from transbridge.ui.tools.ai_translator.reporting import render_translation_report
from transbridge.ui.tools.ai_translator.result_presenter import PolishApplySummary, ResultPresenter


def _result_with_snapshot() -> TranslationResult:
    entry = TranslationEntry(
        id="entry-1",
        key="ENTRY:1",
        original="Source",
        translation="译文",
        stage=2,
        context="INFO:FULL",
    )
    result = TranslationResult(success_count=1)
    result.post_process_result = build_translation_report_snapshot(
        result,
        [entry],
        run_id="ui-report-run",
        cancelled=False,
    )
    return result


def test_background_renderer_persists_all_formats_from_one_snapshot(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(LLMConfig, "get_ai_translator_dir", staticmethod(lambda _stem: str(tmp_path)))
    snapshot = _result_with_snapshot().post_process_result

    report = render_translation_report(snapshot, "Plugin")

    assert report.diagnostics == ()
    assert report.excel_path is not None
    assert {Path(path).suffix for path in report.paths} == {".json", ".csv", ".xlsx"}
    assert all(Path(path).is_file() for path in report.paths)
    assert parse_report_filename(Path(report.excel_path).name)["mode"] == "AI 翻译"


def test_polish_presenter_builds_snapshot_with_explicit_decisions() -> None:
    entry = TranslationEntry(
        id="entry-rejected",
        key="ENTRY:REJECTED",
        original="Source",
        translation="旧译文",
        stage=1,
        context="INFO:FULL",
    )
    result = SimpleNamespace(
        original_translation="旧译文",
        polished_translation="候选译文",
        confidence=0.0,
        changes=[{"aspect": "style", "before": "旧", "after": "候选"}],
        note="用户选择保留原译文",
        needs_arbitration=False,
    )
    report = ResultPresenter.build_polish_report(
        {entry.id: result},
        [entry],
        PolishApplySummary(0, 1, 0, rejected_entry_ids=(entry.id,)),
        polish_level="moderate",
        esp_path="Plugin.esp",
    )

    assert report.snapshot.schema == "transbridge.polish-report.v1"
    assert report.snapshot.run_spec_summary["polish_counts"] == {"accepted": 0, "rejected": 1, "failed": 0}
    assert dict(report.snapshot.candidates[0].report_details)["result_status"] == "rejected"


def test_history_parser_recognizes_canonical_polish_reports() -> None:
    parsed = parse_report_filename("polish-report-0123456789abcdef.xlsx")
    mixed = parse_report_filename("mixed-report-fedcba9876543210.xlsx")

    assert parsed["mode"] == "润色"
    assert mixed["mode"] == "混合"


def test_polish_presenter_does_not_swallow_snapshot_errors(monkeypatch) -> None:
    import transbridge.ui.tools.ai_translator.result_presenter as presenter_module

    monkeypatch.setattr(
        presenter_module,
        "build_polish_report_snapshot",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("snapshot failed")),
    )

    with pytest.raises(RuntimeError, match="snapshot failed"):
        ResultPresenter.build_polish_report(
            {},
            [],
            PolishApplySummary(0, 0, 0),
            polish_level="moderate",
            esp_path=None,
        )
