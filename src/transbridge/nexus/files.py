# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read the distinct file chains and all their versions without inferring an order."""

from transbridge.application.nexus.contracts import (
    DownloadId,
    FileId,
    FileVersion,
    ModFile,
    ModId,
    NexusError,
    VersionId,
)

from .catalog_fields import identifier, object_field, rows, text_field
from .client import NexusClient


def list_files(client: NexusClient, mod_id: str) -> tuple[ModFile, ...]:
    payload = client.request("GET", f"/mods/{identifier(mod_id)}/files")
    files = tuple(
        ModFile(ModId(mod_id), FileId(identifier(row.get("id"))), text_field(row, "name"))
        for row in rows(object_field(payload, "data"), "mod_files")
    )
    if len({file.file_id for file in files}) != len(files):
        raise NexusError("同一文件在列表中出现多次，请刷新后重试。")
    return files


def _read_version(row: dict, file_id: str) -> FileVersion:
    if object_field(row, "file").get("id") != file_id:
        raise NexusError("这个版本不属于所选文件，请重新选择版本。")
    size = row.get("size_in_bytes")
    if type(size) is not int or size < 0:
        raise NexusError("无法确认文件大小，请刷新文件列表。")
    download_id = text_field(row, "game_scoped_id")
    if not download_id.isascii() or not download_id.isdigit():
        raise NexusError("无法找到这个版本的下载链接，请到官网查看。")
    return FileVersion(
        file_id=FileId(file_id),
        version_id=VersionId(identifier(row.get("id"))),
        version=text_field(row, "version"),
        position=text_field(row, "position"),
        game_scoped_id=DownloadId(download_id),
        name=text_field(row, "name"),
        category=text_field(row, "category"),
        uploaded_at=text_field(row, "uploaded_at"),
        size_in_bytes=size,
    )


def list_versions(client: NexusClient, file_id: str) -> tuple[FileVersion, ...]:
    payload = client.request("GET", f"/mod-files/{identifier(file_id)}/versions")
    versions = tuple(_read_version(row, file_id) for row in rows(object_field(payload, "data"), "versions"))
    if len({item.version_id for item in versions}) != len(versions):
        raise NexusError("同一版本在列表中出现多次，请刷新后重试。")
    return versions
