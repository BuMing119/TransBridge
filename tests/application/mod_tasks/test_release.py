# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline publication through the shared assistant and Codex task entry point."""

from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile

import pytest

from tests.application.nexus.test_nexus_release import ACCOUNT, UPLOAD, Remote, service
from transbridge.application.mod_tasks.release import execute
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.nexus.contracts import FileVersion, NexusAccount, NexusError
from transbridge.persistence.nexus import ReleaseStore


class _Remote(Remote):
    def lookup(self, page_id, *, verify_owner=True):
        assert page_id == self.page.page_id
        return replace(self.page, can_publish=verify_owner and self.page.can_publish)


class _Nexus:
    def __init__(self, root, remote):
        self.root = root
        self.remote = remote
        self.config = SimpleNamespace(
            account=ACCOUNT,
            generation=1,
            is_current=lambda generation: generation == self.config.generation,
            authorized_account=lambda generation: self.config.account if self.config.is_current(generation) else None,
        )

    def journal(self):
        return ReleaseStore(self.root / "history.sqlite")

    def catalog(self, generation):
        assert self.config.is_current(generation)
        return self.remote

    def releases(self, generation, is_current):
        assert self.config.is_current(generation)
        return service(self.root, self.remote, account=self.config.account, current=is_current, journal=self.journal())


class _Run:
    def __init__(self, root: Path):
        self.archive = root / "汉化成品.zip"
        with ZipFile(self.archive, "w") as archive:
            archive.writestr("Example.esp", b"sample")
        self.remote = _Remote()
        self.nexus = _Nexus(root, self.remote)
        self.generation = self.nexus.config.generation
        self.project_id = "project"
        self.variant_id = "variant"
        self.ctx = SimpleNamespace(
            active_version_identity=(self.project_id, self.variant_id),
            active_project_id=self.project_id,
            active_variant_id=self.variant_id,
            project_revision=3,
            variant_revision=4,
            dirty=False,
            nexus_binding=None,
            project_open_generation=1,
            project_opening=False,
            project_view_failed=False,
        )
        self.results = {}
        self.consumed = set()
        self.messages = []

    def call(self, action, **params):
        self.id = uuid4().hex
        result = execute(self, action, params)
        payload = json.dumps(result.data)
        assert UPLOAD not in payload and "upload_id" not in payload
        self.results[self.id] = (action, result)
        return result

    def previous(self, task_id, *allowed_actions):
        action, result = self.results[task_id]
        assert action in allowed_actions
        return result

    def consume(self, task_id, *allowed_actions):
        result = self.previous(task_id, *allowed_actions)
        if task_id in self.consumed:
            raise TaskError("ALREADY_USED", "这次预览已经提交。")
        self.consumed.add(task_id)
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
        self.messages.append(text)

    def preview(self, **params):
        result = self.call(
            "nexus.preview_release", page_id=123, archive_path=str(self.archive), name="Patch", version="2.0", **params
        )
        assert result.data["ready"] and result.data["warnings"]
        return self.id


def test_preview_is_read_only_until_explicit_confirmation(tmp_path):
    run = _Run(tmp_path)
    preview = run.preview(file_id="8", archive_previous=True, sync_version=True, changelog="second", summary="new")
    details = run.results[preview][1].data
    assert (details["account"], details["page_id"], details["file_id"]) == (ACCOUNT.name, 123, "8")
    assert "account_id" not in details
    assert details["archive"]["members"] == ["Example.esp"]
    assert details["previous_summary"] == "old" and details["metadata"]["summary"] == "new"
    for params in ({}, {"confirmed": False}, {"confirmed": 1}):
        with pytest.raises(TaskError, match="确认"):
            run.call("nexus.publish", preview_task_id=preview, **params)
    assert not run.remote.writes
    assert not run.nexus.journal().list_records(ACCOUNT.account_id)

    receipt = run.call("nexus.publish", preview_task_id=preview, confirmed=True).data
    assert (receipt["status"], receipt["file_id"], receipt["version_id"]) == ("done", "8", "200")
    assert run.remote.writes == ["upload", "file", "changelog", "page"]
    assert run.remote.uploaded == run.archive.read_bytes()
    assert run.remote.options == (True, True)
    assert run.remote.entries == ("first", "second")
    assert run.remote.page.summary == "new" and run.remote.page.description == "original"
    assert run.remote.page.version == "2.0"
    assert run.nexus.journal().get(receipt["release_id"]).upload_id == UPLOAD
    history = run.call("nexus.releases", release_id=receipt["release_id"]).data["records"]
    assert len(history) == 1 and history[0]["status"] == "done"


def test_complete_text_with_public_links_matches_the_actual_publication(tmp_path):
    run = _Run(tmp_path)
    link = "https://www.nexusmods.com/skyrimspecialedition/mods/123"
    original = "旧版正文" * 300 + link
    run.remote.page = replace(run.remote.page, summary=link, description=original)
    description = "新版正文" * 300 + link
    changelog = "x" * 65_530 + "ends!"
    preview = run.preview(changelog=changelog, summary="新简介", page_description=description)
    result = run.results[preview][1].data
    assert result["previous_summary"] == link
    assert result["description_diff"] == f"-{original}\n+{description}"
    assert result["metadata"]["page_description"] == description
    assert result["metadata"]["changelog"] == changelog
    receipt = run.call("nexus.publish", preview_task_id=preview, confirmed=True)
    assert receipt.data["status"] == "done"
    assert run.remote.entries[-1] == changelog and run.remote.page.description == description


@pytest.mark.parametrize("secret_in", ["old_description", "old_summary", "new_description", "new_changelog"])
def test_signed_link_prevents_preview_instead_of_hiding_text_to_be_replaced(tmp_path, secret_in):
    run = _Run(tmp_path)
    secret = "https://cdn.invalid/file?X-Amz-Signature=synthetic-secret"
    params = {"page_description": "new description", "summary": "new summary"}
    if secret_in.startswith("old"):
        run.remote.page = replace(run.remote.page, **{secret_in.removeprefix("old_"): secret})
    else:
        params["changelog" if secret_in == "new_changelog" else "page_description"] = secret
    with pytest.raises(TaskError) as error:
        run.preview(**params)
    assert "synthetic-secret" not in str(error.value)
    assert not run.results and not run.remote.writes


@pytest.mark.parametrize("changed", ["archive", "account", "generation", "remote"])
def test_changed_release_facts_stop_before_upload(tmp_path, changed):
    run = _Run(tmp_path)
    preview = run.preview(file_id="8")
    if changed == "archive":
        with ZipFile(run.archive, "w") as archive:
            archive.writestr("Example.esp", b"edited")
    elif changed == "account":
        run.nexus.config.account = NexusAccount(25, "another")
    elif changed == "generation":
        run.generation = run.nexus.config.generation = 2
    else:
        run.remote.rows["8"] += (FileVersion("8", "300", "3.0"),)
    if changed == "remote":
        receipt = run.call("nexus.publish", preview_task_id=preview, confirmed=True).data
        assert receipt["status"] == "failed" and not receipt["published"]
    else:
        with pytest.raises(TaskError):
            run.call("nexus.publish", preview_task_id=preview, confirmed=True)
    assert not run.remote.writes


@pytest.mark.parametrize(("lost", "expected"), [("", "done"), ("file", "unknown")])
def test_repeated_publication_preserves_the_original_record_even_after_a_lost_reply(tmp_path, lost, expected):
    run = _Run(tmp_path)
    preview = run.preview()
    other_preview = run.preview()
    run.remote.lost = lost
    first = run.call("nexus.publish", preview_task_id=preview, confirmed=True).data
    assert first["status"] == expected
    assert first["published"] is (expected == "done")
    assert run.remote.rows["9"][0].version_id == "200"
    with pytest.raises(TaskError):
        run.call("nexus.publish", preview_task_id=preview, confirmed=True)
    previous = run.call("nexus.publish", preview_task_id=other_preview, confirmed=True).data
    assert previous["duplicate"] and previous["release_id"] == first["release_id"]
    run.results.clear()
    duplicate = run.call(
        "nexus.preview_release", page_id=123, archive_path=str(run.archive), name="Patch", version="2.0"
    ).data
    assert not duplicate["ready"] and duplicate["existing"]["release_id"] == first["release_id"]
    history = run.call("nexus.releases").data["records"]
    assert [(row["release_id"], row["status"]) for row in history] == [(first["release_id"], expected)]
    assert run.remote.writes == ["upload", "file"]
    run.nexus.config.account = NexusAccount(25, "another")
    assert run.call("nexus.releases").data["records"] == []


def test_missing_file_or_unwritable_page_never_becomes_a_new_release(tmp_path):
    run = _Run(tmp_path)
    with pytest.raises(TaskError):
        run.preview(file_id="missing")
    run.remote.page = replace(run.remote.page, can_publish=False)
    with pytest.raises(TaskError):
        run.preview(file_id="8")
    assert not run.remote.writes and not run.nexus.journal().list_records(ACCOUNT.account_id)


def test_preview_rejects_relative_paths_and_reports_when_only_part_of_the_manifest_fits(tmp_path):
    run = _Run(tmp_path)
    with pytest.raises(TaskError, match="绝对路径"):
        run.call("nexus.preview_release", page_id=123, archive_path=run.archive.name, name="Patch", version="2.0")
    with ZipFile(run.archive, "a") as archive:
        for i in range(50):
            archive.writestr(f"textures/{i}.dds", b"sample")
    preview = run.preview()
    files = run.results[preview][1].data["archive"]
    assert files["members_truncated"] and len(files["members"]) == 50 and files["file_count"] == 51
    assert not run.remote.writes


@pytest.mark.parametrize(("target", "status"), [({}, "done"), ({"file_id": "8"}, "unknown")])
def test_verify_requires_original_account_and_distinct_file_evidence_and_never_resends(tmp_path, target, status):
    run = _Run(tmp_path)
    preview_id = run.preview(**target)
    run.remote.lost = "file"
    first = run.call("nexus.publish", preview_task_id=preview_id, confirmed=True).data
    assert first["status"] == "unknown"
    run.nexus.config.account = NexusAccount(25, "another")
    with pytest.raises(TaskError):
        run.call("nexus.verify_release", release_id=first["release_id"])
    run.nexus.config.account = ACCOUNT
    checked = run.call("nexus.verify_release", release_id=first["release_id"]).data
    assert checked["status"] == status and checked["published"] is (status == "done")
    assert run.call("nexus.releases").data["records"] == [checked]
    assert run.remote.writes == ["upload", "file"]


def test_account_switch_after_upload_stops_the_remaining_writes(tmp_path):
    run = _Run(tmp_path)
    preview = run.preview(file_id="8", changelog="second")

    def switch_account():
        run.nexus.config.account = NexusAccount(25, "another")

    run.remote.after_upload = switch_account
    receipt = run.call("nexus.publish", preview_task_id=preview, confirmed=True).data
    assert receipt["status"] == "failed" and not receipt["published"]
    assert run.remote.writes == ["upload"]
    assert run.nexus.journal().get(receipt["release_id"]).state("upload") == "done"


def test_signed_transport_error_is_redacted_in_receipt_history_and_progress(tmp_path):
    run = _Run(tmp_path)
    preview = run.preview(file_id="8")

    def lose_response():
        raise NexusError("https://cdn.invalid/file?X-Amz-Signature=synthetic-secret")

    run.remote.after_upload = lose_response
    receipt = run.call("nexus.publish", preview_task_id=preview, confirmed=True).data
    assert receipt["status"] == "unknown"
    history = run.call("nexus.releases").data
    assert "synthetic-secret" not in json.dumps([receipt, history, run.messages])
    assert run.remote.writes == ["upload"]
