"""Embedding 客户端工厂函数测试 — provider 分派与字段映射（P0 断连修复回归）。

覆盖 create_embedding_client 按 config.embedding.* 子对象分派：
- mode=local → LocalSentenceTransformerClient（只加载已安装路径）
- mode=api → OpenAIEmbeddingClient（使用独立 api_key/base_url）
- disabled/未知配置 → 不加载任何后端
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx
import numpy as np

from transbridge.config.llm import EmbeddingConfig, LLMConfig
from transbridge.infra.embedding_client import OpenAIEmbeddingClient, create_embedding_client
from transbridge.infra.embedding_client.client import EmbeddingCancelledError
from transbridge.infra.embedding_client.openai_client import (
    DEFAULT_EMBEDDING_BATCH_SIZE,
    DEFAULT_EMBEDDING_TIMEOUT,
)


def _make_config(
    provider: str = "local",
    *,
    local_model_id: str = "",
    local_model_path: str = "",
    api_key: str = "",
    base_url: str = "",
    model: str = "text-embedding-3-small",
) -> LLMConfig:
    cfg = LLMConfig()
    cfg.embedding = EmbeddingConfig(
        mode="local" if provider == "local" else "api",
        provider=provider,
        model=model,
        api_key=api_key,
        base_url=base_url,
        local_model_id=local_model_id,
        local_model_path=local_model_path,
    )
    cfg.api_key = "llm-key"
    cfg.base_url = "https://llm.example/v1"
    return cfg


class TestCreateEmbeddingClient(unittest.TestCase):
    """create_embedding_client 工厂函数分派逻辑。"""

    @patch("transbridge.infra.embedding_client.factory.LocalSentenceTransformerClient")
    def test_local_provider_without_selected_model_does_not_choose_a_default(self, MockLocal):
        client = create_embedding_client(_make_config(provider="local"))
        MockLocal.assert_called_once_with(model_name="")
        self.assertIs(client, MockLocal.return_value)

    @patch("transbridge.infra.embedding_client.factory.LocalSentenceTransformerClient")
    def test_legacy_local_path_is_not_loaded_without_a_managed_model_id(self, MockLocal):
        create_embedding_client(_make_config(provider="local", local_model_path="/models/minilm"))
        MockLocal.assert_called_once_with(model_name="")

    @patch("transbridge.infra.embedding_client.factory.LocalSentenceTransformerClient")
    def test_managed_local_model_resolves_id_and_passes_versioned_identity(self, MockLocal):
        identity = {
            "model_id": "multilingual-minilm-l12-v2",
            "revision": "fixed-revision",
            "dimension": 384,
        }
        store = Mock()
        store.installed_path.return_value = Path("C:/managed/minilm")
        store.model_identity.return_value = identity
        with patch("transbridge.infra.embedding_model_store.EmbeddingModelStore", return_value=store):
            create_embedding_client(_make_config(provider="local", local_model_id="multilingual-minilm-l12-v2"))

        MockLocal.assert_called_once_with(model_name=str(Path("C:/managed/minilm")), model_identity=identity)

    @patch("transbridge.infra.embedding_client.factory.LocalSentenceTransformerClient")
    def test_invalid_model_catalog_fails_closed_without_crashing_client_factory(self, MockLocal):
        with patch(
            "transbridge.infra.embedding_model_store.EmbeddingModelStore", side_effect=ValueError("bad catalog")
        ):
            create_embedding_client(_make_config(provider="local", local_model_id="managed-model"))

        MockLocal.assert_called_once_with(model_name="")

    @patch("transbridge.infra.embedding_client.factory.OpenAIEmbeddingClient")
    def test_openai_provider_full(self, MockOpenAI):
        client = create_embedding_client(
            _make_config(
                provider="openai",
                api_key="emb-key",
                base_url="https://emb.example/v1",
                model="text-embedding-3-small",
            )
        )
        MockOpenAI.assert_called_once_with(
            api_key="emb-key",
            base_url="https://emb.example/v1",
            model="text-embedding-3-small",
        )
        self.assertIs(client, MockOpenAI.return_value)

    @patch("transbridge.infra.embedding_client.factory.OpenAIEmbeddingClient")
    def test_openai_provider_does_not_fall_back_to_llm_credentials(self, MockOpenAI):
        create_embedding_client(_make_config(provider="openai"))
        MockOpenAI.assert_called_once_with(
            api_key="",
            base_url="",
            model="text-embedding-3-small",
        )

    def test_unknown_provider_does_not_fall_back_to_local(self):
        client = create_embedding_client(_make_config(provider="weird"))

        self.assertFalse(client.available)
        self.assertIn("Unsupported", client.error_message or "")

    def test_disabled_mode_does_not_construct_a_backend(self):
        config = _make_config(provider="openai")
        config.embedding.mode = "disabled"

        with (
            patch("transbridge.infra.embedding_client.factory.LocalSentenceTransformerClient") as local,
            patch("transbridge.infra.embedding_client.factory.OpenAIEmbeddingClient") as api,
        ):
            client = create_embedding_client(config)

        self.assertFalse(client.available)
        local.assert_not_called()
        api.assert_not_called()

    @patch.object(OpenAIEmbeddingClient, "_init_client")
    def test_api_index_identity_excludes_credentials_and_normalizes_endpoint(self, _init_client):
        client = OpenAIEmbeddingClient(
            api_key="embedding-secret",
            model="text-embedding-3-small",
            base_url="HTTPS://User:Password@Example.COM/v1/?token=secret#fragment",
        )

        identity = client.index_identity

        self.assertEqual(identity["base_url"], "https://example.com/v1")
        self.assertNotIn("embedding-secret", json.dumps(identity))
        self.assertNotIn("Password", json.dumps(identity))
        self.assertNotIn("token", json.dumps(identity))


class TestOpenAIEmbeddingClient(unittest.TestCase):
    """OpenAIEmbeddingClient 分批大小、超时、重试和取消行为回归。"""

    def test_defaults_and_argument_validation(self):
        self.assertEqual(DEFAULT_EMBEDDING_BATCH_SIZE, 64)
        self.assertEqual(DEFAULT_EMBEDDING_TIMEOUT.read, 30.0)
        self.assertEqual(DEFAULT_EMBEDDING_TIMEOUT.connect, 10.0)

        with self.assertRaises(ValueError):
            OpenAIEmbeddingClient(api_key="k", model="m", batch_size=0)
        with self.assertRaises(ValueError):
            OpenAIEmbeddingClient(api_key="k", model="m", max_retries=-1)

    @patch("openai.OpenAI")
    def test_init_uses_custom_http_timeout_and_disables_sdk_retries(self, mock_openai):
        client = OpenAIEmbeddingClient(api_key="emb-key", model="Qwen/Qwen3-Embedding-8B", base_url="https://emb/v1")
        try:
            self.assertTrue(client.available)
            kwargs = mock_openai.call_args.kwargs
            self.assertEqual(kwargs["max_retries"], 0)
            self.assertIsInstance(kwargs["http_client"], httpx.Client)
            self.assertEqual(kwargs["http_client"].timeout.read, 30.0)
            self.assertEqual(kwargs["http_client"].timeout.connect, 10.0)
        finally:
            client.close()

    @patch("openai.OpenAI")
    def test_encode_splits_into_64_item_batches_orders_by_index_and_normalizes(self, mock_openai):
        calls = []

        def fake_create(*, model, input):
            calls.append((model, list(input)))
            data = [SimpleNamespace(index=idx, embedding=[float(idx + 1), 0.0]) for idx in reversed(range(len(input)))]
            return SimpleNamespace(data=data)

        mock_openai.return_value.embeddings.create.side_effect = fake_create
        client = OpenAIEmbeddingClient(api_key="emb-key", model="Qwen/Qwen3-Embedding-8B", base_url="https://emb/v1")
        try:
            vectors = client.encode([f"term-{i}" for i in range(150)])
            self.assertEqual([len(batch) for _, batch in calls], [64, 64, 22])
            self.assertEqual(vectors.shape, (150, 2))
            self.assertEqual(vectors.dtype, np.float32)
            self.assertEqual(client.dimension, 2)
            np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-6)
        finally:
            client.close()

    @patch("openai.OpenAI")
    def test_encode_empty_list_skips_network_call(self, mock_openai):
        client = OpenAIEmbeddingClient(api_key="emb-key", model="text-embedding-3-small", base_url="https://emb/v1")
        try:
            vectors = client.encode([])
            self.assertEqual(vectors.shape, (0, 1536))
            self.assertEqual(vectors.dtype, np.float32)
            mock_openai.return_value.embeddings.create.assert_not_called()
        finally:
            client.close()

    @patch("openai.OpenAI")
    def test_cancel_interrupts_retry_backoff_and_rebuilds_transport(self, mock_openai):
        import openai

        request = httpx.Request("POST", "https://emb/v1/embeddings")
        response = httpx.Response(500, request=request)
        error = openai.InternalServerError("boom", response=response, body=None)
        attempts = []
        entered_error = threading.Event()

        def failing_create(*, model, input):
            attempts.append(list(input))
            entered_error.set()
            raise error

        first_sdk = Mock()
        first_sdk.embeddings.create.side_effect = failing_create
        second_sdk = Mock()
        second_sdk.embeddings.create.return_value = SimpleNamespace(
            data=[SimpleNamespace(index=0, embedding=[3.0, 4.0])]
        )
        mock_openai.side_effect = [first_sdk, second_sdk]

        client = OpenAIEmbeddingClient(
            api_key="emb-key",
            model="Qwen/Qwen3-Embedding-8B",
            base_url="https://emb/v1",
            max_retries=2,
        )
        try:
            first_http = client._http_client
            outcome = []

            def run():
                try:
                    client.encode(["a", "b"])
                except Exception as exc:
                    outcome.append(exc)

            worker = threading.Thread(target=run)
            worker.start()
            self.assertTrue(entered_error.wait(timeout=2.0))
            started_cancel = time.monotonic()
            client.cancel()
            worker.join(timeout=2.0)

            self.assertFalse(worker.is_alive())
            self.assertLess(time.monotonic() - started_cancel, 0.4)
            self.assertTrue(first_http.is_closed)
            self.assertEqual(len(attempts), 1)
            self.assertIsInstance(outcome[0], EmbeddingCancelledError)

            recovered = client.encode(["ok"])
            np.testing.assert_allclose(recovered, np.array([[0.6, 0.8]], dtype=np.float32), atol=1e-6)
        finally:
            client.close()

    @patch("openai.OpenAI")
    def test_non_retryable_400_raises_without_retry(self, mock_openai):
        import openai

        request = httpx.Request("POST", "https://emb/v1/embeddings")
        response = httpx.Response(400, request=request)
        error = openai.BadRequestError("bad request", response=response, body=None)
        mock_openai.return_value.embeddings.create.side_effect = error

        client = OpenAIEmbeddingClient(
            api_key="emb-key",
            model="Qwen/Qwen3-Embedding-8B",
            base_url="https://emb/v1",
            max_retries=2,
        )
        try:
            with self.assertRaises(openai.BadRequestError):
                client.encode(["a"])
            self.assertEqual(mock_openai.return_value.embeddings.create.call_count, 1)
        finally:
            client.close()

    @patch("openai.OpenAI")
    def test_close_releases_transport_and_blocks_subsequent_encode(self, mock_openai):
        client = OpenAIEmbeddingClient(api_key="emb-key", model="Qwen/Qwen3-Embedding-8B", base_url="https://emb/v1")
        http_client = client._http_client
        client.close()
        self.assertTrue(http_client.is_closed)
        with self.assertRaises(RuntimeError):
            client.encode(["a"])


if __name__ == "__main__":
    unittest.main()
