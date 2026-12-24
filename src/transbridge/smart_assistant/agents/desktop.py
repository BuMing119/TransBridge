# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Desktop investigation defaults. Disk and provider setup stay off the startup path."""

from dataclasses import replace
import logging
from pathlib import Path
from threading import Lock
import tomllib

from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.security.redaction import SecretRedactor
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.config.llm import MAX_CONCURRENT, LLMConfig
from transbridge.config.paths import get_data_dir
from transbridge.config.storage_location import StorageLocationError
from transbridge.infra.llm_client import create_llm_client

from .agent_models import AgentModels
from .agent_templates import AgentTemplates, checked_identifier

logger = logging.getLogger(__name__)
_DEFAULT = "default"


def _aliases(path: Path, config: LLMConfig) -> dict[str, LLMConfig]:
    """Local names can select another model on the configured service, never an endpoint or key."""
    if not path.exists():
        return {}
    if path.is_symlink() or not path.is_file():
        raise AgentOptionError("调查模型配置必须是普通文件。")
    with path.open("rb") as stream:
        catalog = tomllib.load(stream)
    if catalog.keys() != {"models"} or not isinstance(catalog["models"], dict):
        raise AgentOptionError("调查模型仅允许 [models] 名称映射。")
    aliases = {}
    for alias, name in catalog["models"].items():
        if (
            checked_identifier(alias) == _DEFAULT
            or not isinstance(name, str)
            or not name.strip()
            or "://" in name
            or not name.isprintable()
            or config.api_key in (alias, name.strip())
            or SecretRedactor.default().redact_text(name) != name
        ):
            raise AgentOptionError("调查模型名称无效或试图覆盖默认服务。")
        model = replace(config, model=name.strip())
        model.config_revision = config.config_revision
        # A manually supplied context size describes the main model only.
        if model.model != config.model:
            model.assistant_context_window = 0
        aliases[alias] = model
    return aliases


class DesktopAgentCatalog:
    """A single provider account, independent clients and a local, opt-in set of model names."""

    def __init__(self, directory, client_factory):
        self._directory = directory
        self._lock = Lock()
        self.templates = AgentTemplates()
        self.models = AgentModels({}, client_factory=client_factory, default_service_id=_DEFAULT, shared_capacity=True)

    def _load_templates(self, directory: Path):
        if not directory.exists():
            self.templates.clear()
            return
        if directory.is_symlink() or directory.is_junction():
            raise AgentOptionError("调查模板目录不能是链接。")
        self.templates.reload(directory)

    def update(self, config: LLMConfig | None) -> bool:
        with self._lock:
            if not isinstance(config, LLMConfig):
                self.models.reload({})
                self.templates.clear()
                return False
            services = {_DEFAULT: config}
            try:
                root = self._directory if self._directory is not None else Path(get_data_dir()) / "assistant" / "agents"
                if root.is_symlink() or root.is_junction():
                    raise AgentOptionError("调查配置目录不能是链接。")
            except (OSError, StorageLocationError, AgentOptionError) as exc:
                self.templates.clear()
                logger.warning("无法读取调查配置目录，仅使用当前助手模型（%s）", type(exc).__name__)
            else:
                try:
                    self._load_templates(root / "templates")
                except (OSError, AgentOptionError) as exc:
                    self.templates.clear()
                    logger.warning("调查模板加载失败，请检查 templates 目录和 TOML 格式（%s）", type(exc).__name__)
                try:
                    services.update(_aliases(root / "models.toml", config))
                except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, AgentOptionError) as exc:
                    logger.warning("调查模型别名加载失败，请检查 models.toml（%s）", type(exc).__name__)
            self.models.reload(services)
            return _DEFAULT in self.models.catalog()


def desktop_agent_resources(*, directory: Path | None = None, client_factory=None) -> dict:
    """Assemble local capabilities only. The first request worker loads the actual settings."""
    return {
        "enabled": True,
        "projects_enabled": True,
        "edits_enabled": True,
        "messaging_enabled": True,
        "resume_enabled": True,
        "desktop_catalog": DesktopAgentCatalog(
            Path(directory) if directory is not None else None, client_factory or create_llm_client
        ),
        "outbound": AiRequestBudget(MAX_CONCURRENT),
    }


def update_desktop_agents(runtime, config: LLMConfig | None) -> bool:
    """Refresh on the request worker. An unconfigured desktop never advertises delegation."""
    if not getattr(runtime, "desktop", False):
        return False
    return runtime.desktop_catalog.update(config)
