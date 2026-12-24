# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read local investigation templates without importing them into the manual Skill catalog."""

from pathlib import Path
import re
import tomllib

from transbridge.application.assistant_agents.capabilities import QUERY_NAMES
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.security.redaction import SecretRedactor

from .agent_spec import AgentTemplate


def checked_identifier(value: str) -> str:
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[\w-][\w.-]{0,127}", value)
        or SecretRedactor.default().redact_text(value) != value
    ):
        raise AgentOptionError("调查模板和服务仅允许本地标识，不能包含地址、路径或凭据。")
    return value


def _names(values) -> tuple[str, ...]:
    if not isinstance(values, list) or len(values) > 64:
        raise AgentOptionError("模板的技能和查询工具必须是名称列表。")
    names = tuple(checked_identifier(value) for value in values)
    if len(set(names)) != len(names):
        raise AgentOptionError("模板包含重复的技能或查询工具。")
    return names


def _read(path: Path) -> AgentTemplate:
    # Instructions come only from the registered skills, never arbitrary TOML prompts.
    if path.is_symlink() or not path.is_file():
        raise AgentOptionError("调查模板必须是指定目录中的普通文件。")
    with path.open("rb") as stream:
        raw = tomllib.load(stream)
    fields = {"meta": {"name", "version", "enabled"}, "task": {"skills", "service_id"}, "tools": {"allowed"}}
    if any(key not in fields or not isinstance(data, dict) or data.keys() - fields[key] for key, data in raw.items()):
        raise AgentOptionError("调查模板包含不支持的字段。仅允许元数据、技能、查询限制及已配置的服务标识。")
    meta, task, tools = (raw.get(section, {}) for section in ("meta", "task", "tools"))
    enabled = meta.get("enabled", True)
    if type(enabled) is not bool:
        raise AgentOptionError("调查模板的启用状态必须是布尔值。")
    allowed = _names(tools["allowed"]) if "allowed" in tools else None
    if allowed and not QUERY_NAMES.issuperset(allowed):
        raise AgentOptionError("调查模板只能限制可委派的只读查询。")
    return AgentTemplate(
        name=checked_identifier(meta.get("name", path.stem)),
        version=checked_identifier(meta.get("version", "1.0")),
        skills=_names(task.get("skills", [])),
        allowed=allowed,
        service_id=checked_identifier(task["service_id"]) if "service_id" in task else "",
        enabled=enabled,
    )


class AgentTemplates:
    """Publish a complete immutable selection in one step after a successful reload."""

    def __init__(self, directory: Path | None = None):
        self._templates = {}
        self._directory = None
        if directory is not None:
            self.reload(directory)

    def clear(self) -> None:
        self._templates = {}

    def reload(self, directory: Path | None = None) -> None:
        directory = Path(directory) if directory is not None else self._directory
        if directory is None:
            raise AgentOptionError("调查模板目录尚未设置。")
        templates = {}
        try:
            for path in sorted(directory.iterdir()):
                if path.suffix.casefold() != ".toml":
                    continue
                template = _read(path)
                if template.name in templates:
                    raise AgentOptionError("调查模板名称重复，请检查本地模板目录。")
                templates[template.name] = template
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise AgentOptionError("无法读取调查模板，请检查目录权限和 TOML 格式。") from exc
        self._directory = directory
        self._templates = templates

    def resolve(self, name: str) -> AgentTemplate:
        template = self._templates.get(name)
        if template is None or not template.enabled:
            raise AgentOptionError("指定的调查模板不存在或已禁用。")
        return template

    def catalog(self) -> tuple[dict, ...]:
        return tuple(
            {
                "name": item.name,
                "version": item.version,
                "skills": item.skills,
                "tools": item.allowed,
                "service_id": item.service_id,
            }
            for item in self._templates.values()
            if item.enabled
        )
