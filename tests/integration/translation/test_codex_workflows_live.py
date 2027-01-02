"""Opt-in Codex smoke tests. Every workflow receives synthetic text and a detached configuration."""

from contextlib import closing
import os
from pathlib import Path
from threading import Event

import pytest

from tests.application.terminology.test_extraction import _evidence
from tests.conftest import make_entry
from tests.infra.test_terminology_conflict_judge import _inputs
from tests.infra.test_terminology_occurrence_aligner import _request
from transbridge.ai_translator.post_processor.proofread_pipeline import ProofreadPipeline
from transbridge.ai_translator.prompt_builder import PromptBuilder
from transbridge.application.fomod.review import ReviewRow
from transbridge.application.terminology.models import LlmExtractionStatus
from transbridge.application.translation.ai_execution_profile import AiExecutionProfile
from transbridge.bootstrap.terminology_alignment import prepare_alignment
from transbridge.bootstrap.terminology_extraction import PreparedProjectExtraction
from transbridge.bootstrap.terminology_model import prepare_terminology_model
from transbridge.config.llm import LLMConfig, workflow_config
from transbridge.fomod.ai_workflow import freeze_workflow, installer_client
from transbridge.fomod.xml_translation import XmlTranslator
from transbridge.infra.codex_app_server import list_models
from transbridge.infra.llm_client import create_llm_client
from transbridge.infra.llm_reasoning import ReasoningIntent, with_reasoning_intent
from transbridge.infra.project_terminology_llm import ProjectTerminologyPrompt
from transbridge.persistence.terminology.repository import SqliteTerminologyRepository

pytestmark = [
    pytest.mark.integration,
    pytest.mark.llm,
    pytest.mark.skipif(
        os.getenv("TRANSBRIDGE_CODEX_WORKFLOWS_SMOKE") != "1", reason="Uses local Codex ChatGPT allowance"
    ),
]


@pytest.fixture(scope="module")
def settings():
    models = list_models()
    model = next((model for model in models if model.is_default), models[0])
    return LLMConfig(workflow_codex_model=model.model, max_concurrent=1, max_tokens_per_batch=10_000)


@pytest.fixture(autouse=True)
def bundled_prompts(monkeypatch):
    root = Path(__file__).resolve().parents[3] / "data"
    monkeypatch.setattr("transbridge.config.language_profiles.get_data_resource_dir", lambda name: str(root / name))


def test_codex_standalone_proofreading(settings):
    config = workflow_config(settings)
    profile = AiExecutionProfile.from_config("polish", config)
    with closing(create_llm_client(config)) as provider:
        pipeline = ProofreadPipeline.create(
            profile=profile,
            llm_client=with_reasoning_intent(provider, config, ReasoningIntent.PREFER_DIRECT),
            model=config.model,
        )
        (candidate,) = pipeline.process([make_entry("door", "Open the blue door.", "打开蓝色的门。", 1)]).values()
    assert candidate.accepted and "门" in candidate.polished_translation


@pytest.fixture
def terminology(settings):
    config = prepare_terminology_model(lambda: settings, purpose="LLM 术语抽取")
    prompt = ProjectTerminologyPrompt(PromptBuilder(config.game_profile, config.target_lang))
    return PreparedProjectExtraction(config, prompt, create_llm_client)


def test_codex_extraction(terminology, tmp_path):
    evidence = _evidence("test", "We must return to Whiterun.", "我们必须返回白漫城。", "INFO:NAM1")
    with closing(SqliteTerminologyRepository.open(str(tmp_path), "synthetic")) as repo:
        with terminology.open(cancellation=None, progress=lambda _: None, cache=repo.cache) as service:
            result = service.extract((evidence,), llm_enabled=True)
    assert result.llm_status is LlmExtractionStatus.PERFORMED, result.diagnostics
    assert any(item.original == "Whiterun" and item.translation == "白漫城" for item in result.candidates)


def test_codex_conflict_judgment(terminology):
    group, evidence = _inputs()
    (result,) = terminology.conflict_judge(progress=None).judge((group,), evidence)
    assert result.execution_status == "completed" and result.conflict_group_id == group.conflict_group_id
    assert result.rationale.strip()


def test_codex_alignment(settings):
    with prepare_alignment(config_loader=lambda: settings).open() as service:
        (decision,) = service.resolve_many((_request(),))
    assert decision.certain and decision.selected_ids == (0,)


def test_codex_installer_strings(settings):
    config = freeze_workflow(settings)
    row = ReviewRow("label", "xml", "ModuleConfig.xml", "Open the blue door.", context="选项名称")
    with closing(installer_client(config, Event())) as client:
        translator = XmlTranslator(client, "zh_CN", None, structured_output=True)
        result = translator.translate([[row]], lambda _: True)["label"]
    assert result.source == "ai" and "门" in result.translation
