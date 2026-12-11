# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from pathlib import Path
import stat
import zipfile

from ..archive_policy import ArchiveMember, ArchiveMemberType
from .contract import ArchiveCapabilityError, ArchiveExtractionError


class LibraryArchiveInspector:
    """Metadata adapters for the three supported archive libraries."""

    def list_members(self, archive_path: str) -> tuple[str, tuple[ArchiveMember, ...]]:
        suffix = Path(archive_path).suffix.lower()
        if suffix == ".zip":
            return "zip", self._list_zip(archive_path)
        if suffix == ".7z":
            return "7z", self._list_7z(archive_path)
        if suffix == ".rar":
            return "rar", self._list_rar(archive_path)
        raise ArchiveCapabilityError(f"ARCHIVE_FORMAT_UNAVAILABLE: unsupported archive format {suffix or '<none>'}")

    @staticmethod
    def _list_zip(archive_path: str) -> tuple[ArchiveMember, ...]:
        try:
            with zipfile.ZipFile(archive_path) as archive:
                return tuple(_zip_member(info) for info in archive.infolist())
        except zipfile.BadZipFile as exc:
            raise ArchiveExtractionError("ARCHIVE_CORRUPT", "ZIP central directory is invalid") from exc

    @staticmethod
    def _list_7z(archive_path: str) -> tuple[ArchiveMember, ...]:
        try:
            import py7zr
        except ImportError as exc:
            raise ArchiveCapabilityError("ARCHIVE_7Z_BACKEND_UNAVAILABLE: py7zr is not installed") from exc
        try:
            with py7zr.SevenZipFile(archive_path, mode="r") as archive:
                return tuple(
                    ArchiveMember(
                        name=info.filename,
                        uncompressed_size=info.uncompressed,
                        compressed_size=info.compressed,
                        member_type=(
                            ArchiveMemberType.DIRECTORY
                            if info.is_directory
                            else ArchiveMemberType.FILE
                            if info.is_file
                            else ArchiveMemberType.SYMLINK
                            if info.is_symlink
                            else ArchiveMemberType.SPECIAL
                        ),
                    )
                    for info in archive.list()
                )
        except ArchiveCapabilityError:
            raise
        except Exception as exc:
            raise ArchiveExtractionError("ARCHIVE_CORRUPT", "7z metadata cannot be enumerated") from exc

    @staticmethod
    def _list_rar(archive_path: str) -> tuple[ArchiveMember, ...]:
        try:
            import rarfile
        except ImportError as exc:
            raise ArchiveCapabilityError("ARCHIVE_RAR_BACKEND_UNAVAILABLE: rarfile is not installed") from exc
        try:
            with rarfile.RarFile(archive_path) as archive:
                return tuple(
                    ArchiveMember(
                        name=info.filename,
                        uncompressed_size=info.file_size,
                        compressed_size=info.compress_size,
                        member_type=(
                            ArchiveMemberType.DIRECTORY
                            if info.is_dir()
                            else ArchiveMemberType.SYMLINK
                            if info.is_symlink()
                            else ArchiveMemberType.FILE
                            if info.is_file()
                            else ArchiveMemberType.SPECIAL
                        ),
                    )
                    for info in archive.infolist()
                )
        except Exception as exc:
            raise ArchiveExtractionError("ARCHIVE_CORRUPT", "RAR metadata cannot be enumerated") from exc


def _zip_member(info: zipfile.ZipInfo) -> ArchiveMember:
    mode = (info.external_attr >> 16) & 0xFFFF
    if info.is_dir():
        member_type = ArchiveMemberType.DIRECTORY
    elif stat.S_ISLNK(mode):
        member_type = ArchiveMemberType.SYMLINK
    elif stat.S_IFMT(mode) and not stat.S_ISREG(mode):
        member_type = ArchiveMemberType.SPECIAL
    else:
        member_type = ArchiveMemberType.FILE
    return ArchiveMember(info.filename, info.file_size, info.compress_size, member_type)
