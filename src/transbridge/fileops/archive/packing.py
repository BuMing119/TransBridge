# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import tempfile
import zipfile

from .contract import ArchiveCancelledError, ArchiveCapabilityError, is_cancelled


def pack(
    src_dir: str,
    archive_path: str,
    *,
    fmt: str = "zip",
    progress: Callable[[int, int], None] | None = None,
    cancellation: object | None = None,
) -> str:
    """Finish a ZIP/7z before replacing the destination, including on cancellation."""
    packer = {"zip": _pack_zip, "7z": _pack_7z}.get(fmt)
    if packer is None:
        raise ValueError(f"unsupported archive format for packing: {fmt}")
    destination = Path(archive_path)
    if destination.resolve().is_relative_to(Path(src_dir).resolve()):
        raise ValueError("output archive must be outside its source directory")

    def report(done, total):
        if is_cancelled(cancellation):
            raise ArchiveCancelledError()
        if progress is not None:
            progress(done, total)

    if is_cancelled(cancellation):
        raise ArchiveCancelledError()
    with tempfile.TemporaryDirectory(prefix=".tb_pack_", dir=destination.parent) as workspace:
        staged = Path(workspace) / destination.name
        packer(src_dir, str(staged), report)
        if is_cancelled(cancellation):
            raise ArchiveCancelledError()
        os.replace(staged, destination)
    return os.fspath(archive_path)


def _pack_zip(src_dir, archive_path, progress) -> str:
    source = Path(src_dir)
    files = [path for path in source.rglob("*") if path.is_file()]
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, path in enumerate(files, 1):
            archive.write(path, path.relative_to(source))
            if progress:
                progress(index, len(files))
    return os.fspath(archive_path)


def _pack_7z(src_dir, archive_path, progress) -> str:
    try:
        import py7zr
    except ImportError as exc:
        raise ArchiveCapabilityError("ARCHIVE_7Z_BACKEND_UNAVAILABLE: py7zr is not installed") from exc
    source = Path(src_dir)
    members = sorted(source.rglob("*"))
    with py7zr.SevenZipFile(archive_path, mode="w") as archive:
        for index, member in enumerate(members, 1):
            archive.write(member, arcname=member.relative_to(source).as_posix())
            if progress:
                progress(index, len(members))
    return os.fspath(archive_path)
