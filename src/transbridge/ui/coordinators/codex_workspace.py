# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Keep project identities in local settings and readable folder names in Documents."""

from contextlib import contextmanager
from itertools import count
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from PyQt6.QtCore import QLockFile, QSettings

from .codex_migration import copy_legacy_workspace

_PREFIX = "TransBridge-"


def ensure_directory(path: Path) -> Path:
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"工作区不能使用链接或联接点，请检查目录「{path.name}」。")
    path.mkdir(exist_ok=True)
    return path


def _prefixed(name: str) -> str:
    return name if name.startswith(_PREFIX) else f"{_PREFIX}{name}"


def _available(projects: Path, name: str) -> Path:
    base = _prefixed(name)
    taken = {item.name.casefold() for item in projects.iterdir()}
    candidate = base
    for index in count(2):
        if candidate.casefold() not in taken:
            return projects / candidate
        candidate = f"{base} ({index})"


def _identity(path: Path) -> str:
    # A different directory subsequently created under the same name is not ours.
    info = path.stat()
    return f"{info.st_dev}:{info.st_ino}"


def _remember(settings: QSettings, key: str, name: str, identity: str) -> None:
    settings.setValue(key, [name, identity])
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise ValueError("无法保存 Codex 工作区记录，请检查本机数据目录的写入权限。")


def _existing(projects: Path, settings: QSettings, key: str) -> Path | None:
    record = settings.value(key)
    if settings.status() != QSettings.Status.NoError:
        raise ValueError("无法读取 Codex 工作区记录，请检查本机数据目录。")
    if record is None:
        return None
    if not isinstance(record, list) or len(record) != 2 or not all(isinstance(item, str) for item in record):
        raise ValueError("Codex 工作区记录已损坏，请检查本机数据目录中的 workspaces.ini。")
    name, identity = record
    if not name or Path(name).name != name or name != name.rstrip(" .") or ":" in name:
        raise ValueError("Codex 工作区记录中的文件夹名无效。")
    previous = projects / name
    if previous.is_symlink() or previous.is_junction():
        raise ValueError("原 Codex 工作区已被替换为链接，请检查文档目录。")
    if previous.is_dir() and _identity(previous) == identity:
        if name.startswith(_PREFIX):
            return previous
        workspace = _available(projects, name)
        try:
            previous.rename(workspace)
        except OSError as exc:
            raise ValueError(
                f"无法将「{name}」改名为「{workspace.name}」。"
                "请关闭占用该文件夹的 Codex、终端或脚本，检查写入权限后重试。"
            ) from exc
        _remember(settings, key, workspace.name, identity)
        return workspace

    # A previous launch may have stopped between the rename and the settings sync.
    # Only recover a matching directory identity, never an unrelated namesake.
    if not name.startswith(_PREFIX):
        expected = re.compile(re.escape(_prefixed(name)) + r"(?: \([0-9]+\))?")
        for candidate in projects.iterdir():
            if not expected.fullmatch(candidate.name) or candidate.is_symlink() or candidate.is_junction():
                continue
            if candidate.is_dir() and _identity(candidate) == identity:
                _remember(settings, key, candidate.name, identity)
                return candidate
    return None


def _locate(projects: Path, data: Path, project_id: str, project_name: str) -> Path:
    settings = QSettings(str(data / "workspaces.ini"), QSettings.Format.IniFormat)
    # Settings keys are case insensitive and interpret slashes as group separators.
    key = project_id.encode().hex()
    if previous := _existing(projects, settings, key):
        return previous

    # The catalog allows 80 characters, including punctuation forbidden by Windows.
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", project_name).strip()[:80].rstrip(" .")
    workspace = _available(projects, name or "未命名工程")
    # Stage on the destination volume. Even a failed cross-drive copy leaves the old files intact.
    with TemporaryDirectory(dir=projects) as temporary:
        staged = ensure_directory(Path(temporary) / "workspace")
        copy_legacy_workspace(data.parent, project_id, staged)
        _remember(settings, key, workspace.name, _identity(staged))
        staged.rename(workspace)
    return workspace


@contextmanager
def project_workspace(documents: Path, local: Path, project_id: str, project_name: str):
    """Serialize folder allocation and guide installation across windows and processes."""
    if not project_id:
        raise ValueError("当前工程缺少标识，请重新打开工程。")
    for root in (documents, local):
        if not root.is_absolute() or root.drive.startswith("\\\\"):
            raise ValueError("请使用本机文档目录和本机数据目录。")
        root.parent.mkdir(parents=True, exist_ok=True)
        ensure_directory(root)
    documents_root = ensure_directory(documents / "TransBridge")
    projects = ensure_directory(documents_root / "Codex")
    data = ensure_directory(local / "Codex")
    lock = QLockFile(str(data / "workspace-setup.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(5000):
        raise ValueError("无法准备工作区，请等待其他窗口完成操作并检查本机数据目录的写入权限。")
    try:
        yield _locate(projects, data, project_id, project_name)
    finally:
        lock.unlock()
