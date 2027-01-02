"""Use advertised Codex reasoning levels without assuming catalog order."""

import pytest

from transbridge.infra.codex_app_server.model import CodexModel
from transbridge.infra.llm_reasoning import ReasoningIntent


@pytest.mark.parametrize(
    ("choices", "default", "direct", "low"),
    [
        (("high", "low", "none"), "high", "none", "low"),
        (("minimal", "none"), "minimal", "none", "none"),
        (("low", "minimal", "medium"), "medium", "minimal", "low"),
        (("medium", "minimal"), "medium", "minimal", "minimal"),
        (("medium", "low", "high", "xhigh", "max", "ultra", "persistent"), "medium", "low", "low"),
        (("high", "medium"), "high", "medium", "medium"),
        (("xhigh", "high"), "xhigh", "high", "high"),
        (("max", "xhigh"), "max", "xhigh", "xhigh"),
        (("persistent", "ultra", "max"), "persistent", "max", "max"),
        (("persistent", "ultra"), "persistent", "ultra", "ultra"),
        (("new", "low"), "new", "low", "low"),
        (("custom", "new"), "new", "new", "new"),
    ],
)
def test_effort_depends_on_this_request_and_supported_levels(choices, default, direct, low):
    model = CodexModel("test-model", True, choices, default)
    assert model.effort_for(ReasoningIntent.PREFER_DIRECT) == direct
    assert model.effort_for(ReasoningIntent.PREFER_LOW) == low
    assert model.effort_for(ReasoningIntent.INHERIT) == default
    assert model.effort_for(ReasoningIntent.PREFER_DIRECT) == direct
