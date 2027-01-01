# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare reusable project files off-thread and a one-time Codex handoff in memory."""

from dataclasses import dataclass
from importlib.resources import files
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlencode

from transbridge.config.storage_location import location_directory


@dataclass(frozen=True)
class CodexLaunch:
    directory: Path
    command: str
    url: str


def _directory(path: Path) -> Path:
    if path.is_symlink() or path.is_junction():
        raise ValueError("工作区目录不能使用链接或联接点。请检查本地数据目录。")
    path.mkdir(exist_ok=True)
    return path


def _install_guide(directory: Path) -> Path:
    resource = files("transbridge.resources").joinpath("codex")
    templates = {name: resource.joinpath(name).read_bytes() for name in ("API.md", "check.py")}
    # Keep a modified guide intact, including scripts the user may have edited.
    # Exclusive creation also keeps two windows from overwriting each other's files.
    for version in range(1, 101):
        guide = _directory(directory / f"sdk-{version}")
        for name, content in templates.items():
            path = guide / name
            try:
                with path.open("xb") as stream:
                    stream.write(content)
            except FileExistsError:
                if path.is_symlink() or not path.is_file() or path.stat().st_size != len(content):
                    break
                if path.read_bytes() != content:
                    break
        else:
            return guide
    raise ValueError("已有多份不同的 SDK 指南，请整理工作区的 guides 目录后重试。")


def _interpreter() -> Path:
    executable = Path(sys.executable)
    if getattr(sys, "frozen", False):
        executable = executable.parent / "_internal" / "automation" / "python.exe"
    elif executable.name.casefold() == "pythonw.exe":
        executable = executable.with_name("python.exe")
    if not executable.is_absolute() or not executable.is_file():
        raise ValueError("找不到工作台 SDK 解释器，请检查安装或开发环境。")
    return executable


def prepare_launch(project_id: str, launch_id: str) -> CodexLaunch:
    """Create static examples only. Neither commands nor launch IDs go on disk."""
    if not re.fullmatch("[0-9a-f]{32}", launch_id):
        raise ValueError("启动标识无效，请断开后重试。")
    # Hex keeps both path separators and Windows case folding out of project identity.
    segment = project_id.encode().hex()
    if not segment or len(segment) > 240:
        raise ValueError("当前工程标识无法用作本地工作区。")
    executable = _interpreter()
    root = location_directory()
    if not root.is_absolute() or (os.name == "nt" and root.drive.startswith("\\\\")):
        raise ValueError("请使用本机用户数据目录。")
    root.parent.mkdir(parents=True, exist_ok=True)
    projects = _directory(_directory(root) / "Codex")
    workspace = _directory(projects / f"project-{segment}")
    _directory(workspace / "scripts")
    _directory(workspace / "knowledge")
    guide = _install_guide(_directory(workspace / "guides")).relative_to(workspace)
    interpreter = str(executable).replace("'", "''")
    command = f"& '{interpreter}' -I -m transbridge.sdk --launch {launch_id} '{guide / 'check.py'}'"
    prompt = (
        f"请先阅读 {guide / 'API.md'}，查看本次授权的能力。"
        f"在工作区根目录使用 PowerShell 执行以下连接命令。编写脚本时只替换末尾脚本路径。\n{command}"
    )
    query = urlencode({"path": str(workspace), "prompt": prompt}, quote_via=quote)
    return CodexLaunch(workspace, command, "codex://threads/new?" + query)
