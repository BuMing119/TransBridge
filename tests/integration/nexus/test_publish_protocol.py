"""Exercise the release workflow and real SQLite journal against synthetic Nexus HTTP responses."""

from base64 import b64encode
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
import requests

from transbridge.application.nexus.contracts import NexusError, Selection
from transbridge.application.nexus.journal import ReleaseConflict
from transbridge.application.nexus.release import ReleaseService
from transbridge.application.nexus.release_plan import ReleaseMetadata, ReleasePlan, confirm, inspect_archive, preflight
from transbridge.nexus.client import NexusClient
from transbridge.nexus.mods import NexusCatalog
from transbridge.nexus.publishing import NexusPublisher
from transbridge.persistence.nexus import ReleaseStore

API = "https://api.nexusmods.com"
KEY = "synthetic-personal-key"
SIGNED = "https://example.s3.amazonaws.com/object?X-Amz-Signature=synthetic-secret"
UPLOAD = "a02593ed-2017-40b9-bd76-5ae20c169717"
SESSION = f"/uploads/{UPLOAD}"
FINALISE = SESSION + "/finalise"
MOD = "/mods/712345"
ADD = "/mod-files"
APPEND = "/mod-files/901/versions"
LOG = MOD + "/changelogs"
GAME = {"id": "1704", "name": "Skyrim Special Edition", "domain_name": "skyrimspecialedition"}
TARGET = {"id": "712345", "game_scoped_id": "62", "name": "汉化"}
STATS = {"downloads": 0, "unique_downloads": 0, "views": 0, "endorsements": 0}
TIME = "2026-12-01T13:00:00Z"


def _response(payload=None, status=200):
    result = requests.Response()
    result.status_code = status
    result.raw = io.BytesIO(b"" if payload is None else json.dumps(payload).encode())
    return result


def _version(*, previous=False, size=1):
    return {
        "id": "801" if previous else "802",
        "file": {"id": "901", "name": "Chinese"},
        "position": "1.0" if previous else "2.0",
        "game_scoped_id": "611" if previous else "612",
        "version": "1.0" if previous else "1.1",
        "category": "optional",
        "name": "Chinese",
        "uploaded_at": TIME,
        "size_in_bytes": size,
        "supports_mod_managers": True,
        "security_scan_status": "cleared",
        "manifest_url": None,
        "description": "中文补丁",
        "stats": {"downloads": 0, "unique_downloads": 0},
    }


class SyntheticNexus:
    """Only these two transport boundaries are substituted. Each accepted write changes subsequent reads."""

    def __init__(self, path: Path, *, add: bool):
        self.db = path / "releases.sqlite3"
        self.archive = path / "我的汉化.zip"
        with ZipFile(self.archive, "w") as archive:
            archive.writestr("Interface/Translations/Demo_chinese.txt", "$Demo\t示例")
        self.content = self.archive.read_bytes()
        # The single-part upload protocol requires the same digest in two encodings.
        self.digest = hashlib.md5(self.content, usedforsecurity=False).digest()
        self.versions = [] if add else [_version(previous=True)]
        self.version = "1.0"
        self.text = {"summary": "原简介", "description": "[b]原正文[/b]"}
        self.entries = ["原有记录"]
        self.writes = []
        self.reads = []
        self.available = False
        self.lost_response = None
        self.refuse_page = False
        self.hide_new_version = False

    def _record(self, path, step):
        # An independent connection must already see the intent before each irreversible action.
        (record,) = ReleaseStore(self.db).list_records(41)
        assert record.state(step) == "sending"
        if path != "/uploads":
            assert record.upload_id == UPLOAD
        if step in {"changelog", "page"}:
            assert (record.file_id, record.version_id) == ("901", "802")
        self.writes.append(path)
        return record.intent.plan().metadata

    def storage(self, method, url, *, data, headers, allow_redirects, stream, timeout):
        self._record("PUT", "upload")
        assert method == "PUT" and url == SIGNED and not allow_redirects and stream and timeout
        assert b"".join(data) == self.content
        assert headers == {
            "Content-Disposition": 'attachment; filename="Chinese.zip"',
            "Content-MD5": b64encode(self.digest).decode(),
        }
        return _response()

    def request(self, method, url, *, headers, allow_redirects, timeout, params=None, json=None):
        assert headers["apikey"] == KEY and not allow_redirects and timeout
        if (method, url) == ("GET", API + "/v1/users/validate"):
            return _response({"user_id": 41, "name": "译者", "key": KEY})
        assert url.startswith(API + "/v3/")
        path = url.removeprefix(API + "/v3")
        if method == "GET" or (method, path) == ("POST", "/mods/batch"):
            self.reads.append(path)
            return self._read(path, params, json)
        assert method == ("PATCH" if path == MOD else "POST")
        result = self._write(path, json)
        if self.lost_response == path:
            result.close()
            raise requests.Timeout(f"lost reply {SIGNED}")
        return result

    def _read(self, path, params, body):
        if path == "/team-mods":
            assert params["game_id"] == "1704" and params["page"] == 1
            assert params.get("affiliation", "owner") == "owner"
            team = {
                "mod": {**TARGET, "game": GAME},
                "affiliation": "owner",
                "category": None,
                "stats": STATS,
                "bug_tracker": "disabled",
                "open_bug_count": 0,
                "comment_count": 0,
                "file_count": int(bool(self.versions)),
                "quarantined_file_count": 0,
                "media_count": 0,
                "pending_media_count": 0,
                "article_count": 0,
                "discussion_count": 0,
                "duplication": None,
                "updated_at": TIME,
            }
            data = {"mods": [team], "games": [{"game": GAME, "mod_count": 1}], "has_undeclared_ai_mods": False}
            return _response({"data": data, "meta": {"page": 1, "page_size": params["page_size"], "total_count": 1}})
        common = {"game_id": "1704", "status": "published", "adult_content": False}
        if path == "/games/skyrimspecialedition/mods/62":
            return _response({
                "data": {
                    **TARGET,
                    **common,
                    "version": self.version,
                    "author": "翻译组",
                    "description": self.text["description"],
                    "uploader": {"id": "41", "name": "译者"},
                    "category": None,
                    "tags": [],
                    "stats": STATS,
                    "primary_image": None,
                    "gallery_images": [],
                    "main_file_version": None,
                }
            })
        if path == "/mods/batch":
            assert body == {"mod_ids": ["712345"]}
            mod = {**common, "id": "712345", "name": "汉化", "summary": self.text["summary"]}
            return _response({"data": {"mods": [mod]}})
        if path == MOD + "/files":
            file = {
                "id": "901",
                "name": "Chinese",
                "is_active": True,
                "last_file_uploaded_at": TIME,
                "versions_count": len(self.versions),
                "archived_count": sum(v["category"] == "archived" for v in self.versions),
                "removed_count": 0,
            }
            return _response({"data": {"mod_files": [file] if self.versions else []}})
        if path == APPEND:
            return _response({"data": {"versions": [] if self.hide_new_version else self.versions}})
        if path == SESSION:
            return self._session()
        if path == LOG:
            assert params["page"] == 1
            return _response({
                "data": [{"version": "1.1", "entries": self.entries}],
                "meta": {**params, "total_count": 1},
            })
        pytest.fail(f"unexpected read {path}")

    def _session(self, *, new=False):
        state = "available" if self.available else "created"
        data = {"id": UPLOAD, "user": {"id": "41"}, "state": state}
        if new:
            data["presigned_url"] = SIGNED
        return _response({"data": data}, 201 if new else 200)

    def _write(self, path, body):
        if path == "/uploads":
            self._record(path, "upload")
            assert body == {
                "size_bytes": len(self.content),
                "filename": "Chinese.zip",
                "md5": self.digest.hex(),
            }
            return self._session(new=True)
        if path == FINALISE:
            self._record(path, "upload")
            assert self.writes == ["/uploads", "PUT", FINALISE]
            self.available = True
            return self._session()
        if path in {ADD, APPEND}:
            metadata = self._record(path, "file")
            assert self.available and SESSION in self.reads
            assert bool(self.versions) == (path == APPEND)
            expected = {"mod_id": "712345"} if path == ADD else {"archive_existing_file": metadata.archive_previous}
            assert type(body["update_mod_version"]) is bool
            assert type(body.get("archive_existing_file", False)) is bool
            assert body == {
                **expected,
                "upload_id": UPLOAD,
                "name": "Chinese",
                "version": "1.1",
                "description": "中文补丁",
                "file_category": "optional",
                "update_mod_version": metadata.sync_version,
            }
            if body["update_mod_version"]:
                self.version = body["version"]
            if body.get("archive_existing_file"):
                self.versions[0]["category"] = "archived"
            self.versions.append(_version(size=len(self.content)))
            file = {"id": "901", "game_scoped_id": "612", "name": "Chinese", "file_category": "optional"}
            data = file if path == ADD else {"file": file, "version": {"id": "802", "position": "2.0"}}
            return _response({"data": data}, 201)
        if path == LOG:
            self._record(path, "changelog")
            assert body == {"version": "1.1", "changelog": "补齐对白"}
            self.entries.append(body["changelog"])
            return _response({"data": body}, 201)
        if path == MOD:
            self._record(path, "page")
            assert body == {"summary": "新版简介"}
            if self.refuse_page:
                return _response(
                    {
                        "type": "about:blank",
                        "title": "Forbidden",
                        "status": 403,
                        "detail": SIGNED,
                        "instance": API + "/v3" + MOD,
                    },
                    403,
                )
            self.text.update(body)
            return _response(status=204)
        pytest.fail(f"unexpected mutation {path}")


def _open(server):
    client = NexusClient(KEY, transport=server)
    account = client.validate()
    catalog = NexusCatalog(client, account)
    service = ReleaseService(
        account=account,
        catalog=catalog,
        publisher=NexusPublisher(client, account, storage=server.storage),
        journal=ReleaseStore(server.db),
        is_current=lambda plan: plan.account == account,
    )
    return service, catalog


def _preview(server):
    service, catalog = _open(server)
    page = catalog.team().items[0].page
    selection = catalog.refresh(Selection(page))
    if selection.files:
        selection = catalog.refresh(replace(selection, file=selection.files[0]))
    metadata = ReleaseMetadata(
        "Chinese",
        "1.1",
        "optional",
        description="中文补丁",
        archive_previous=bool(selection.file),
        sync_version=True,
        changelog="补齐对白",
        summary="新版简介",
    )
    archive = inspect_archive(server.archive, required=("Interface/Translations/Demo_chinese.txt",))
    draft = ReleasePlan(catalog.account, selection, archive, metadata)
    assert preflight(draft).ready and not server.writes
    return service, draft


@pytest.mark.parametrize("add", [True, False])
def test_real_preflight_to_receipts_through_both_transports(tmp_path, add):
    server = SyntheticNexus(tmp_path, add=add)
    service, draft = _preview(server)
    with pytest.raises(NexusError):
        service.publish(draft)
    with pytest.raises(NexusError):
        confirm(draft, accepted=False)
    assert not server.writes and not server.db.exists()
    plan = confirm(draft, accepted=True)
    result = service.publish(plan)
    assert result.status == "done", result.steps
    assert server.writes == ["/uploads", "PUT", FINALISE, ADD if add else APPEND, LOG, MOD]
    assert server.entries == ["原有记录", "补齐对白"]
    assert server.text == {"summary": "新版简介", "description": "[b]原正文[/b]"}
    assert server.version == "1.1"
    assert [v["category"] for v in server.versions] == (["optional"] if add else ["archived", "optional"])
    assert (result.file_id, result.version_id) == ("901", "802")
    store = ReleaseStore(server.db)
    assert store.list_records(41) == (result,) and not store.list_records(42)
    assert result.intent.plan() == plan
    assert server.archive.read_bytes() == server.content
    restarted, _ = _open(server)
    assert restarted.conflict(plan) == result
    with pytest.raises(ReleaseConflict):
        restarted.publish(plan)
    assert len(server.writes) == 6
    assert KEY.encode() not in server.db.read_bytes() and b"synthetic-secret" not in server.db.read_bytes()


def test_file_only_update_leaves_unselected_page_fields_and_previous_version_alone(tmp_path):
    server = SyntheticNexus(tmp_path, add=False)
    service, draft = _preview(server)
    metadata = replace(draft.metadata, archive_previous=False, sync_version=False, summary=None, changelog="")
    result = service.publish(confirm(replace(draft, metadata=metadata), accepted=True))
    assert result.status == "done"
    assert server.writes == ["/uploads", "PUT", FINALISE, APPEND]
    assert server.entries == ["原有记录"] and server.version == "1.0"
    assert server.text == {"summary": "原简介", "description": "[b]原正文[/b]"}
    assert [v["category"] for v in server.versions] == ["optional", "optional"]


@pytest.mark.parametrize("lost", [FINALISE, APPEND, LOG, MOD])
def test_lost_reply_is_checked_after_restart_without_any_replay(tmp_path, lost):
    server = SyntheticNexus(tmp_path, add=False)
    service, draft = _preview(server)
    server.lost_response = lost
    interrupted = service.publish(confirm(draft, accepted=True))
    assert interrupted.status == "unknown", interrupted.steps
    before = server.writes.copy()
    assert before[-1] == lost
    restarted, _ = _open(server)
    checked = restarted.verify(interrupted.release_id)
    if lost == APPEND:
        # Even a new ID with identical label and size cannot prove which actor created it.
        assert checked.status == "unknown"
        with pytest.raises(ReleaseConflict):
            restarted.resume(checked.release_id)
        checked = restarted.resolve(
            checked.release_id, submitted=True, detail="已在网页核对", file_id="901", version_id="802"
        )
    assert server.writes == before
    if lost != MOD:
        assert checked.status == "pending"
        checked = restarted.resume(checked.release_id)
    assert checked.status == "done", checked.steps
    assert server.writes == ["/uploads", "PUT", FINALISE, APPEND, LOG, MOD]
    assert server.entries == ["原有记录", "补齐对白"]
    assert b"synthetic-secret" not in server.db.read_bytes()


def test_new_file_receipt_can_be_verified_after_delayed_version_listing(tmp_path):
    server = SyntheticNexus(tmp_path, add=True)
    service, draft = _preview(server)
    server.hide_new_version = True
    record = service.publish(confirm(draft, accepted=True))
    assert (record.status, record.file_id, record.version_id) == ("unknown", "901", "")
    assert "已添加文件" in record.next_step.detail and "勿重复发布" in record.next_step.detail
    server.hide_new_version = False
    restarted, _ = _open(server)
    checked = restarted.verify(record.release_id)
    assert checked.version_id == "802" and checked.state("file") == "done"
    assert server.writes == ["/uploads", "PUT", FINALISE, ADD]


def test_rejected_page_can_be_resubmitted_without_upload_or_changelog(tmp_path):
    server = SyntheticNexus(tmp_path, add=True)
    service, draft = _preview(server)
    server.refuse_page = True
    record = service.publish(confirm(draft, accepted=True))
    assert record.status == "partial" and record.state("changelog") == "done"
    assert b"synthetic-secret" not in server.db.read_bytes()
    server.refuse_page = False
    restarted, _ = _open(server)
    assert restarted.resume(record.release_id).status == "done"
    assert server.writes == ["/uploads", "PUT", FINALISE, ADD, LOG, MOD, MOD]


def test_collaborator_change_after_preview_stops_before_upload(tmp_path):
    server = SyntheticNexus(tmp_path, add=False)
    service, draft = _preview(server)
    plan = confirm(draft, accepted=True)
    server.versions.append(_version())
    result = service.publish(plan)
    assert result.status == "failed" and not server.writes
    before, after = result.next_step.detail.split("现在")
    assert "Chinese" in before and "1.0" in before and "1.1" in after
    assert "802" not in result.next_step.detail
