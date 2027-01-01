"""Verify publication receipts independently from HTTP success and file names."""

import pytest

from transbridge.application.nexus.contracts import NexusAccount, NexusError
from transbridge.nexus.publishing import NexusPublisher

UPLOAD = "0897a328-5153-421c-bd18-31daeef7467f"
ACCOUNT = NexusAccount(16, "测试账号")
FILE = {"id": "30", "game_scoped_id": "567", "name": "Patch", "file_category": "main"}
VERSION = {
    "id": "40",
    "file": FILE,
    "name": "Patch",
    "version": "1.1",
    "category": "main",
    "position": "1.0",
    "game_scoped_id": "568",
    "size_in_bytes": 2048,
    "uploaded_at": "2027-01-01T00:00:00Z",
}


class API:
    def __init__(self, *responses):
        self.calls = []
        self.responses = iter(responses)

    def request(self, method, path, *, json=None):
        self.calls.append((method, path, json))
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return {"data": value}


def publish(api, **kwargs):
    fields = {
        "mod_id": "20",
        "file_id": None,
        "name": "Patch",
        "version": "1.1",
        "category": "main",
        "description": "中文",
        "archive_previous": False,
        "sync_version": False,
    }
    return NexusPublisher(api, ACCOUNT).publish(UPLOAD, **(fields | kwargs))


def test_add_requires_verified_chain_and_independent_version_id():
    api = API(FILE, {"mod_files": [FILE]}, {"versions": [VERSION]})
    received = []
    assert publish(api, on_file=lambda file_id: received.append((file_id, len(api.calls)))) == ("30", "40")
    assert received == [("30", 1)]
    assert api.calls == [
        (
            "POST",
            "/mod-files",
            {
                "upload_id": UPLOAD,
                "mod_id": "20",
                "name": "Patch",
                "version": "1.1",
                "file_category": "main",
                "description": "中文",
                "update_mod_version": False,
            },
        ),
        ("GET", "/mods/20/files", None),
        ("GET", "/mod-files/30/versions", None),
    ]


@pytest.mark.parametrize(
    "files,versions",
    [
        (NexusError("不可见", status=403), []),
        ({"mod_files": [FILE | {"id": "31"}]}, []),
        ({"mod_files": [FILE]}, []),
        ({"mod_files": [FILE]}, [VERSION, VERSION | {"id": "41"}]),
        ({"mod_files": [FILE]}, [VERSION | {"version": "1.3"}]),
        ({"mod_files": [FILE]}, [VERSION | {"file": {"id": "31"}}]),
    ],
)
def test_unconfirmed_creation_keeps_receipt_and_does_not_repeat_post(files, versions):
    api = API(FILE, files, {"versions": versions})
    received = []
    with pytest.raises(NexusError) as error:
        publish(api, on_file=received.append)
    assert error.value.status is None
    assert received == ["30"]
    assert [path for method, path, _ in api.calls if method == "POST"] == ["/mod-files"]


def test_existing_chain_posts_only_confirmed_options_and_checks_strong_receipt():
    api = API({"file": FILE, "version": {"id": "40", "position": "2.0"}})
    assert publish(api, file_id="30", archive_previous=True, sync_version=True) == ("30", "40")
    assert api.calls == [
        (
            "POST",
            "/mod-files/30/versions",
            {
                "upload_id": UPLOAD,
                "name": "Patch",
                "version": "1.1",
                "file_category": "main",
                "description": "中文",
                "update_mod_version": True,
                "archive_existing_file": True,
            },
        )
    ]


@pytest.mark.parametrize(
    "receipt",
    [
        FILE,
        {"file": FILE, "version": {"id": "40?secret"}},
        {"file": {"id": "31"}, "version": {"id": "40"}},
        NexusError("响应丢失"),
    ],
)
def test_missing_or_mismatched_append_receipt_is_not_success(receipt):
    api = API(receipt)
    with pytest.raises(NexusError):
        publish(api, file_id="30")
    assert len(api.calls) == 1


def test_changelog_and_page_change_independent_and_only_chosen_fields():
    log = {"version": "1.1", "changelog": "修订术语"}
    api = API(log, {}, {})
    publisher = NexusPublisher(api, ACCOUNT)
    publisher.append_changelog("20", "1.1", "修订术语")
    publisher.update_page("20")
    publisher.update_page("20", description="[b]完成[/b]")
    publisher.update_page("20", summary="短简介")
    assert api.calls == [
        ("POST", "/mods/20/changelogs", log),
        ("PATCH", "/mods/20", {"description": "[b]完成[/b]"}),
        ("PATCH", "/mods/20", {"summary": "短简介"}),
    ]


def test_invalid_options_and_path_injection_do_not_write():
    api = API()
    with pytest.raises(NexusError):
        publish(api, archive_previous=True)
    with pytest.raises(NexusError):
        publish(api, file_id="../invalid")
    with pytest.raises(NexusError):
        NexusPublisher(api, ACCOUNT).update_page("20", description="  ")
    assert not api.calls


def test_changelog_lost_response_or_mismatch_not_replayed():
    api = API({"version": "1.0", "changelog": "修订术语"})
    with pytest.raises(NexusError, match="更新日志.*官网.*勿重复添加"):
        NexusPublisher(api, ACCOUNT).append_changelog("20", "1.1", "修订术语")
    assert len(api.calls) == 1
