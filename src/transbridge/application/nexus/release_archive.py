# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read a distributable archive without unpacking it into a user's directory."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
import stat
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.fileops.archive import ArchiveExtractionError, ArchiveExtractor, inspect_archive as inspect_members
from transbridge.fileops.archive_policy import ArchivePolicy, ArchivePolicyError

from .contracts import NexusError
from .fomod import FomodSummary
from .privacy import safe_detail, validate_public_text


@dataclass(frozen=True, slots=True)
class ReleaseArchive:
    path: str
    size: int
    sha256: str
    members: tuple[str, ...]
    fomod: FomodSummary | None = None


_PRIVATE_PARTS = frozenset({
    ".transbridge",
    ".git",
    "backups",
    "logs",
    "id_rsa",
    "id_ed25519",
})
_CREDENTIAL_OR_BACKUP = re.compile(r"^(?:api[_-]?key|secrets?|credentials?|\.env|tokens?)(?:\.|$)|\.bak[.-]")
_PRIVATE_SUFFIXES = (
    ".transbridge",
    ".sqlite",
    ".sqlite3",
    ".db",
    "-wal",
    "-shm",
    ".log",
    ".bak",
    ".backup",
    ".tmp",
    ".env",
    ".key",
    ".pem",
    ".pfx",
    ".p12",
    ".zip",
    ".rar",
    ".7z",
    "~",
)
_GAME_SUFFIXES = (".esp", ".esm", ".esl", ".bsa", ".strings", ".ilstrings", ".dlstrings")
_ARCHIVE_PROBLEMS = {
    "ARCHIVE_MEMBER_LINK": "包含链接或目录联接",
    "ARCHIVE_MEMBER_SPECIAL": "包含特殊文件",
    "ARCHIVE_DUPLICATE_PATH": "文件重名",
    "ARCHIVE_PATH_UNSAFE": "文件路径不安全",
    "ARCHIVE_COUNT_LIMIT": "文件数量过多",
    "ARCHIVE_DEPTH_LIMIT": "目录层数过多",
    "ARCHIVE_FILE_SIZE_LIMIT": "单个文件过大",
    "ARCHIVE_TOTAL_SIZE_LIMIT": "解压后体积过大",
    "ARCHIVE_COMPRESSION_RATIO_LIMIT": "压缩比过高",
}


def _game_content(name: str) -> bool:
    if name.endswith(_GAME_SUFFIXES):
        return True
    relative = "/" + name
    if relative.endswith(("/fomod/moduleconfig.xml", "/fomod/info.xml")):
        return True
    if "/interface/translations/" in relative:
        return name.endswith(".txt")
    return "/skse/plugins/dynamicstringdistributor/" in relative and name.endswith(".json")


def _validated_members(archive: str, required: tuple[str, ...]) -> tuple[str, ...]:
    manifest = inspect_members(archive)
    if not manifest.files:
        raise NexusError("汉化包是空的，请重新选择或打包。")
    files = {member.name.casefold(): member for member in manifest.files}
    for member in manifest.members:
        name = member.name.casefold()
        if re.search(r'[<>"|?*\x00-\x1f]', name):
            raise NexusError("文件路径不符合 Windows 命名规则，请改名后重新打包。")
        validate_public_text(member.name)
        path = PurePosixPath(name)
        if any(
            part in _PRIVATE_PARTS or part.endswith(_PRIVATE_SUFFIXES) or _CREDENTIAL_OR_BACKUP.search(part)
            for part in path.parts
        ):
            raise NexusError(f"请从汉化包中移除 {safe_detail(member.name)}，以免发布私有数据或其他压缩包。")
        if any(parent.as_posix() in files for parent in path.parents):
            raise NexusError("包内文件和文件夹重名，请改名后重新打包。")
    if any(not member.uncompressed_size and _game_content(name) for name, member in files.items()):
        raise NexusError("游戏文件为空，请重新导出。")
    if not any(_game_content(name) for name in files):
        raise NexusError("找不到游戏文件，请检查插件、字符串、DSD 或 FOMOD 目录。")
    for expected in required:
        key = ArchivePolicy.normalize_member_name(expected).casefold()
        if key not in files or not files[key].uncompressed_size:
            raise NexusError(f"缺少必需文件或文件为空，请重新导出 {safe_detail(expected)}。")
    return tuple(member.name for member in manifest.files)


def _check_installer(archive: str, members: tuple[str, ...]) -> None:
    """Only materialise installer manifests. Dependency checks about the user's game are not archive inputs."""
    configs = [name for name in members if ("/" + name.casefold()).endswith("/fomod/moduleconfig.xml")]
    if not configs:
        return
    directory = Path(archive).parent / "installer"
    ArchiveExtractor().extract(archive, directory, files=configs)
    paths = {name.casefold() for name in members}
    folders = {parent.as_posix() for name in paths for parent in PurePosixPath(name).parents}
    for config in configs:
        root = PurePosixPath(config.casefold()).parent.parent
        try:
            with (directory / config).open("rb") as stream:
                for _, element in ET.iterparse(stream):
                    tag = element.tag.rsplit("}", 1)[-1].casefold()
                    source = element.get("source", "").replace("\\", "/").removeprefix("./")
                    element.clear()
                    if tag not in {"file", "folder"} or not source or (tag == "folder" and source == "."):
                        continue
                    relative = ArchivePolicy.normalize_member_name(source).casefold()
                    path = (root / relative).as_posix()
                    if path not in (paths if tag == "file" else folders):
                        kind = "文件" if tag == "file" else "目录"
                        raise NexusError(f"FOMOD 安装时需要{kind} {safe_detail(path)}，请补齐后重新打包。")
        except (ET.ParseError, LookupError) as exc:
            raise NexusError("读不到 FOMOD 的安装配置，请检查 ModuleConfig.xml。") from exc


def _check_data(path: str) -> None:
    # The shared inspector only reads the directory. Test the member streams
    # after checking the extraction budget so damaged payloads cannot pass.
    try:
        if path.endswith(".zip"):
            with ZipFile(path) as archive:
                # zipfile truncates names at NUL. Directory entries may also
                # carry a symlink bit despite ending in a slash.
                if any(
                    "\0" in info.orig_filename or stat.S_ISLNK(info.external_attr >> 16) for info in archive.infolist()
                ):
                    raise NexusError("汉化包包含链接或无效路径，请移除后重新打包。")
                corrupt = archive.testzip()
        else:
            from py7zr import SevenZipFile

            with SevenZipFile(path) as archive:
                corrupt = archive.testzip()
    except NexusError:
        raise
    except Exception as exc:
        raise NexusError("无法读取汉化包，请检查文件是否损坏或加密。") from exc
    if corrupt is not None:
        raise NexusError("汉化包已损坏，请重新打包。")


@contextmanager
def _snapshot(path: Path) -> Iterator[str]:
    suffix = path.suffix.casefold()
    if suffix not in {".zip", ".7z"}:
        raise NexusError("请选择 ZIP 或 7z 格式的汉化包。")
    if not path.is_file() or path.is_symlink():
        raise NexusError("汉化包不存在或是链接，请重新选择本地文件。")
    try:
        workspace = TemporaryDirectory(prefix="transbridge-nexus-")
    except OSError as exc:
        raise NexusError("无法创建临时文件夹，请检查写入权限和磁盘空间。") from exc
    with workspace as directory:
        snapshot = str(Path(directory) / ("release" + suffix))
        try:
            OsPublishFilesystem().copy_exclusive(str(path), snapshot, mode=0o600)
        except OSError as exc:
            raise NexusError("无法复制汉化包，请检查读取权限和磁盘空间。") from exc
        yield snapshot


def inspect_archive(
    path: str | Path,
    *,
    required: tuple[str, ...] = (),
    expected_sha256: str | None = None,
    fomod: FomodSummary | None = None,
) -> ReleaseArchive:
    source = Path(path).absolute()
    with _snapshot(source) as snapshot:
        try:
            members = _validated_members(snapshot, required)
            _check_data(snapshot)
            _check_installer(snapshot, members)
            stamp = OsPublishFilesystem().fingerprint(snapshot)
        except ArchivePolicyError as exc:
            problem = _ARCHIVE_PROBLEMS.get(exc.diagnostic.code, "无法安全解压")
            member = exc.diagnostic.member
            where = f"（{safe_detail(member)}）" if member else ""
            raise NexusError(f"汉化包{problem}{where}，请重新打包。") from exc
        except (OSError, ArchiveExtractionError, ValueError) as exc:
            raise NexusError("汉化包无法打开，请检查文件格式或重新打包。") from exc
        if not stamp.sha256:
            raise NexusError("汉化包的临时副本已丢失，请重新选择。")
        if fomod is not None and stamp.sha256 != expected_sha256:
            raise NexusError("安装包与审校结果不符，请回到 FOMOD 重新审校并生成安装包。")
        if expected_sha256 is not None and stamp.sha256 != expected_sha256:
            raise NexusError("汉化包内容已改变，请重新选择并确认。")
        return ReleaseArchive(str(source), stamp.size_bytes, stamp.sha256, members, fomod)


@contextmanager
def verified_copy(archive: ReleaseArchive) -> Iterator[str]:
    """Keep the exact checked bytes available until the transport is done."""
    with _snapshot(Path(archive.path)) as snapshot:
        try:
            stamp = OsPublishFilesystem().fingerprint(snapshot)
        except OSError as exc:
            raise NexusError("读不到汉化包，请重新选择。") from exc
        if (stamp.size_bytes, stamp.sha256) != (archive.size, archive.sha256):
            raise NexusError("汉化包已变化，请重新选择并确认。")
        yield snapshot
