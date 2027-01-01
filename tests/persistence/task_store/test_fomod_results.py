"""FOMOD evidence survives the temporary extraction, but not deletion of its task."""

from dataclasses import replace

import pytest

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, OperationOutcome
from transbridge.application.fomod import ArtifactRef, PipelineResult
from transbridge.application.fomod.review import ReviewOptions, ReviewReport, ReviewRow, ReviewSession
from transbridge.application.tasks import OwnerRef
from transbridge.persistence.task_store import TaskStore, TaskStoreError


def sample_report(run_id="one", archive="out.zip"):
    plugin = ReviewRow("1", "plugin", "Red.esp", "Sword", "剑", "manual", identity="FULL:800")
    xml = ReviewRow("2", "xml", "fomod/info.xml", "Name", "名称", "old", identity="name")
    return PipelineResult(
        run_id,
        "zh_CN",
        "config",
        OperationOutcome.COMPLETED,
        (),
        (ArtifactRef("published_archive", "published-archive", archive),),
        (Diagnostic("SAMPLE", "private diagnostic details", DiagnosticSeverity.WARNING),),
        ReviewReport(
            rows=(
                plugin,
                xml,
                replace(plugin, key="3", identity="FULL:900", trusted=False, candidates=("猜测",)),
                replace(xml, key="4", identity="Description", source="ai"),
                replace(plugin, key="5", identity="other", stage=2),
                replace(xml, key="6", identity=""),
            ),
            status="published",
            images={"big.png": b"private-image"},
            inputs=("private-input",),
            diff=(("added", 3),),
        ),
    )


def test_fomod_evidence_survives_without_project_or_archive(tmp_path):
    task_root = tmp_path / "tasks"
    owner = OwnerRef("user", "gui")
    report = sample_report()
    TaskStore(task_root).fomod().save(owner, report, new_archive="private_parent/data.zip")
    store = TaskStore(task_root)
    history = store.fomod()
    (summary,) = history.list(owner, game="skyrimse", source_locale="english", target_locale="zh-CN")
    assert summary.archive_name == "data.zip" and summary.reusable_count == 2
    result = history.load(owner, "one")
    assert result.report.rows == report.review.rows
    assert result.report.diff == (("added", 3),)
    assert result.diagnostics == ("SAMPLE",)
    assert result.baseline == report.review.rows[:2]
    assert not result.report.inputs and not result.report.images
    data = store.path.read_bytes()
    assert b"private" not in data
    session = ReviewSession(ReviewOptions(history=result.baseline))
    changed = replace(result.baseline[0], original="Longsword", translation="", source="pending")
    assert session.resolve(changed).source == "changed"
    same = replace(changed, original="Sword")
    assert session.resolve(same).translation == "剑"
    assert not session.resolve(replace(same, path="Blue.esp")).translation
    assert not history.list(owner, source_locale="french")
    assert not history.list(owner, target_locale="zh_TW")
    assert not history.list(owner, game="other")


def test_history_scope_immutability_and_removal(tmp_path):
    owner = OwnerRef("first", "gui", "project", "variant", "session")
    manager = OwnerRef("controller", "gui", permissions=frozenset({"tasks:manage"}))
    store = TaskStore(tmp_path / "store")
    history = store.fomod()
    output = tmp_path / "published.zip"
    output.write_bytes(b"untouched")
    report = sample_report(archive=str(output))
    assert not history.list(owner) and not store.path.exists()
    history.save(owner, report, new_archive="input.7z")
    history.save(owner, report, new_archive="input.7z")
    assert history.contains(manager, report.run_id)
    assert history.load(manager, "one").output_archive == str(output)
    for intruder in (
        replace(owner, owner_id="other"),
        replace(owner, project_id=None),
        replace(owner, variant_id=None),
        replace(owner, session_id="new"),
        replace(owner, entrypoint="cli"),
    ):
        assert not history.contains(intruder, "one") and not history.list(intruder)
        with pytest.raises(TaskStoreError):
            history.load(intruder, "one")
        with pytest.raises(TaskStoreError):
            history.save(intruder, report, new_archive="input.7z")
    with pytest.raises(TaskStoreError):
        history.save(owner, replace(report, review=ReviewReport()), new_archive="input.7z")
    assert history.load(manager, "one").report.rows == report.review.rows
    store.recovery().delete("one")
    assert not history.contains(manager, "one")
    assert not history.list(manager)
    with pytest.raises(TaskStoreError):
        history.save(owner, report, new_archive="input.7z")
    assert output.read_bytes() == b"untouched"
