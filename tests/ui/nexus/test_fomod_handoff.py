"""Verify that only a confirmed, reviewed FOMOD output can reach the release preview."""

from dataclasses import replace
import json
import os
from pathlib import Path
from types import SimpleNamespace
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox
import pytest

from transbridge.application.contracts import Diagnostic, OperationOutcome, OperationResult
from transbridge.application.fomod.models import ArtifactRef, FomodStageId, PipelineResult, StageResult
from transbridge.application.fomod.review import ReviewReport, ReviewRow
from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.application.nexus.fomod import FomodSummary
from transbridge.ui.nexus.package_receipt import package_action
from transbridge.ui.operations.fomod_result import fomod_operation_result
from transbridge.ui.operations.write_actions import add_package_action


@pytest.fixture
def report(tmp_path):
    output = tmp_path / "汉化.zip"
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", b"config")
    digest = OsPublishFilesystem().fingerprint(str(output)).sha256
    archive = ArtifactRef("archive", "published-archive", str(output), digest, attributes=(("run_id", "run"),))
    review = ReviewReport(
        rows=(
            ReviewRow("a", "plugin", "A.esp", "Secret text", "已确认译文", "manual"),
            ReviewRow("b", "xml", "info.xml", "title", source="keep"),
            ReviewRow("c", "xml", "info.xml", "description", source="failed"),
        ),
        images={"preview": b"private-image"},
        notices=("请先安装原 MOD。",),
        status="published",
    )
    return PipelineResult("run", "zh_CN", "cfg", OperationOutcome.COMPLETED, (), (archive,), (), review)


def _action(result, opened):
    return package_action(
        result,
        current=None,
        package=lambda **_: pytest.fail("A published FOMOD must not be repackaged"),
        open_archive=lambda path, origin, **kwargs: opened.append((path, origin, kwargs)),
    )


def _dialog(own_window, action):
    dialog = own_window(QDialog())
    buttons = QDialogButtonBox(dialog)
    button = add_package_action(buttons, SimpleNamespace(result_action=lambda *_: action), None, None)
    dialog.show()
    return dialog, button


def test_reviewed_archive_requires_one_explicit_click_and_carries_only_the_summary(report, own_window, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *_: pytest.fail("Unexpected second confirmation"))
    result = OperationResult.from_dict(json.loads(json.dumps(fomod_operation_result(report).to_dict())))
    result.value["fomod_summary"] = "界面文案与发布资格无关"
    opened = []
    dialog, button = _dialog(own_window, _action(result, opened))
    assert button.isVisible() and button.text() == "确认并前往 Nexus 发布中心"
    assert not opened and not button.autoDefault()
    QTest.keyClick(button, Qt.Key.Key_Space)
    assert not dialog.isVisible()
    [(path, origin, options)] = opened
    assert path == Path(report.artifacts[0].location) and origin is None
    assert options["expected_sha256"] == report.artifacts[0].fingerprint
    summary = options["fomod"]
    assert isinstance(summary, FomodSummary)
    assert summary.scope == "all" and not summary.partial
    assert summary.notices == ("请先安装原版 Mod。",)
    assert summary.plugins.translated == 1
    assert (summary.xml.total, summary.xml.kept, summary.xml.untranslated, summary.xml.failed) == (2, 1, 1, 1)
    assert "private-image" not in repr(result.value) and "Secret text" not in repr(result.value)


def test_leaving_the_result_without_confirming_does_not_open_preview(report, own_window):
    opened = []
    dialog, _ = _dialog(own_window, _action(fomod_operation_result(report), opened))
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert not dialog.isVisible() and not opened


def test_partial_archive_can_only_continue_after_reviewing_the_warning(report, own_window, monkeypatch):
    diagnostic = Diagnostic("FOMOD_CHECK_FAILED", "清单写入失败")
    stage = StageResult(FomodStageId.PUBLISH, OperationOutcome.PARTIAL, report.artifacts, (diagnostic,))
    result = fomod_operation_result(
        replace(report, outcome=OperationOutcome.PARTIAL, stages=(stage,), diagnostics=(diagnostic,))
    )
    opened = []
    dialog, button = _dialog(own_window, _action(result, opened))
    answers = iter([QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes])

    def question(_parent, title, warning, _buttons, default):
        assert title == "核对安装包" and "Nexus 发布中心" in warning
        assert "部分" in warning and default == QMessageBox.StandardButton.No
        return next(answers)

    monkeypatch.setattr(QMessageBox, "question", question)
    button.click()
    assert not opened and dialog.isVisible()
    button.click()
    assert not dialog.isVisible() and len(opened) == 1
    assert opened[0][2]["fomod"].partial


@pytest.mark.parametrize("status", ["analysis", "review", "unknown"])
def test_unpublished_review_cannot_fall_back_to_legacy_action_even_with_a_published_artifact(report, status):
    result = fomod_operation_result(replace(report, review=replace(report.review, status=status)))
    result.value.update(archive_sha256=report.artifacts[0].fingerprint, fomod_summary="已生成安装包")
    assert _action(result, []) is None


@pytest.mark.parametrize("kind", ["plugin", "xml", "pair"])
def test_unresolved_review_cannot_be_bypassed_by_a_published_status(report, kind):
    review = replace(report.review, rows=(ReviewRow("a", kind, "A.esp", "text", source="conflict"),))
    result = fomod_operation_result(replace(report, review=review))
    assert _action(result, []) is None


@pytest.mark.parametrize("orphaned", [True, False])
def test_missing_or_conflicting_upstream_review_is_not_an_old_archive(report, orphaned):
    mixed = SimpleNamespace(
        outcome=report.outcome,
        artifacts=report.artifacts,
        run_id=report.run_id,
        review=None if orphaned else report.review,
        fomod_status="published" if orphaned else "review",
        diagnostics=(),
    )
    result = fomod_operation_result(mixed)
    assert "archive_sha256" not in result.value
    assert _action(result, []) is None


@pytest.mark.parametrize("outcome", [OperationOutcome.FAILED, OperationOutcome.CANCELLED])
def test_stopped_run_cannot_expose_an_archive_even_if_a_stale_result_contains_one(report, outcome):
    failed = SimpleNamespace(
        outcome=outcome,
        artifacts=report.artifacts,
        run_id=report.run_id,
        review=report.review,
        diagnostics=(Diagnostic("FOMOD_CHECK_FAILED", "清单写入失败"),) if outcome is OperationOutcome.FAILED else (),
    )
    result = fomod_operation_result(failed)
    assert not result.artifact_refs and _action(result, []) is None


@pytest.mark.parametrize(
    "issue",
    ["no_archive", "staging", "unverified", "missing_digest", "invalid_digest", "multiple", "mixed", "other_run"],
)
def test_missing_or_ambiguous_evidence_is_never_actionable(report, issue):
    first = report.artifacts[0]
    second = replace(first, artifact_id="other", location="other.zip")
    artifacts = {
        "no_archive": (),
        "staging": (replace(first, kind="staged-archive"),),
        "unverified": (replace(first, verified=False),),
        "missing_digest": (replace(first, fingerprint=None),),
        "invalid_digest": (replace(first, fingerprint="z" * 64),),
        "multiple": (first, second),
        "mixed": (first, replace(second, verified=False)),
        "other_run": (replace(first, attributes=(("run_id", "other"),)),),
    }[issue]
    result = fomod_operation_result(replace(report, artifacts=artifacts))
    assert _action(result, []) is None


def test_legacy_and_new_fields_are_not_interchangeable(report):
    result = fomod_operation_result(report)
    original = result.value
    for missing in ("fomod", "fomod_status", "archive_sha256"):
        incomplete = {key: value for key, value in original.items() if key != missing}
        assert _action(replace(result, value=incomplete), []) is None
    for invalid in (None, {}, dict(original["fomod"], partial=True)):
        assert _action(replace(result, value=dict(original, fomod=invalid)), []) is None
    legacy = fomod_operation_result(replace(report, review=None))
    assert _action(legacy, []).label == "发布预览"
    for extra in ({"fomod_status": "published"}, {"review": report.review}, {"archive_sha256": "invalid"}):
        assert _action(replace(legacy, value={**legacy.value, **extra}), []) is None
