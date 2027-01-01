"""FOMOD update fixtures exercising the real archive, parsing, review, and publication boundaries."""

from pathlib import Path
from types import SimpleNamespace
import zipfile

import httpx
import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import RequestContext
from transbridge.application.fomod import runtime
from transbridge.application.fomod.review import ReviewOptions
from transbridge.application.io import Provenance
from transbridge.application.io.mutation import ChangeSet, EntryPatch
from transbridge.application.tasks import TaskCleanupFailed
from transbridge.fomod.personal_dictionary import save_personal
from transbridge.fomod.pipeline import FomodPipeline
from transbridge.parser.plugin_parser import PluginParser


def _archive(root, name, titles, plugins=("Sample.esp",)):
    path = root / (name + ".zip")
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", "<config/>")
        for plugin in plugins:
            esp = write_plugin(root / plugin, [(0x800 + i, f"Record{i}", text) for i, text in enumerate(titles)])
            archive.write(esp, plugin)
    return str(path)


def _texts(output, plugin="Sample.esp"):
    with zipfile.ZipFile(output) as archive:
        readback = archive.extract(plugin, output.parent / "readback")
    return [entry.original for entry in PluginParser().parse_plugin(Path(readback))]


def _run(root, new, **options):
    return FomodPipeline(dictionary_base_dir=root / "tm").run(
        new, str(root / "out.zip"), target_lang="zh_CN", ai_enabled=False, **options
    )


def test_two_real_plugins_require_one_decision_then_both_are_written(tmp_path):
    names = ("Blue.esp", "Red.esp")
    new = _archive(tmp_path, "new", ["Iron Sword"], names)
    old = _archive(tmp_path, "translated", ["铁剑"], names)
    run = _run(tmp_path, new, old_archive=old)
    assert not run.archive_path and not (tmp_path / "out.zip").exists()
    assert run.review.status == "review"
    assert [r.source for r in run.review.rows] == ["inferred", "inferred"]
    options = run.review.resume([r.decide("use", r.candidates[0]) for r in run.review.rows])
    final = _run(tmp_path, new, old_archive=old, options=options)
    assert final.review.status == "published"
    assert final.unresolved == 0
    assert not any(row.reusable for row in final.review.rows)
    for name in names:
        assert _texts(tmp_path / "out.zip", name) == ["铁剑"]
    assert _texts(Path(new), names[0]) == ["Iron Sword"]


@pytest.mark.parametrize("size", [5, pytest.param(5000, marks=pytest.mark.slow)])
def test_three_way_uses_individual_originals_not_archive_revision(tmp_path, size):
    source = [f"Item {i}" for i in range(size)]
    translations = [f"物品 {i}" for i in range(size)]
    old = _archive(tmp_path, "translated", translations)
    baseline = _archive(tmp_path, "source", source)
    new = _archive(tmp_path, "new", source[:-3] + ["Changed 1", "Changed 2", "Changed 3"])
    params = dict(old_archive=old, old_original_archive=baseline)
    report = _run(tmp_path, new, **params)
    assert report.inherited == size - 3
    assert len(report.needs_review) == 3
    assert not report.archive_path
    decisions = [r.decide("keep") for r in report.review.rows if r.needs_review]
    final = _run(tmp_path, new, options=report.review.resume(decisions), **params)
    assert final.review.status == "published"
    assert _texts(tmp_path / "out.zip") == translations[:-3] + ["Changed 1", "Changed 2", "Changed 3"]


def test_analysis_no_ai_and_stale_review_cannot_publish(tmp_path):
    new = _archive(tmp_path, "new", ["Iron Sword"])
    pipeline = FomodPipeline(llm_config=SimpleNamespace(), dictionary_base_dir=tmp_path / "tm")
    report = pipeline.run(new, "", target_lang="zh_CN", options=ReviewOptions(analyze_only=True))
    assert report.review.status == "analysis" and not report.archive_path
    assert report.review.files
    assert not any(a.artifact_id == "new_root" for a in pipeline.last_report.artifacts)
    (row,) = report.review.rows
    options = report.review.resume([row.decide("use", "铁剑")])
    replaced = _archive(tmp_path, "new", ["Silver Sword"])
    with pytest.raises(RuntimeError, match="FOMOD_REVIEW_STALE"):
        _run(tmp_path, replaced, options=options)
    assert not (tmp_path / "out.zip").exists()


def test_explicit_import_reuses_precise_record_and_never_automatically_stores(tmp_path):
    new = _archive(tmp_path, "new", ["Iron Sword"])
    prepared = _run(tmp_path, new, options=ReviewOptions(review_before_publish=True))
    (row,) = prepared.review.rows
    report = _run(tmp_path, new, options=prepared.review.resume([row.decide("use", "铁剑")])).review
    assert not (tmp_path / "tm" / "libraries.sqlite3").exists()
    save_personal(report, tmp_path / "tm", None, "zh_CN")
    result = FomodPipeline(dictionary_base_dir=tmp_path / "tm").run(
        new, str(tmp_path / "next.zip"), target_lang="zh_CN", ai_enabled=False
    )
    assert result.dict_applied == 1
    assert _texts(tmp_path / "next.zip") == ["铁剑"]


def test_recover_partial_ai_then_only_retry_failed_and_review_before_publish(tmp_path, monkeypatch):
    new = _archive(tmp_path, "new", ["Iron", "Silver", "Gold"])
    pipeline = FomodPipeline(llm_config=SimpleNamespace(), dictionary_base_dir=tmp_path / "tm")
    calls = []

    def translate(collection, path, signal, *, entry_keys, **_):
        entries = [entry for entry in collection if entry.identity in entry_keys]
        calls.append([entry.original for entry in entries])
        if len(calls) == 1:
            entries = entries[:1]
        result = collection.apply(
            ChangeSet(
                "ai",
                tuple(EntryPatch.create(e.identity, translation=e.original + "译", stage=1) for e in entries),
                tuple((e.identity, e.revision) for e in entries),
                Provenance("ai", "test", "offline"),
            ),
            RequestContext(
                "test", run_id="ai", permissions=frozenset({"entry.translation.write", "entry.stage.write"})
            ),
        )
        assert not result.diagnostics

    monkeypatch.setattr(pipeline, "_ai_translate", translate)
    monkeypatch.setattr("transbridge.infra.llm_client.create_llm_client", lambda *_: object())

    def execute(options):
        return pipeline.run(new, str(tmp_path / "next.zip"), target_lang="zh_CN", options=options)

    initial = execute(ReviewOptions(review_before_publish=True)).review
    assert [r.source for r in initial.rows] == ["ai", "failed", "failed"]
    retry = execute(initial.resume([initial.rows[1].decide("use", "银")], retry_failed=True)).review
    assert calls == [["Iron", "Silver", "Gold"], ["Gold"]]
    assert retry.status == "review" and not (tmp_path / "next.zip").exists()
    final = execute(retry.resume())
    assert final.unresolved == 0 and len(calls) == 2
    assert _texts(tmp_path / "next.zip") == ["Iron译", "银", "Gold译"]


def test_manual_rename_preserves_local_records(tmp_path):
    new = _archive(tmp_path, "new", ["Sword"], ("NewName.esp",))
    old = _archive(tmp_path, "old", ["剑"], ("OldName.esp",))
    report = _run(tmp_path, new, old_archive=old).review
    (pair,) = report.rows
    options = report.resume([pair.decide("use", "OldName.esp")])
    report = _run(tmp_path, new, old_archive=old, options=options).review
    _, item = report.rows
    assert item.candidates == ("剑",)
    final = _run(tmp_path, new, old_archive=old, options=report.resume([item.decide("use", "剑")]))
    assert _texts(Path(final.archive_path), "NewName.esp") == ["剑"]


@pytest.mark.parametrize("error, expected", [(TimeoutError, 3), (httpx.ReadTimeout, 3), (httpx.ConnectError, 1)])
def test_only_provider_outage_stops_later_plugins(tmp_path, monkeypatch, error, expected):
    new = _archive(tmp_path, "new", ["Sword"], ("A.esp", "B.esp", "C.esp"))
    pipeline = FomodPipeline(llm_config=SimpleNamespace(), dictionary_base_dir=tmp_path / "tm")
    calls = []

    def translate(collection, path, *args, **kwargs):
        calls.append(path.name)
        raise error("offline")

    monkeypatch.setattr(pipeline, "_ai_translate", translate)
    monkeypatch.setattr("transbridge.infra.llm_client.create_llm_client", lambda *_: object())
    result = pipeline.run(
        new, str(tmp_path / "next.zip"), target_lang="zh_CN", options=ReviewOptions(review_before_publish=True)
    )
    assert len(calls) == expected
    assert [row.source for row in result.review.rows] == ["failed"] * 3
    assert all(error.__name__ in row.reason for row in result.review.rows)


def test_cleanup_warning_does_not_hide_published_archive(tmp_path, monkeypatch):
    cleanup = runtime.cleanup_owned_workspace

    def warn_after_cleanup(root, run_id):
        cleanup(root, run_id)
        raise TaskCleanupFailed("busy")

    monkeypatch.setattr(runtime, "cleanup_owned_workspace", warn_after_cleanup)
    new = _archive(tmp_path, "new", ["Sword"])
    pipeline = FomodPipeline(dictionary_base_dir=tmp_path / "tm")
    result = pipeline.run(new, str(tmp_path / "out.zip"), target_lang="zh_CN", ai_enabled=False)
    assert _texts(Path(result.archive_path)) == ["Sword"]
    assert pipeline.last_report.diagnostics[-1].code == "FOMOD_WORKSPACE_RETAINED"
