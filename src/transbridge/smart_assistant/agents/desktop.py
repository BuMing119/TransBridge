# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Desktop investigation defaults. Disk and provider setup stay off the startup path."""

from collections import OrderedDict
from dataclasses import replace
from threading import Lock

from transbridge.application.assistant_agents.model_choice import ModelMenu
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.assistant_requests.agent_messages import request_instructions
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.config.llm import MAX_CONCURRENT, LLMConfig
from transbridge.infra.llm_client import create_llm_client

from .agent_models import AgentModels

_DEFAULT = "default"


class DesktopAgentCatalog:
    """Project public metadata on the request worker and keep selection handles local to each turn."""

    def __init__(self, client_factory):
        self._lock = Lock()
        self.models = AgentModels({}, client_factory=client_factory, default_service_id=_DEFAULT, shared_capacity=True)
        self._store = None
        self._choices = ()
        self._menus = OrderedDict()

    def update(self, config: LLMConfig | None, *, store=None) -> bool:
        choices = store.catalog(for_subtasks=True).choices if store is not None else ()
        with self._lock:
            self._choices = choices
            self._store = store
            services = {_DEFAULT: config} if store is None and isinstance(config, LLMConfig) else {}
            self.models.reload(services)
            return bool(choices or self.models.catalog())

    def public_catalog(self, turn_id, binding):
        """No provider probes, disk access, credential or account references on this path."""
        with self._lock:
            if self._store is None:
                return {"investigation_services": self.models.catalog() if binding is None else ()}
            if turn_id not in self._menus:
                self._menus[turn_id] = (ModelMenu.create(self._choices, binding), self._store)
                # Expired handles fail closed. Already bound runs retain only their own selection.
                if len(self._menus) > 256:
                    self._menus.popitem(last=False)
            return self._menus[turn_id][0].public()

    def bind(self, turn_id, request, state, task, *, continuation, outbound):
        with self._lock:
            if self._store is None:
                if request.model_binding is not None or (continuation and continuation.service_id):
                    raise AgentOptionError("无法核验子任务模型，请重新选择。")
                return task, None
            if turn_id not in self._menus:
                raise AgentOptionError("模型选择已过期，请重新确认。")
            menu, store = self._menus[turn_id]
        # A proposed routing span could omit a prohibition or an explicit model name.
        source = "\n".join(
            request_instructions(request, state, recheck_source=continuation.source if continuation else "")
        )
        if not source.strip():
            raise AgentOptionError("无法核验原始的模型选择要求，请重新指定。")
        choice = menu.select(
            continuation.service_id if continuation else task.service_id,
            source=source,
            goal=task.goal,
            previous_id=task.service_id if continuation else "",
            known_names=tuple(p.name for p in store.load().presets),
        )
        selection = self.models.resolve_preset(store, choice, outbound=outbound)
        return replace(task, service_id=choice.preset_id), selection


def desktop_agent_resources(*, client_factory=None) -> dict:
    """Assemble local capabilities only. The first request worker loads the actual settings."""
    return {
        "enabled": True,
        "projects_enabled": True,
        "edits_enabled": True,
        "messaging_enabled": True,
        "resume_enabled": True,
        "desktop_catalog": DesktopAgentCatalog(client_factory or create_llm_client),
        "outbound": AiRequestBudget(MAX_CONCURRENT),
    }


def update_desktop_agents(runtime, config: LLMConfig | None, *, store=None) -> bool:
    """Refresh on the request worker. An unconfigured desktop never advertises delegation."""
    if not getattr(runtime, "desktop", False):
        return False
    return runtime.desktop_catalog.update(config, store=store)
