# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from dataclasses import asdict, replace
import json
from pathlib import Path

import pytest

from transbridge.application.fomod.review import ReviewReport, ReviewRow, ReviewSession
from transbridge.application.nexus.fomod import FomodCoverage, FomodSummary, build_summary, from_dict
from transbridge.fomod.plugin_migration import choose_pairs
from transbridge.fomod.plugin_pairing import PluginPair

_EMPTY = FomodCoverage(0, 0, 0, 0, 0)
_INSTALL = "请先安装原版 Mod。"


def _row(source: str, kind: str = "plugin", translation: str = "") -> ReviewRow:
    return ReviewRow(f"{kind}:{source}", kind, "private.esp", "private text", translation, source)


@pytest.mark.parametrize("scope", ["plugins", "xml", "all"])
def test_counts_only_included_fields_and_never_double_counts_failures(scope):
    translated = ("manual", "old", "history", "dictionary", "ai")
    report = ReviewReport(
        rows=(
            *(_row(source, translation="private translation") for source in translated),
            _row("keep"),
            _row("pending"),
            _row("failed"),
            _row("old", "xml"),  # No usable legacy translation.
            _row("skipped", "xml"),
            _row("failed", "xml"),
            _row("keep", "xml"),
        ),
        status="published",
        scope=scope,
    )
    summary = build_summary(report, partial=True)
    plugins = FomodCoverage(8, 5, 1, 2, 1) if scope != "xml" else _EMPTY
    xml = FomodCoverage(4, 0, 1, 3, 1) if scope != "plugins" else _EMPTY
    assert summary == FomodSummary(scope, plugins, xml, partial=True)
    assert summary.untranslated == plugins.untranslated + xml.untranslated
    assert summary.failed == plugins.failed + xml.failed


@pytest.mark.parametrize(
    "report",
    [
        ReviewReport(status="analysis"),
        ReviewReport(status="review"),
        ReviewReport(status="published", scope="invalid"),
        ReviewReport(status="published", rows=(_row("inferred"),)),
        ReviewReport(status="published", rows=(_row("changed", "xml"),)),
        ReviewReport(status="published", rows=(_row("conflict", "pair"),)),
        ReviewReport(status="published", rows=(_row("pending", "pair"),)),
        ReviewReport(status="published", rows=(_row("manual", "pair", "obsolete.esp"),)),
        ReviewReport(status="published", rows=(_row("keep", "pair", "obsolete.esp"),)),
        ReviewReport(status="published", rows=(_row("unknown", "plugin", "private"),)),
        ReviewReport(status="published", rows=(_row("pending", "unknown"),)),
    ],
)
def test_only_finalized_reviews_can_enter_the_release_preview(report):
    assert build_summary(report) is None


@pytest.mark.parametrize("action, selection", [("use", "old.esp"), ("keep", "")])
def test_real_plugin_pair_decisions_are_checked_but_never_counted_as_translations(action, selection):
    new, old = Path("new"), Path("old")
    pairs = (
        PluginPair("same.esp", new / "same.esp", old / "same.esp"),
        PluginPair("added.esp", new / "added.esp"),
        PluginPair("renamed.esp", new / "renamed.esp", alternatives=("old.esp", "another.esp")),
    )
    initial = ReviewSession()
    assert tuple(choose_pairs(pairs, old, initial)) == pairs[:2]
    unresolved = initial.report()
    (row,) = unresolved.rows
    assert build_summary(unresolved) is None
    assert build_summary(replace(unresolved, status="published")) is None

    final = ReviewSession(unresolved.resume((row.decide(action, selection),)))
    choices = tuple(choose_pairs(pairs, old, final))
    assert choices[-1].old == (old / selection if selection else None)
    report = final.report()
    (resolved,) = report.rows
    assert resolved.candidates == row.candidates
    assert resolved.translation == selection
    assert build_summary(report) == FomodSummary("all", _EMPTY, _EMPTY)
    if selection:
        stale = replace(resolved, candidates=("another.esp",))
        assert build_summary(replace(report, rows=(stale,))) is None


def test_release_record_projects_only_bounded_issue_categories_and_counts():
    report = ReviewReport(
        rows=(replace(_row("manual", "xml", "private translation"), image="private.png"),),
        status="published",
        files=({"path": "private.esp"},),
        images={"private.png": b"private"},
        inputs=("private",),
        notices=(
            "请先安装原 MOD。汉化包未包含 private.esp 等 1 项内容。",
            "已跳过无法读取的旧插件 private.esp（ValueError）",
            "private.xml 历史文件无法读取，已跳过（OSError）",
            "无法读取预览图 private.png（OSError）",
            "https://private.test/file?key=private",
            *(f"private-{i}.xml 有多个历史文件，已跳过旧译" for i in range(100)),
        ),
    )
    summary = build_summary(report)
    assert summary.notices == (
        _INSTALL,
        "有旧插件无法读取，已跳过旧译。",
        "部分安装界面的旧译未能沿用。",
        "部分预览图无法读取。",
        "还有其他提示，请查看安装包的审校结果。",
    )
    data = asdict(summary)
    encoded = json.dumps(data, ensure_ascii=False)
    assert "private" not in encoded
    assert from_dict(data) == from_dict(json.loads(encoded)) == summary


@pytest.mark.parametrize(
    "changes",
    [
        {"scope": "plugins"},
        {"scope": "xml"},
        {"scope": "unknown"},
        {"scope": []},
        {"partial": 1},
        {"plugins": None},
        {"xml": {"total": 0}},
        {"extra": "private"},
        {"notices": _INSTALL},
        {"notices": [_INSTALL, _INSTALL]},
        {"notices": ["private"]},
        {"notices": [["private"]]},
    ],
)
def test_corrupt_or_unexpected_record_fields_are_rejected(changes):
    one = FomodCoverage(1, 0, 1, 0, 0)
    data = asdict(FomodSummary("all", one, one))
    with pytest.raises(ValueError):
        from_dict(data | changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"translated": True},
        {"kept": 0.0},
        {"untranslated": "0"},
        {"total": 0},
        {"failed": -1},
        {"failed": 1},
        {"path": "private"},
    ],
)
def test_invalid_coverage_is_rejected(changes):
    data = asdict(FomodSummary("plugins", FomodCoverage(1, 1, 0, 0, 0), _EMPTY))
    data["plugins"].update(changes)
    with pytest.raises(ValueError):
        from_dict(data)
