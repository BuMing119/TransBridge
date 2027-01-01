# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate the selected outputs without inferring members from the source directory."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from sse_bsa import BSAArchive

from transbridge.application.io.plugin_localized_sources import localized_plugin_header
from transbridge.application.io.publish import FileFingerprint, OsPublishFilesystem
from transbridge.fileops.archive_policy import (
    ArchiveMember,
    ArchiveMemberType,
    ArchivePolicy,
    ArchivePolicyError,
)
from transbridge.parser.localized_resources import BASE_GAME_PLUGINS, STRINGS_SUFFIXES
from transbridge.parser.localized_string_records import parse_records

if TYPE_CHECKING:
    from .manifest import PackageMember

PLUGIN_SUFFIXES = {".esp", ".esm", ".esl"}


class PackageError(ValueError):
    """The proposed package is incomplete or cannot safely be built."""


def archive_problem(error: ArchivePolicyError) -> str:
    """Keep library diagnostics on the exception chain, not in the file picker."""
    issue = error.diagnostic
    name = f"「{Path(issue.member).name}」" if issue.member else "所选文件"
    if issue.code == "ARCHIVE_DUPLICATE_PATH":
        return f"{name}在汉化包中重名。请只选一份，或分别打包。"
    if issue.code == "ARCHIVE_PATH_UNSAFE":
        return f"{name}的安装路径不安全。请检查文件名和所在文件夹。"
    if issue.code == "ARCHIVE_DEPTH_LIMIT":
        return f"{name}所在的文件夹层级太深。请精简目录后重新打包。"
    if issue.code in {"ARCHIVE_MEMBER_LINK", "ARCHIVE_MEMBER_SPECIAL"}:
        return f"{name}无法作为普通文件解压。请移除链接或特殊文件后重试。"
    if issue.code == "ARCHIVE_FILE_SIZE_LIMIT":
        return f"{name}太大，无法打包。请检查是否误选了原版文件。"
    if issue.code == "ARCHIVE_COMPRESSION_RATIO_LIMIT":
        return f"{name}的压缩比例异常。请检查文件内容，或换一种压缩格式。"
    if issue.code == "ARCHIVE_COUNT_LIMIT":
        return "文件数量超出限制。请减少所选文件，分开打包。"
    return "所选文件的总大小超出限制。请分开打包。"


def reject_links(path: Path) -> None:
    if any(part.is_symlink() or part.is_junction() for part in (path, *path.parents)):
        raise PackageError(f"「{path.name}」的路径中有链接。请直接选择文件或文件夹的实际位置。")


def _entry(member: PackageMember) -> ArchiveMember:
    path = member.path
    reject_links(path)
    if not path.is_file():
        raise PackageError(f"找不到文件「{path.name}」。请重新选择或导出。")
    if not (size := path.stat().st_size):
        raise PackageError(f"「{path.name}」是空文件。请重新导出。")
    return ArchiveMember(member.relative_path, size, None, ArchiveMemberType.FILE)


def _strings_owner(path: PurePosixPath) -> str:
    stem, _, language = path.stem.rpartition("_")
    if not stem or not language or path.suffix.casefold() not in STRINGS_SUFFIXES:
        raise PackageError(f"「{path.name}」的 Strings 文件名无效。请保留插件名和语言，如 Demo_English.strings。")
    return stem.casefold()


def _bsa_owner(member: PackageMember) -> str:
    """Only translation-only archives with a single matching plugin are eligible."""
    path = member.path
    try:
        archive = BSAArchive(path)
        if not archive.files:
            raise PackageError(f"「{path.name}」里没有文件。请重新导出 BSA。")
        if archive.header.file_count != len(archive.files):
            raise PackageError(f"「{path.name}」里的文件数量与目录不符。请重新导出 BSA。")
        owners = set()
        for item in archive.files:
            relative = PurePosixPath(str(item).replace("\\", "/"))
            if relative.parent.as_posix().casefold() != "strings":
                raise PackageError(f"「{path.name}」还含有「{relative.name}」。请选择只含 Strings 的 BSA。")
            owners.add(_strings_owner(relative))
            if not member.artifact_sha256:
                # Manually chosen archives have not passed the plugin export
                # validator. A Strings extension alone is insufficient.
                with archive.get_file_stream(item) as stream:
                    parse_records(stream.read(), relative.suffix.casefold() != ".strings", input_encoding=None)
        if len(owners) != 1:
            raise PackageError(f"「{path.name}」含有多个插件的 Strings。请按插件分别导出 BSA。")
        owner = owners.pop()
        expected = "skyrim - interface" if owner in BASE_GAME_PLUGINS else owner
        if expected != path.stem.casefold():
            raise PackageError(f"「{path.name}」与包里的 Strings 不匹配。请检查 BSA 是否改过名。")
        return owner
    except PackageError:
        raise
    except Exception as exc:
        # sse-bsa raises several untyped parse errors on malformed archives.
        raise PackageError(f"无法读取「{path.name}」里的 Strings。请重新导出 BSA。") from exc


def _validate_layout(members: tuple[PackageMember, ...]) -> None:
    plugins: dict[str, PackageMember] = {}
    resources: dict[str, tuple[str, str]] = {}
    for member in members:
        path, relative = member.path, member.relative_path
        suffix = path.suffix.casefold()
        if member.kind == "dsd":
            from .dsd import validate_dsd_member

            validate_dsd_member(path, relative)
            continue
        if member.kind == "plugin" and suffix in PLUGIN_SUFFIXES and relative == path.name:
            with path.open("rb") as stream:
                header = stream.read(24)
            if (
                len(header) < 24
                or header[:4] != b"TES4"
                or 24 + int.from_bytes(header[4:8], "little") > path.stat().st_size
            ):
                raise PackageError(f"无法识别插件「{path.name}」。文件可能已损坏，请重新导出。")
            if localized_plugin_header(header):
                if path.stem.casefold() in plugins:
                    raise PackageError(f"「{path.name}」与另一个插件共用同名 Strings。请分别打包。")
                plugins[path.stem.casefold()] = member
            continue
        if member.kind == "strings" and relative == f"Strings/{path.name}":
            owner = _strings_owner(PurePosixPath(relative))
            try:
                parse_records(path.read_bytes(), suffix != ".strings", input_encoding=None)
            except ValueError as exc:
                raise PackageError(f"无法读取「{path.name}」。请重新导出 Strings。") from exc
        elif member.kind == "bsa" and suffix == ".bsa" and relative == path.name:
            owner = _bsa_owner(member)
        else:
            raise PackageError(f"不支持「{path.name}」的格式或安装位置。请从导出结果中选择文件。")
        identity = (member.kind, member.source_id)
        kind, source = resources.setdefault(owner, identity)
        if member.kind != kind:
            raise PackageError(f"「{owner}」同时选了 BSA 和散装 Strings。请只保留一种。")
        if member.source_id != source:
            raise PackageError(f"「{owner}」的 Strings 来自不同的插件。请只保留与插件配套的文件。")
    for stem, plugin in plugins.items():
        if stem not in resources or resources[stem][1] != plugin.source_id:
            raise PackageError(f"「{plugin.path.name}」缺少配套文件。请一并选择它的 Strings 或 BSA。")


def validate_members(members: tuple[PackageMember, ...]) -> tuple[FileFingerprint, ...]:
    if not members:
        raise PackageError("请至少选择一个要打包的文件。")
    scopes = {(m.project_id, m.variant_id, m.variant_revision, m.scheme_id, m.scheme_revision) for m in members}
    if len(scopes) != 1:
        raise PackageError("所选文件来自不同的工程、翻译版本或译名方案。请分别打包。")
    try:
        ArchivePolicy().evaluate((_entry(m) for m in members), archive_format="package")
    except ArchivePolicyError as exc:
        raise PackageError(archive_problem(exc)) from exc
    filesystem = OsPublishFilesystem()
    fingerprints = tuple(filesystem.fingerprint(str(m.path)) for m in members)
    for member, evidence in zip(members, fingerprints, strict=True):
        if not evidence.exists or (member.artifact_sha256 and member.artifact_sha256 != evidence.sha256):
            raise PackageError(f"「{member.path.name}」在导出后有改动。请重新导出再打包。")
    _validate_layout(members)
    return fingerprints
