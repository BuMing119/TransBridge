# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage an original mod archive and expose it only after size and policy checks."""

from collections.abc import Callable
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from transbridge.fileops.archive import ArchiveExtractionError, inspect_archive

from .contracts import GAME_DOMAIN, FileVersion, ModPage, NexusError


class WebDownloadRequired(NexusError):
    """Direct download unavailable. Offer the official files tab and local picker."""


def file_page(page: ModPage, version: FileVersion) -> str:
    if page.game_domain != GAME_DOMAIN or type(page.page_id) is not int or page.page_id < 1:
        raise NexusError("请选择《天际特别版》的 Mod 页面。")
    link = f"{page.url}?tab=files"
    if _valid_id(version.game_scoped_id):
        return f"{link}&file_id={version.game_scoped_id}"
    return link


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None


def download_id(version: FileVersion) -> str:
    if not _valid_id(version.game_scoped_id) or type(version.size_in_bytes) is not int or version.size_in_bytes < 1:
        raise WebDownloadRequired("这个版本无法直接下载。请从官网下载，再选择原版压缩包。")
    return version.game_scoped_id


def _archive_suffix(path: Path) -> str:
    # Never use a filename from the signed URL or the server's Content-Disposition.
    with path.open("rb") as source:
        magic = source.read(8)
    if magic.startswith(b"PK\x03\x04"):
        return ".zip"
    if magic.startswith(b"7z\xbc\xaf\x27\x1c"):
        return ".7z"
    if magic.startswith(b"Rar!\x1a\x07"):
        return ".rar"
    raise NexusError("无法识别下载的文件，请从官网下载 ZIP、7z 或 RAR 格式的原版压缩包。")


def save_download(
    version: FileVersion,
    directory: Path | str,
    receive: Callable[[Callable[[bytes], None]], None],
    *,
    checkpoint: Callable[[], None],
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Stream without persisting an authorization link or clobbering another download."""
    identifier = download_id(version)
    expected = version.size_in_bytes
    checkpoint()
    if not directory:
        raise NexusError("请先选择下载文件夹。")
    folder = Path(directory)
    stem = f"{GAME_DOMAIN}-{identifier}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if any((folder / f"{stem}.{ext}").exists() for ext in ("zip", "7z", "rar")):
            raise NexusError("已有同名压缩包。请选择已有文件，或换个文件夹下载。")
        with TemporaryDirectory(prefix=".tb_download_", dir=folder) as temporary:
            partial = Path(temporary) / "download.part"
            received = 0
            with partial.open("xb") as output:

                def write(chunk: bytes) -> None:
                    nonlocal received
                    checkpoint()
                    received += len(chunk)
                    if received > expected:
                        raise NexusError("下载的文件比官网标注的更大，请检查版本后重试。")
                    try:
                        output.write(chunk)
                    except OSError as exc:
                        raise NexusError("无法保存压缩包，请检查文件夹权限和磁盘空间。") from exc
                    if progress:
                        progress(received, expected)

                receive(write)
            checkpoint()
            if received != expected:
                raise NexusError("下载未完成，请检查网络后重试。")
            staged = partial.rename(partial.with_suffix(_archive_suffix(partial)))
            try:
                manifest = inspect_archive(staged)
            except (ValueError, ArchiveExtractionError) as exc:
                raise NexusError("压缩包已损坏或存在安全风险，请到官网检查文件。") from exc
            if not manifest.files:
                raise NexusError("下载的压缩包是空的，请到官网检查文件。")
            checkpoint()
            destination = folder / f"{stem}{staged.suffix}"
            # rename is exclusive on Windows. On POSIX, create a link without replacing an existing path.
            if os.name == "nt":
                staged.rename(destination)
            else:
                destination.hardlink_to(staged)
            return destination
    except FileExistsError as exc:
        raise NexusError("已有同名压缩包。请选择已有文件，或换个文件夹下载。") from exc
    except OSError as exc:
        raise NexusError("无法保存压缩包，请检查文件夹权限和磁盘空间。") from exc
