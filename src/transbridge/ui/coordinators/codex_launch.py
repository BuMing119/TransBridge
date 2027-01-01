# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare reusable project files off-thread and a one-time Codex handoff in memory."""

from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlencode

from PyQt6.QtCore import QStandardPaths

from transbridge.config.storage_location import location_directory

from .codex_workspace import ensure_directory, project_workspace

_PROMPT = (
    "请连接 TransBridge，告诉我当前文件和选中的词条数。你可以读取整个文件，只有我要求修改或撤销时才写入。\n"
    "先读 {guide}，再在工作区根目录用 PowerShell 运行以下命令。换脚本时只替换末尾的路径。"
)
_ENGLISH_PROMPT = (
    "Connect to TransBridge and tell me which file is open and how many entries are selected. "
    "You may read the entire file. Only make changes or undo them when I ask.\n"
    "Read {guide}, then run the following PowerShell command from the workspace root. "
    "To run a different script, replace only the path at the end."
)


def prompt_template_for(locale_service) -> str:
    """Resolve the current UI language before handing the template to the worker."""
    if locale_service is None:
        return _PROMPT
    translated = locale_service.gettext(_PROMPT)
    if translated != _PROMPT and translated.count("{guide}") == 1:
        return translated
    language = locale_service.snapshot.active_locale.partition("-")[0].casefold()
    return _ENGLISH_PROMPT if language == "en" else _PROMPT


@dataclass(frozen=True)
class CodexLaunch:
    directory: Path
    command: str
    url: str


def documents_directory() -> Path:
    """Follow Windows' Documents location, including folder redirection."""
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    if not location:
        raise ValueError("找不到系统文档目录，请检查 Windows 的文档文件夹设置。")
    return Path(location)


def _install_guide(directory: Path) -> Path:
    resource = files("transbridge.resources").joinpath("codex")
    templates = {name: resource.joinpath(name).read_bytes() for name in ("API.md", "check.py")}
    # Keep a modified guide intact, including scripts the user may have edited.
    # Exclusive creation also keeps two windows from overwriting each other's files.
    for version in range(1, 101):
        guide = ensure_directory(directory / f"sdk-{version}")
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


def prepare_launch(project_id: str, launch_id: str, project_name: str, prompt_template: str = _PROMPT) -> CodexLaunch:
    """Reuse the project's workspace without persisting the command or launch ID."""
    if not re.fullmatch("[0-9a-f]{32}", launch_id):
        raise ValueError("启动标识无效，请从工作台重新打开 Codex。")
    executable = _interpreter()
    with project_workspace(documents_directory(), location_directory(), project_id, project_name) as workspace:
        ensure_directory(workspace / "scripts")
        ensure_directory(workspace / "knowledge")
        guide = _install_guide(ensure_directory(workspace / "guides")).relative_to(workspace)
    interpreter = str(executable).replace("'", "''")
    command = f"& '{interpreter}' -I -m transbridge.sdk --launch {launch_id} '{guide / 'check.py'}'"
    prompt = prompt_template.replace("{guide}", str(guide / "API.md")) + "\n" + command
    query = urlencode({"path": str(workspace), "prompt": prompt}, quote_via=quote)
    return CodexLaunch(workspace, command, "codex://threads/new?" + query)
