"""Exercise the shared assistant and Codex actions against real installer archives."""

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.mod_tasks.fomod import execute, published_archive
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.nexus.fomod import FomodCoverage
from transbridge.application.nexus.release_archive import inspect_archive
from transbridge.parser.plugin_parser import PluginParser


class _Run:
    def __init__(self, root):
        self.ctx = SimpleNamespace(dictionary_base_dir=root / "tm", game_profile="skyrimse")
        self.use_cases = SimpleNamespace(names=lambda: ())
        self.results = {}

    def call(self, action, **params):
        self.id = uuid4().hex
        result = execute(self, action, params)
        self.results[self.id] = (action, result)
        return self.id, json.loads(json.dumps(result.data))

    def previous(self, task_id, *allowed_actions):
        action, result = self.results[task_id]
        if action not in allowed_actions:
            raise TaskError("INVALID_TASK", "任务类型不符")
        return result

    def ui(self, callback):
        return callback(self.ctx)

    def check(self):
        pass

    def commit(self, operation):
        self.check()
        return operation()

    def cancelled(self):
        return False

    def progress(self, text):
        pass


def _installer(path, title, description):
    with ZipFile(path, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", "<config/>")
        archive.writestr(
            "fomod/info.xml", f"<fomod><Name>{title}</Name><Description>{description}</Description></fomod>"
        )
        archive.writestr("textures/items.dds", b"unrelated content")
    return str(path)


@pytest.fixture
def update(tmp_path):
    return {
        "new_archive": _installer(tmp_path / "new.zip", "Armor", "Steel armor"),
        "old_archive": _installer(tmp_path / "translated.zip", "护甲", "铁甲"),
        "old_original_archive": _installer(tmp_path / "original.zip", "Armor", "Iron armor"),
        "target_locale": "zh_CN",
        "scope": "xml",
    }


def test_review_pages_resolve_changed_text_and_preserve_matching_translation(tmp_path, update):
    run = _Run(tmp_path)
    target = tmp_path / "汉化.zip"
    original = Path(update["new_archive"]).read_bytes()
    analysis_id, analysis = run.call("fomod.analyze", **update)
    assert analysis["status"] == "analysis" and analysis["total"] == 2
    with pytest.raises(TaskError):
        published_archive(run, analysis_id)

    _, first = run.call("fomod.review", task_id=analysis_id, offset=0, limit=1)
    assert first["total"] == 2 and first["next_offset"] == 1
    _, second = run.call("fomod.review", task_id=analysis_id, offset=first["next_offset"], limit=1)
    assert second["total"] == 2 and second["next_offset"] is None
    assert len(first["rows"]) == len(second["rows"]) == 1
    rows = {row["original"]: row for row in first["rows"] + second["rows"]}
    assert rows["Armor"]["source"] == "old" and rows["Armor"]["translation"] == "护甲"
    changed = rows["Steel armor"]
    assert changed["source"] == "changed" and not changed["translation"]
    assert not target.exists()

    result_id, result = run.call(
        "fomod.resume",
        task_id=analysis_id,
        output_archive=str(target),
        ai_enabled=False,
        decisions=[{"key": changed["key"], "action": "use", "text": "钢甲"}],
    )
    assert result["status"] == "published"
    assert Path(update["new_archive"]).read_bytes() == original
    with ZipFile(target) as archive:
        assert set(archive.namelist()) == {"fomod/info.xml", "fomod/ModuleConfig.xml"}
        info = ET.fromstring(archive.read("fomod/info.xml"))
        assert (info.findtext("Name"), info.findtext("Description")) == ("护甲", "钢甲")
    path, digest, summary = published_archive(run, result_id)
    assert Path(path) == target
    receipt = inspect_archive(path, expected_sha256=digest, fomod=summary)
    assert receipt.fomod.scope == "xml"
    assert receipt.fomod.xml == FomodCoverage(total=2, translated=2, kept=0, untranslated=0, failed=0)


@pytest.mark.parametrize("replaced", ["new_archive", "old_archive", "old_original_archive"])
def test_replacing_any_input_invalidates_review_before_publication(tmp_path, update, replaced):
    run = _Run(tmp_path)
    task_id, _ = run.call("fomod.analyze", **update)
    _, page = run.call("fomod.review", task_id=task_id)
    changed = next(row for row in page["rows"] if row["source"] == "changed")
    _installer(update[replaced], "Other", "Changed")
    target = tmp_path / "stale.zip"
    with pytest.raises(TaskError):
        run.call(
            "fomod.resume",
            task_id=task_id,
            output_archive=str(target),
            ai_enabled=False,
            decisions=[{"key": changed["key"], "action": "keep"}],
        )
    assert not target.exists()


def _plugin(path, name, title):
    with ZipFile(path, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", "<config/>")
        archive.write(write_plugin(path.parent / name, [(0x800, "Weapon", title)]), name)
    return str(path)


def test_choose_renamed_plugin_then_adopt_candidate_in_a_second_batch(tmp_path):
    run = _Run(tmp_path)
    target = tmp_path / "out.zip"
    task, data = run.call(
        "fomod.translate",
        new_archive=_plugin(tmp_path / "new.zip", "New.esp", "Sword"),
        old_archive=_plugin(tmp_path / "old.zip", "Old.esp", "剑"),
        output_archive=str(target),
        scope="plugins",
        ai_enabled=False,
    )
    assert data["status"] == "review" and data["needs_review"] == 1
    with pytest.raises(TaskError):
        published_archive(run, task)
    _, files = run.call("fomod.review", task_id=task, kind="file")
    assert {row["path"] for row in files["rows"] if row["action"] == "keep"} == {"New.esp"}
    _, page = run.call("fomod.review", task_id=task, kind="pair")
    (pair,) = page["rows"]
    assert pair["candidates"] == ["Old.esp"]
    choice = {"key": pair["key"], "action": "use", "text": "Old.esp"}
    for bad in ([dict(choice, text="Unknown.esp")], [choice, choice], [dict(choice, key="missing")]):
        with pytest.raises(TaskError) as rejected:
            run.call("fomod.resume", task_id=task, output_archive=str(target), decisions=bad)
        assert rejected.value.code == "FOMOD_INVALID_DECISION"
    paired, result = run.call("fomod.resume", task_id=task, output_archive=str(target), decisions=[choice])
    assert result["status"] == "review" and not target.exists()
    _, page = run.call("fomod.review", task_id=paired, needs_review=True)
    (row,) = page["rows"]
    assert row["source"] == "inferred" and row["candidates"] == ["剑"]
    _, result = run.call(
        "fomod.resume",
        task_id=paired,
        output_archive=str(target),
        decisions=[{"key": row["key"], "action": "use", "text": row["candidates"][0]}],
    )
    assert result["status"] == "published" and result["plugins"]["manual"] == 1
    with ZipFile(target) as archive:
        assert archive.namelist() == ["New.esp"]
        readback = archive.extract("New.esp", tmp_path / "readback")
    assert [entry.original for entry in PluginParser().parse_plugin(Path(readback))] == ["剑"]


@pytest.mark.parametrize("existing", [True, False])
def test_output_created_or_replaced_after_check_is_preserved(tmp_path, update, existing):
    run = _Run(tmp_path)
    target = tmp_path / "out.zip"
    if existing:
        target.write_bytes(b"old")
    params = dict(new_archive=update["new_archive"], output_archive=str(target), ai_enabled=False)
    if existing:
        with pytest.raises(TaskError) as error:
            run.call("fomod.translate", **params)
        assert error.value.code == "FOMOD_OVERWRITE_CONFIRMATION_REQUIRED"

    def replace_before_publish(text):
        if text == "保存汉化包":
            target.write_bytes(b"external")

    run.progress = replace_before_publish
    with pytest.raises(TaskError) as conflict:
        run.call("fomod.translate", **params, overwrite_confirmed=existing)
    assert conflict.value.code == "TARGET_FINGERPRINT_CONFLICT"
    assert target.read_bytes() == b"external"


def test_cancel_before_publication_preserves_prior_file_without_loading_model(tmp_path, update, monkeypatch):
    run = _Run(tmp_path)
    target = tmp_path / "out.zip"
    target.write_bytes(b"existing")

    def cancel_before_publish(text):
        if text == "保存汉化包":
            run.cancelled = lambda: True

    monkeypatch.setattr("transbridge.config.llm.LLMConfig.load_from_file", lambda: pytest.fail("AI disabled"))
    task, _ = run.call("fomod.analyze", new_archive=update["new_archive"])
    run.progress = cancel_before_publish
    with pytest.raises(TaskError) as cancelled:
        run.call("fomod.resume", task_id=task, output_archive=str(target), overwrite_confirmed=True)
    assert cancelled.value.code == "FOMOD_CANCELLED"
    assert target.read_bytes() == b"existing"
    assert not target.with_name("out.zip.manifest.json").exists()


def test_revoked_request_denies_final_replace_and_keeps_cancellation_reason(tmp_path, update):
    run = _Run(tmp_path)
    target = tmp_path / "out.zip"

    def reject_commit(operation):
        raise TaskError("CANCELLED", "助手请求已结束。")

    run.commit = reject_commit
    with pytest.raises(TaskError, match="助手请求已结束") as denied:
        run.call("fomod.translate", new_archive=update["new_archive"], output_archive=str(target), ai_enabled=False)
    assert denied.value.code == "CANCELLED"
    assert not target.exists() and not tuple(tmp_path.glob(".*.stage.zip"))


def test_ai_retry_preserves_other_translations_and_requires_another_build(tmp_path, update, monkeypatch):
    run = _Run(tmp_path)
    target = tmp_path / "out.zip"
    batches = []

    def chat(messages):
        fields = json.loads(messages[-1]["content"])["fields"]
        batches.append([item["original"] for item in fields])
        return json.dumps([{"id": 0, "translation": "护甲" if len(batches) == 1 else "钢甲"}])

    monkeypatch.setattr("transbridge.config.llm.LLMConfig.load_from_file", lambda: SimpleNamespace())
    monkeypatch.setattr("transbridge.infra.llm_client.create_llm_client", lambda *_: SimpleNamespace(chat=chat))
    monkeypatch.setattr("transbridge.infra.llm_reasoning.with_reasoning_intent", lambda llm, *_: llm)
    task, data = run.call(
        "fomod.translate", new_archive=update["new_archive"], output_archive=str(target), review_before_publish=True
    )
    assert data["status"] == "review" and data["xml"]["failed"] == 1
    retried, result = run.call("fomod.resume", task_id=task, output_archive=str(target), retry_failed=True)
    assert result["status"] == "review" and not target.exists()
    assert result["xml"]["ai"] == 2
    assert batches == [["Armor", "Steel armor"], ["Steel armor"]]
    _, page = run.call("fomod.review", task_id=retried, source="ai")
    title = page["rows"][0]
    decision = {"key": title["key"], "action": "translate"}
    with pytest.raises(TaskError) as disabled:
        run.call("fomod.resume", task_id=retried, output_archive=str(target), decisions=[decision], ai_enabled=False)
    assert disabled.value.code == "FOMOD_AI_DISABLED"
    _, result = run.call("fomod.resume", task_id=retried, output_archive=str(target), decisions=[decision])
    assert result["status"] == "published" and batches[-1] == ["Armor"]


def test_shared_mod_task_uses_codex_workflow_without_api_credentials(tmp_path, update, monkeypatch):
    from transbridge.config.llm import LLMConfig
    from transbridge.infra.codex_app_server import CodexClient

    def respond(self, messages, max_tokens, chunk_callback, intent):
        assert self.model == "local-model"
        fields = json.loads(messages[-1]["content"])["fields"]
        return json.dumps({"results": [{"id": f["id"], "translation": "译" + f["original"]} for f in fields]})

    monkeypatch.setattr(LLMConfig, "load_from_file", lambda: LLMConfig(workflow_codex_model="local-model"))
    monkeypatch.setattr(CodexClient, "_run", respond)
    target = tmp_path / "out.zip"
    run = _Run(tmp_path)
    task, data = run.call(
        "fomod.translate", new_archive=update["new_archive"], output_archive=str(target), review_before_publish=True
    )
    assert data["status"] == "review" and data["xml"]["ai"] == 2 and not target.exists()
    _, page = run.call("fomod.review", task_id=task)
    assert [row["translation"] for row in page["rows"]] == ["译Armor", "译Steel armor"]
