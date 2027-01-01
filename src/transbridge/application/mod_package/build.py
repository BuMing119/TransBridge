# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage only confirmed files and expose a verified archive in one filesystem operation."""

from collections.abc import Callable
import os
from pathlib import Path, PurePosixPath
import tempfile

from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.fileops.archive import (
    ArchiveCancelledError,
    ArchiveCapabilityError,
    ArchiveExtractionError,
    ArchiveExtractor,
    pack,
)
from transbridge.fileops.archive.contract import is_cancelled
from transbridge.fileops.archive_policy import ArchiveMemberType, ArchivePolicyError
from transbridge.filesystem_paths import extended_path

from .manifest import PackageManifest
from .validation import PackageError, archive_problem, reject_links


def _check_cancelled(cancellation: object | None) -> None:
    cancelled = cancellation() if callable(cancellation) else is_cancelled(cancellation)
    if cancelled:
        raise ArchiveCancelledError()


def _stage(manifest: PackageManifest, stage: Path, cancellation: object | None) -> None:
    filesystem = OsPublishFilesystem()
    for member, evidence in zip(manifest.members, manifest.fingerprints, strict=True):
        _check_cancelled(cancellation)
        reject_links(member.path)
        output = stage / member.relative_path
        output.parent.mkdir(exist_ok=True, parents=True)
        with member.path.open("rb") as source, output.open("xb") as target:
            while data := source.read(1024 * 1024):
                _check_cancelled(cancellation)
                target.write(data)
        if filesystem.fingerprint(str(output)).sha256 != evidence.sha256:
            raise PackageError(f"「{member.path.name}」在预览后有改动。请重新选择文件并预览。")


def _verify(manifest: PackageManifest, archive: Path, cancellation: object | None) -> None:
    # Read back actual bytes. Both a missing dependency and a same-size corrupt
    # member must fail before an older package is replaced.
    unpacked = archive.parent / "readback"
    result = ArchiveExtractor().extract(
        archive,
        unpacked,
        cancellation=cancellation,
        progress=lambda *_: _check_cancelled(cancellation),
    )
    expected = {m.relative_path: fp.sha256 for m, fp in zip(manifest.members, manifest.fingerprints, strict=True)}
    directories = {p.as_posix() for name in expected for p in PurePosixPath(name).parents}
    extra_directory = any(
        item.member_type is ArchiveMemberType.DIRECTORY and item.name not in directories
        for item in result.manifest.members
    )
    if extra_directory or set(expected) != {item.name for item in result.manifest.files}:
        raise PackageError("汉化包里的文件与预览不一致，已停止保存。请重新选择文件并打包。")
    filesystem = OsPublishFilesystem()
    for name, digest in expected.items():
        _check_cancelled(cancellation)
        if filesystem.fingerprint(str(unpacked / name)).sha256 != digest:
            raise PackageError(f"「{name}」压缩前后内容不同，已停止保存。请重新打包。")


def build_package(
    manifest: PackageManifest,
    target: str | Path,
    *,
    overwrite: bool = False,
    cancellation: object | None = None,
    progress: Callable[[int, int], None] | None = None,
    on_verified: Callable[[str], None] | None = None,
) -> Path:
    """Run on a worker. Cancellation never removes a previous archive."""
    destination = extended_path(target)
    fmt = destination.suffix.lower().lstrip(".")
    if fmt not in {"zip", "7z"}:
        raise PackageError("汉化包文件名请以 .zip 或 .7z 结尾。")
    _check_cancelled(cancellation)
    filesystem = OsPublishFilesystem()
    reject_links(destination)
    if destination.exists():
        if not destination.is_file():
            raise PackageError(f"「{destination.name}」已被文件夹占用。请换个文件名。")
        if not overwrite:
            raise PackageError(f"「{destination.name}」已存在。请换个文件名或确认覆盖。")
    if not filesystem.atomic_replace_supported(str(destination)):
        raise PackageError("无法在此位置安全保存汉化包。请选择本机上的文件夹。")
    original = filesystem.fingerprint(str(destination))
    destination.parent.mkdir(exist_ok=True, parents=True)

    def report(done: int, total: int) -> None:
        if progress is not None:
            progress(done, total)
        _check_cancelled(cancellation)

    # Nested DSD directories and readback staging may exceed MAX_PATH even
    # when the final archive has a short name.
    with tempfile.TemporaryDirectory(prefix=".tb_package_", dir=extended_path(destination.parent, force=True)) as temp:
        stage = Path(temp) / "contents"
        archive = Path(temp) / f"result.{fmt}"
        _stage(manifest, stage, cancellation)
        try:
            pack(str(stage), str(archive), fmt=fmt, progress=report, cancellation=cancellation)
            _verify(manifest, archive, cancellation)
        except (ArchiveCancelledError, PackageError):
            raise
        except ArchiveCapabilityError as exc:
            raise PackageError("当前无法使用 7z 压缩。请改用 ZIP。") from exc
        except ArchivePolicyError as exc:
            raise PackageError(archive_problem(exc)) from exc
        except (ArchiveExtractionError, ValueError) as exc:
            raise PackageError("无法解压检查新生成的汉化包，已停止保存。请检查剩余磁盘空间后重试。") from exc
        if on_verified is not None:
            digest = filesystem.fingerprint(str(archive)).sha256
            if digest is None:
                raise PackageError("保存前找不到刚生成的汉化包。请检查保存位置并重新打包。")
            on_verified(digest)
        reject_links(destination)
        if filesystem.fingerprint(str(destination)) != original:
            raise PackageError(f"打包期间「{destination.name}」有改动，未覆盖。请检查文件或换个名字保存。")
        _check_cancelled(cancellation)
        if original.exists:
            filesystem.atomic_replace(str(archive), str(destination))
        elif os.name == "nt":
            # Windows rename is exclusive and also works on non-NTFS volumes.
            archive.rename(destination)
        else:
            # Exclusive publication also protects a competing window creating
            # this name between the conflict check and the final OS call.
            destination.hardlink_to(archive)
    return destination
