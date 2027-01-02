# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Install shared SDK guides and prepare the local command for any external agent."""

from dataclasses import dataclass
from importlib.resources import files
from itertools import count
import logging
from pathlib import Path
import sys

from transbridge.filesystem_paths import extended_path

from .agent_guides import connection_guide
from .agent_workspace import Workspace, ensure_directory, initialized_setup, project_workspace

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AgentWorkspace:
    directory: Path
    knowledge: Path | None
    guide: Path
    sdk: str


def _install_guide(directory: Path) -> Path:
    resource = files("transbridge.resources").joinpath("codex")
    templates = {name: resource.joinpath(name).read_bytes() for name in ("API.md", "check.py")}
    # Keep a modified guide intact, including scripts the user may have edited.
    # Exclusive creation also keeps two windows from overwriting each other's files.
    for version in count(1):
        guide = directory / f"sdk-{version}"
        native = extended_path(guide)
        if native.is_symlink() or native.is_junction() or (native.exists() and not native.is_dir()):
            continue
        ensure_directory(guide)
        missing = []
        for name, content in templates.items():
            path = extended_path(guide / name)
            if path.is_symlink() or path.is_junction():
                break
            if not path.exists():
                missing.append((path, content))
                continue
            info = path.stat()
            if not path.is_file() or info.st_nlink != 1 or info.st_size != len(content) or path.read_bytes() != content:
                break
        else:
            for path, content in missing:
                with path.open("xb") as stream:
                    stream.write(content)
            return guide


def _interpreter() -> Path:
    executable = Path(sys.executable)
    if getattr(sys, "frozen", False):
        executable = executable.parent / "_internal" / "automation" / "python.exe"
    elif executable.name.casefold() == "pythonw.exe":
        executable = executable.with_name("python.exe")
    if not executable.is_absolute() or not executable.is_file():
        raise ValueError("找不到工作台 SDK 解释器，请检查安装或开发环境。")
    return executable


def _sdk_command() -> str:
    interpreter = str(_interpreter()).replace("'", "''")
    return f"& '{interpreter}' -I -m transbridge.sdk"


def _initialize(setup: Workspace, sdk: str) -> AgentWorkspace:
    workspace = setup.directory
    ensure_directory(workspace / "scripts")
    guide = _install_guide(ensure_directory(workspace / "guides")).relative_to(workspace)
    setup.initialize(connection_guide(sdk, guide / "API.md"))
    return AgentWorkspace(workspace, setup.knowledge, guide, sdk)


def prepare_workspace(project_id: str | None = None) -> AgentWorkspace:
    """Explicitly initialize the workbench, even when no project is open."""
    sdk = _sdk_command()
    with project_workspace(project_id) as setup:
        return _initialize(setup, sdk)


def refresh_initialized_workspace() -> Path | None:
    """Repair a previously initialized workspace off-thread without launching a conversation."""
    try:
        with initialized_setup() as setup:
            if setup is None:
                return None
            return _initialize(setup, _sdk_command()).directory
    except (OSError, ValueError) as error:
        _LOG.warning("未能更新 外部 Agent 工作区指南，请检查目录和安装状态（%s）。", type(error).__name__)
        return None
