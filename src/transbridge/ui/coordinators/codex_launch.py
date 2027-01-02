# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Create a Codex desktop handoff with the current target and button session."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
from urllib.parse import quote, urlencode

from .agent_setup import prepare_workspace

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
    setup = prepare_workspace(project_id)
    command = f"{setup.sdk} --launch {launch_id} '{setup.guide / 'check.py'}'"
    fields = {"guide": str(setup.guide / "API.md")}
    if setup.knowledge is not None:
        fields["knowledge"] = str(setup.knowledge.relative_to(setup.directory))
        for key, name in (("project", project_name), ("variant", variant), ("source", source)):
            fields[key] = json.dumps(name, ensure_ascii=False) if name else "—"
    template = prompt_template or prompt_template_for(None, has_project=setup.knowledge is not None)
    if setup.knowledge is None and _FIELD.findall(template) != ["guide"]:
        template = _EMPTY_ENGLISH_PROMPT if template == _ENGLISH_PROMPT else _EMPTY_PROMPT
    prompt = _FIELD.sub(lambda match: fields[match[1]], template) + "\n" + command
    return CodexLaunch(setup.directory, command, prompt)
