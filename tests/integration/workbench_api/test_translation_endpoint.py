"""Verify the SDK, the settings repository and the next API request without contacting a server."""

from contextlib import closing
import json

import httpx
import pytest

from tests.contracts.config.test_unified_repository import _repository
from tests.integration.workbench_api.desktop import desktop
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb
from transbridge.config.llm import LLMConfig
from transbridge.desktop_actions.execution.translation_options import translation_config
from transbridge.infra.llm_client import create_llm_client

pytestmark = pytest.mark.integration


def test_api_switch_checks_user_approval_and_applies_to_the_next_request(tmp_path, monkeypatch):
    repo = _repository(tmp_path)
    repo.update_sections({"llm": {"provider": "anthropic", "base_url": "https://old.test", "model": "initial"}})
    load = LLMConfig.load_from_file
    environment = {"TRANSBRIDGE_LLM_API_KEY": "synthetic-private-key"}
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda: load(repository=repo, environment=environment))
    monkeypatch.setattr("transbridge.config.llm.get_data_dir", lambda: str(tmp_path))
    requests = []

    def send(self, request, **kwargs):
        requests.append(request)
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"role": "assistant", "content": "synthetic answer"}}]},
        )

    monkeypatch.setattr(httpx.Client, "send", send)
    with desktop(tmp_path, monkeypatch) as (app, host, table, bridge, loopback):
        launch = bridge.start()

        def action(client, name, **params):
            task = client.ops.tasks.start(f"translation.{name}", params, operation_id=tb.new_operation_id())
            return task.wait().result

        def script():
            with loopback.connect(launch) as client:
                before = action(client, "config")
                assert before.saved_api.api_key_configured is True
                assert before.saved_api.base_url_host == "old.test"
                change = dict(
                    provider="openai_compatible",
                    base_url="https://new.test/gateway/v1",
                    model="next-model",
                    config_revision=before.config_revision,
                    confirmed=True,
                )
                with pytest.raises(tb.WorkbenchError, match="CONFIRMATION_REQUIRED"):
                    action(client, "set_config", **change)
                result = action(client, "set_config", reuse_api_key=True, **change)
                assert result.config_revision == before.config_revision + 1
            with loopback.connect(launch) as client:
                after = action(client, "config")
                assert after.provider == "openai_compatible" and after.model == "next-model"
                assert after.saved_api.base_url_host == after.base_url_host == "new.test"
                assert "synthetic-private-key" not in repr((before, after, result))
                assert "gateway" not in repr(after)

        run_script(app, script)
        assert not requests and not host.context.dirty

    with closing(create_llm_client(translation_config("translate", {}))) as client:
        assert client.chat([{"role": "user", "content": "synthetic request"}]) == "synthetic answer"
    (request,) = requests
    assert str(request.url) == "https://new.test/gateway/v1/chat/completions"
    assert json.loads(request.content)["model"] == "next-model"
    assert request.headers["authorization"] == "Bearer synthetic-private-key"
