# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare the shared workbench off-thread and a window-specific handoff in memory."""

from dataclasses import dataclass
from importlib.resources import files
from itertools import count
import json
import logging
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlencode

from PyQt6.QtCore import QStandardPaths

from transbridge.filesystem_paths import extended_path

from .codex_guides import connection_guide
from .codex_workspace import ensure_directory, initialized_setup, project_workspace

_LOG = logging.getLogger(__name__)
_PROMPT = (
    "请连接 TransBridge 窗口，核对实时目标并报告选中数。启动时工程 {project}，版本 {variant}，文件 {source}。\n"
    "先读 {guide}，仅按需查阅 {knowledge}。在工作区根目录用 PowerShell 运行以下命令。"
)
_ENGLISH_PROMPT = (
    "Connect to this TransBridge window, verify its live target and report the selection count. "
    "At launch the project was {project}, variant {variant}, file {source}.\n"
    "Read {guide}. Consult {knowledge} only as needed. Run this PowerShell command from the workspace root."
)
_EMPTY_PROMPT = (
    "请连接 TransBridge 窗口。当前未打开工程，请核对实时状态，等我指定要新建或打开的工程。\n"
    "先读 {guide}，在工作区根目录用 PowerShell 运行以下命令。"
)
_EMPTY_ENGLISH_PROMPT = (
    "Connect to this TransBridge window. No project was open at launch. Check its live state and "
    "wait for me to specify which project to create or open.\n"
    "Read {guide}. Run this PowerShell command from the workspace root."
)
_FIELD = re.compile(r"\{(\w+)\}")


def prompt_template_for(locale_service, *, has_project: bool = True) -> str:
    """Resolve the current UI language before handing the template to the worker."""
    template = _PROMPT if has_project else _EMPTY_PROMPT
    if locale_service is None:
        return template
    translated = locale_service.gettext(template)
    if translated != template and sorted(_FIELD.findall(translated)) == sorted(_FIELD.findall(template)):
        return translated
    language = locale_service.snapshot.active_locale.partition("-")[0].casefold()
    if language == "en":
        return _ENGLISH_PROMPT if has_project else _EMPTY_ENGLISH_PROMPT
    return template


@dataclass(frozen=True)
class CodexLaunch:
    directory: Path
    command: str
    prompt: str

    @property
    def url(self) -> str:
        query = urlencode({"path": str(self.directory), "prompt": self.prompt}, quote_via=quote)
        return "codex://threads/new?" + query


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


def _prepare_guides(workspace: Path) -> Path:
    ensure_directory(workspace / "scripts")
    return _install_guide(ensure_directory(workspace / "guides")).relative_to(workspace)


def refresh_initialized_workspace() -> Path | None:
    """Repair a previously initialized workspace off-thread without launching a conversation."""
    try:
        with initialized_setup() as setup:
            if setup is None:
                return None
            sdk = _sdk_command()
            guide = _prepare_guides(setup.directory)
            setup.initialize(connection_guide(sdk, guide / "API.md"))
            return setup.directory
    except (OSError, ValueError) as error:
        _LOG.warning("未能更新 Codex 工作区指南，请检查目录和安装状态（%s）。", type(error).__name__)
        return None


def prepare_launch(
    project_id: str | None,
    launch_id: str,
    project_name: str | None,
    prompt_template: str | None = None,
    *,
    variant: str | None = None,
    source: str | None = None,
) -> CodexLaunch:
    """Keep the live target and command in the handoff, never in the shared files."""
    if not re.fullmatch("[0-9a-f]{32}", launch_id):
        raise ValueError("启动标识无效，请从工作台重新打开 Codex。")
    sdk = _sdk_command()
    with project_workspace(project_id) as setup:
        workspace, knowledge = setup.directory, setup.knowledge
        guide = _prepare_guides(workspace)
        command = f"{sdk} --launch {launch_id} '{guide / 'check.py'}'"
        fields = {"guide": str(guide / "API.md")}
        if knowledge is not None:
            fields["knowledge"] = str(knowledge.relative_to(workspace))
            for key, name in (("project", project_name), ("variant", variant), ("source", source)):
                fields[key] = json.dumps(name, ensure_ascii=False) if name else "—"
        template = prompt_template or prompt_template_for(None, has_project=knowledge is not None)
        if knowledge is None and _FIELD.findall(template) != ["guide"]:
            template = _EMPTY_ENGLISH_PROMPT if template == _ENGLISH_PROMPT else _EMPTY_PROMPT
        prompt = _FIELD.sub(lambda match: fields[match[1]], template) + "\n" + command
        setup.initialize(connection_guide(sdk, guide / "API.md"))
    return CodexLaunch(workspace, command, prompt)
