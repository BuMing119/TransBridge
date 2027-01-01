# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Translate one confirmed release step at a time to the Nexus v3 API."""

from collections.abc import Callable
from pathlib import Path

from transbridge.application.nexus.contracts import NexusAccount, NexusError

from .catalog_fields import identifier, object_field
from .client import NexusClient
from .files import list_files, list_versions
from .uploads import NexusUploads, Progress, StorageRequest, validate_upload_id


class NexusPublisher:
    """The release journal controls sequencing, permission checks and recovery."""

    def __init__(self, client: NexusClient, account: NexusAccount, *, storage: StorageRequest | None = None):
        self._client = client
        self._uploads = NexusUploads(client, account, storage=storage)

    def upload(
        self,
        path: Path | str,
        *,
        filename: str,
        on_created: Callable[[str], None],
        progress: Progress,
        cancelled: Callable[[], bool],
    ) -> str:
        return self._uploads.upload(
            path, filename=filename, on_created=on_created, progress=progress, cancelled=cancelled
        )

    def upload_state(self, upload_id: str) -> str:
        return self._uploads.upload_state(upload_id)

    def publish(
        self,
        upload_id: str,
        *,
        mod_id: str,
        file_id: str | None,
        name: str,
        version: str,
        category: str,
        description: str,
        archive_previous: bool,
        sync_version: bool,
        on_file: Callable[[str], None] | None = None,
    ) -> tuple[str, str]:
        fields: dict[str, str | bool] = {
            "upload_id": validate_upload_id(upload_id),
            "name": name,
            "version": version,
            "file_category": category,
            "description": description,
            "update_mod_version": sync_version,
        }
        if file_id is not None:
            fields["archive_existing_file"] = archive_previous
            endpoint = f"/mod-files/{identifier(file_id)}/versions"
            data = object_field(self._client.request("POST", endpoint, json=fields), "data")
            file = data.get("file")
            created = data.get("version")
            if not isinstance(file, dict) or file.get("id") != file_id or not isinstance(created, dict):
                raise NexusError("无法确认新版是否已发布到所选文件。请到官网查看，暂勿重复发布。")
            return file_id, identifier(created.get("id"))

        if archive_previous:
            raise NexusError("新增文件没有旧版本，请取消归档选项。")
        fields["mod_id"] = identifier(mod_id)
        data = object_field(self._client.request("POST", "/mod-files", json=fields), "data")
        new_id = identifier(data.get("id"))
        if on_file is not None:
            on_file(new_id)
        # The creation receipt identifies the new chain, not a version. Verify
        # membership and require a unique first version before claiming success.
        try:
            if not any(item.file_id == new_id for item in list_files(self._client, mod_id)):
                raise NexusError("汉化页面暂时看不到新文件，请稍后刷新。")
            versions = list_versions(self._client, new_id)
        except NexusError as exc:
            # A failed GET after creation does not mean the POST was rejected.
            raise NexusError("已添加文件，暂时无法读取版本。请稍后查看发布记录，勿重复发布。") from exc
        if len(versions) != 1 or (versions[0].name, versions[0].version, versions[0].category) != (
            name,
            version,
            category,
        ):
            raise NexusError("已添加文件，无法确认版本是否正确。请到官网查看，勿重复发布。")
        return new_id, versions[0].version_id

    def append_changelog(self, mod_id: str, version: str, changelog: str) -> None:
        fields = {"version": version, "changelog": changelog}
        response = self._client.request("POST", f"/mods/{identifier(mod_id)}/changelogs", json=fields)
        data = object_field(response, "data")
        if any(data.get(key) != value for key, value in fields.items()):
            raise NexusError("无法确认更新日志是否已保存。请到官网查看，勿重复添加。")

    def update_page(self, mod_id: str, *, summary: str | None = None, description: str | None = None) -> None:
        fields = {}
        if summary is not None:
            fields["summary"] = summary
        if description is not None:
            fields["description"] = description
        if any(not value.strip() for value in fields.values()):
            raise NexusError("请填写要修改的简介或正文，保留原文可取消勾选。")
        if fields:
            self._client.request("PATCH", f"/mods/{identifier(mod_id)}", json=fields)
