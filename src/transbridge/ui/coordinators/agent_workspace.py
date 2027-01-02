# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One shared agent workspace in Documents with a separate reference folder per project."""

from contextlib import contextmanager
from dataclasses import dataclass
from itertools import count
import logging
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from PyQt6.QtCore import QLockFile, QSettings, QStandardPaths

from transbridge.config.storage_location import location_directory
from transbridge.filesystem_paths import extended_path

from .agent_guides import install_guides, regular_guide
from .codex_migration import copy_legacy_workspace

WORKSPACE_NAME = "TransBridge 工作台"
_INITIALIZED = "auto-connect/v1"
_LOG = logging.getLogger(__name__)


def _checked_path(path: Path) -> Path:
    native = extended_path(path)
    if native.is_symlink() or native.is_junction():
        raise ValueError(f"工作区不能使用链接或联接点，请检查目录「{path.name}」。")
    return native


def ensure_directory(path: Path) -> Path:
    _checked_path(path).mkdir(exist_ok=True)
    return path


def _available(folder: Path, base: str) -> Path:
    taken = {item.name.casefold() for item in extended_path(folder, force=True).iterdir()}
    candidate = base
    for index in count(2):
        if candidate.casefold() not in taken:
            return folder / candidate
        candidate = f"{base} ({index})"


def _identity(path: Path) -> str:
    # A different directory subsequently created under the same name is not ours.
    info = path.stat()
    return f"{info.st_dev}:{info.st_ino}"


def _remember(settings: QSettings, key: str, value: str, identity: str) -> None:
    settings.setValue(key, [value, identity])
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise ValueError("无法保存 外部 Agent 工作区记录，请检查本机数据目录的写入权限。")


def _existing(parent: Path, settings: QSettings, key: str, *, legacy: bool = False) -> Path | None:
    record = settings.value(key)
    if settings.status() != QSettings.Status.NoError:
        raise ValueError("无法读取 外部 Agent 工作区记录，请检查本机数据目录。")
    if record is None:
        return None
    if not isinstance(record, list) or len(record) != 2 or not all(isinstance(item, str) for item in record):
        raise ValueError("外部 Agent 工作区记录已损坏，请检查本机数据目录中的 workspaces.ini。")
    name, identity = record
    if not name or Path(name).name != name or name != name.rstrip(" .") or ":" in name:
        raise ValueError("外部 Agent 工作区记录中的文件夹名无效。")
    previous = _checked_path(parent / name)
    if previous.is_dir() and _identity(previous) == identity:
        return parent / name

    # A previous launch may have stopped between the rename and the settings sync.
    # Only recover a matching directory identity, never an unrelated namesake.
    if legacy and not name.startswith("TransBridge-"):
        expected = re.compile(re.escape(f"TransBridge-{name}") + r"(?: \([0-9]+\))?")
        for candidate in extended_path(parent, force=True).iterdir():
            if not expected.fullmatch(candidate.name) or candidate.is_symlink() or candidate.is_junction():
                continue
            if candidate.is_dir() and _identity(candidate) == identity:
                return parent / candidate.name
    return None


def _shared_workspace(parent: Path, settings: QSettings) -> Path:
    workspace = parent / WORKSPACE_NAME
    if _existing(parent, settings, "workbench") == workspace:
        return workspace
    # Never open an unrelated folder as a trusted workbench, even after replacement.
    native = extended_path(workspace)
    if native.exists() or native.is_symlink() or native.is_junction():
        raise ValueError(f"工作区位置已被其他目录或文件占用，请先移开该项目。\n{workspace}")
    with TemporaryDirectory(dir=extended_path(parent, force=True)) as temporary:
        staged = ensure_directory(Path(temporary) / "workspace")
        _remember(settings, "workbench", WORKSPACE_NAME, _identity(staged))
        staged.rename(native)
    return workspace


def _knowledge_key(project_id: str) -> str:
    # Hex keeps case-distinct identities distinct on Windows and excludes path separators.
    if not project_id or not project_id.strip():
        raise ValueError("当前工程缺少标识，请重新核对工作台。")
    key = project_id.encode().hex()
    if len(key) > 240:
        raise ValueError("工程标识过长，无法创建资料目录。")
    return key


def _registered_knowledge(root: Path, settings: QSettings, key: str) -> Path | None:
    path = _existing(root, settings, f"knowledge/{key}")
    if path and not re.fullmatch(rf"project-{key}(?: \([0-9]+\))?", path.name):
        raise ValueError("工程资料目录与工程标识不符，请检查本机数据目录中的 workspaces.ini。")
    return path


def _knowledge(workspace: Path, data: Path, settings: QSettings, project_id: str) -> Path:
    key = _knowledge_key(project_id)
    root = ensure_directory(workspace / "knowledge")
    if previous := _registered_knowledge(root, settings, key):
        return previous
    target = _available(root, f"project-{key}")
    legacy = _existing(workspace.parent, settings, key, legacy=True)
    if legacy == workspace:
        raise ValueError("原工程目录与共享工作区重叠，请检查工作区记录。")
    # Older installs used AppData. A verified Documents copy supersedes that version.
    source = legacy or data / f"project-{key}"
    with TemporaryDirectory(dir=extended_path(workspace.parent, force=True)) as temporary:
        staged = ensure_directory(Path(temporary) / "project")
        copy_legacy_workspace(source, staged / "legacy")
        _remember(settings, f"knowledge/{key}", target.name, _identity(staged))
        staged.rename(extended_path(target))
    return target


def documents_directory() -> Path:
    """Follow Windows' Documents location, including folder redirection."""
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    if not location:
        raise ValueError("找不到系统文档目录，请检查 Windows 的文档文件夹设置。")
    return Path(location)


def _roots(*, create: bool) -> tuple[Path, Path]:
    documents, local = documents_directory(), location_directory()
    for root in (documents, local):
        if not root.is_absolute() or root.drive.startswith("\\\\"):
            raise ValueError("请使用本机文档目录和本机数据目录。")
        if create:
            extended_path(root.parent).mkdir(parents=True, exist_ok=True)
    # Retain the original directory and registry for existing scripts, references and Codex projects.
    projects, data = documents / "TransBridge" / "Codex", local / "Codex"
    for path in (documents, local, projects.parent, projects, data):
        if create:
            ensure_directory(path)
        else:
            _checked_path(path)
    return projects, data


def _registered_workspace() -> tuple[Path, QSettings] | None:
    projects, data = _roots(create=False)
    record = _checked_path(data / "workspaces.ini")
    if not record.is_file():
        return None
    settings = QSettings(str(record), QSettings.Format.IniFormat)
    workspace = _existing(projects, settings, "workbench")
    if workspace != projects / WORKSPACE_NAME:
        return None
    return workspace, settings


def _last_connect_guide(workspace: Path, settings: QSettings) -> str | None:
    record = settings.value(_INITIALIZED)
    if not isinstance(record, list) or len(record) != 2 or not isinstance(record[0], str):
        return None
    return record[0] if _identity(_checked_path(workspace)) == record[1] else None


def initialized_workspace() -> Path | None:
    """Only enable window discovery after an explicit setup installed the shared guide."""
    try:
        if not (registered := _registered_workspace()):
            return None
        workspace, settings = registered
        if not _last_connect_guide(workspace, settings):
            return None
        guides = _checked_path(workspace / "guides")
        if regular_guide(guides / "CONNECT.md") and regular_guide(_checked_path(workspace / "AGENTS.md")):
            return workspace
    except (OSError, ValueError) as error:
        # An explicit launch reports the specific setup problem to the user.
        _LOG.warning("外部 Agent 工作区不可用，请在「视图」中重新连接外部 Agent（%s）。", type(error).__name__)
    return None


def project_knowledge_path(project_id: str) -> str | None:
    """Look up an existing reference folder without taking the setup lock or importing files."""
    if not project_id or not (registered := _registered_workspace()):
        return None
    workspace, settings = registered
    root = workspace / "knowledge"
    if not _checked_path(root).is_dir():
        return None
    path = _registered_knowledge(root, settings, _knowledge_key(project_id))
    return str(path.relative_to(workspace)) if path is not None else None


@dataclass(frozen=True, slots=True)
class Workspace:
    directory: Path
    knowledge: Path | None
    _settings: QSettings

    def initialize(self, guide: str) -> None:
        previous = _last_connect_guide(self.directory, self._settings)
        install_guides(self.directory, guide, previous=previous)
        if guide != previous:
            # Keep the exact managed template locally so a change to the SDK path or
            # interpreter updates only an unmodified CONNECT.md. No live target is recorded.
            _remember(self._settings, _INITIALIZED, guide, _identity(_checked_path(self.directory)))


@contextmanager
def _setup_lock(data: Path):
    lock = QLockFile(str(data / "workspace-setup.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(5000):
        raise ValueError("无法准备工作区，请等待其他窗口完成操作并检查本机数据目录的写入权限。")
    try:
        yield
    finally:
        lock.unlock()


@contextmanager
def initialized_setup():
    """Revalidate the original directory and explicit first launch before repairing guides."""
    _, data = _roots(create=False)
    if not _checked_path(data / "workspaces.ini").is_file():
        yield None
        return
    with _setup_lock(data):
        if not (registered := _registered_workspace()):
            yield None
            return
        workspace, settings = registered
        if not _last_connect_guide(workspace, settings):
            yield None
            return
        # Missing instructions are repairable. Links or directories in their place are not.
        regular_guide(_checked_path(workspace / "AGENTS.md"))
        regular_guide(_checked_path(workspace / "guides") / "CONNECT.md")
        yield Workspace(workspace, None, settings)


@contextmanager
def project_workspace(project_id: str | None):
    """Serialize folder allocation and guide installation across windows and processes."""
    projects, data = _roots(create=True)
    with _setup_lock(data):
        settings = QSettings(str(_checked_path(data / "workspaces.ini")), QSettings.Format.IniFormat)
        workspace = _shared_workspace(projects, settings)
        knowledge = _knowledge(workspace, data, settings, project_id) if project_id else None
        yield Workspace(workspace, knowledge, settings)


def ensure_project_knowledge(project_id: str) -> str:
    """Resolve the new project's relative reference path off-thread, without starting a session."""
    _knowledge_key(project_id)
    with project_workspace(project_id) as workspace:
        return str(workspace.knowledge.relative_to(workspace.directory))
