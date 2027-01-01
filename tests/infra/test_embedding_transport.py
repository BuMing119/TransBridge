# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise the real SDK and local retry policy over an in-memory HTTP transport."""

from contextlib import contextmanager
from email.utils import formatdate
import json
import logging
import threading
from unittest.mock import patch

import httpx
import numpy as np
import openai
import pytest

from transbridge.infra.embedding_client import OpenAIEmbeddingClient
from transbridge.infra.embedding_client.client import EmbeddingCancelledError


@contextmanager
def _client(handler, **kwargs):
    transport = httpx.MockTransport(handler)
    with patch.object(httpx.HTTPTransport, "handle_request", side_effect=transport.handle_request):
        client = OpenAIEmbeddingClient("test-key", "test-model", base_url="https://test.invalid/v1", **kwargs)
        try:
            assert client.available
            yield client
        finally:
            client.close()


def _success(inputs):
    # Each input has a distinct direction so sorting and normalization are observable.
    rows = [{"embedding": [1.0, float(text)], "index": i} for i, text in enumerate(inputs)]
    return httpx.Response(200, json={"data": rows[::-1], "model": "test-model"})


def test_307_redirect_keeps_body_and_returns_vectors_in_input_order():
    def endpoint(request):
        if request.url.path == "/v1/embeddings":
            return httpx.Response(307, headers={"Location": "/routed/embeddings"})
        assert request.url.path == "/routed/embeddings"
        assert request.method == "POST"
        return _success(json.loads(request.content)["input"])

    with _client(endpoint) as client:
        vectors = client.encode(["0", "1"])
        np.testing.assert_allclose(vectors, [[1.0, 0.0], [2**-0.5, 2**-0.5]])


@pytest.mark.parametrize(
    ("status", "headers", "expected_delay"),
    [
        (429, {"Retry-After": "2"}, 2),
        (429, {"Retry-After": "2", "Retry-After-Ms": "1250"}, 1.25),
        (409, {"Retry-After": formatdate(1004, usegmt=True)}, 4),
        (503, {"Retry-After": "bad"}, 0.5),
        (400, {"x-should-retry": "true"}, 0.5),
    ],
)
def test_retry_delay_and_non_size_related_failures(status, headers, expected_delay):
    received = []

    def endpoint(request):
        received.append(json.loads(request.content)["input"])
        if len(received) == 1:
            return httpx.Response(status, headers=headers, json={"detail": "please retry"})
        return _success(received[-1])

    with (
        _client(endpoint) as client,
        patch.object(client._cancel_event, "wait", return_value=False) as wait,
        patch("transbridge.infra.embedding_client.retry.time.time", return_value=1000),
    ):
        client.encode(["1", "2"])
        wait.assert_called_once_with(expected_delay)
        assert received == [["1", "2"], ["1", "2"]]


@pytest.mark.parametrize("status", [408, 413, 500, 502, 504, "timeout"])
def test_retry_reduces_later_batches_until_end_of_encode_and_only_counts_success(status):
    received = []
    progress = []

    def endpoint(request):
        inputs = json.loads(request.content)["input"]
        received.append(inputs)
        if len(received) == 2:
            if status == "timeout":
                raise httpx.ReadTimeout("slow model", request=request)
            return httpx.Response(status, json={"code": 50500})
        return _success(inputs)

    with _client(endpoint, batch_size=4) as client, patch.object(client._cancel_event, "wait", return_value=False):
        texts = [str(n) for n in range(11)]
        vectors = client.encode_with_progress(texts, lambda done, total: progress.append((done, total)))
        assert [len(batch) for batch in received] == [4, 4, 2, 2, 2, 1]
        assert progress == [(4, 11), (6, 11), (8, 11), (10, 11), (11, 11)]
        np.testing.assert_allclose(vectors[:, 1] / vectors[:, 0], np.arange(11))
        client.encode(texts[:4])
        assert received[-1] == texts[:4]


@pytest.mark.parametrize(
    ("status", "headers", "sizes"),
    [
        (500, {}, [8, 4, 2]),
        (503, {}, [8, 8, 8]),
        (500, {"x-should-retry": "false"}, [8]),
        (429, {"retry-after": "120"}, [8]),
    ],
)
def test_retry_budget_bounds_failures_and_never_logs_server_body(status, headers, sizes, caplog):
    requests = []

    def endpoint(request):
        requests.append(len(json.loads(request.content)["input"]))
        return httpx.Response(status, headers=headers, json={"detail": "private request echoed"})

    with (
        _client(endpoint) as client,
        patch.object(client._cancel_event, "wait", return_value=False),
        caplog.at_level(logging.INFO, logger="transbridge.infra.embedding_client"),
        pytest.raises(openai.APIStatusError),
    ):
        client.encode(["private input"] * 8)
    assert requests == sizes
    assert "private" not in caplog.text
    assert "test-key" not in caplog.text


@pytest.mark.parametrize(
    "rows",
    [
        [{"index": 0, "embedding": [1]}],
        [{"index": 0, "embedding": [1]}, {"index": 0, "embedding": [2]}],
        [{"index": 2, "embedding": [1]}, {"index": 0, "embedding": [2]}],
        [{"index": 0, "embedding": [1]}, {"embedding": [2]}],
        [{"index": 1, "embedding": [1]}, {"index": 0, "embedding": [2, 3]}],
        [{"index": 1, "embedding": []}, {"index": 0, "embedding": []}],
        [{"index": 1, "embedding": [1]}, {"index": 0, "embedding": [1e80]}],
    ],
)
def test_invalid_batch_cannot_shift_term_rows_or_publish_a_dimension(rows):
    with _client(lambda _: httpx.Response(200, json={"data": rows})) as client:
        with pytest.raises(ValueError):
            client.encode(["0", "1"])
        assert client.dimension == 0


def test_vector_dimensions_must_match_between_batches():
    def endpoint(request):
        width = int(json.loads(request.content)["input"][0])
        return httpx.Response(200, json={"data": [{"embedding": [1] * width, "index": 0}]})

    with _client(endpoint, batch_size=1) as client:
        with pytest.raises(ValueError, match="dimensions"):
            client.encode(["3", "2"])
        assert client.dimension == 0


def test_close_wakes_long_retry_and_cannot_reopen():
    entered_wait = threading.Event()
    errors = []

    def worker():
        try:
            client.encode(["1"])
        except Exception as exc:
            errors.append(exc)

    with _client(lambda _: httpx.Response(429, headers={"Retry-After": "20"})) as client:
        wait = client._cancel_event.wait

        def wait_until_cancelled(delay):
            entered_wait.set()
            return wait(delay)

        with patch.object(client._cancel_event, "wait", side_effect=wait_until_cancelled):
            thread = threading.Thread(target=worker)
            thread.start()
            assert entered_wait.wait(2)
            client.close()
            thread.join(2)
        assert not thread.is_alive()
        assert isinstance(errors[0], EmbeddingCancelledError)
        client.cancel()
        assert not client.available
        with pytest.raises(RuntimeError, match="closed"):
            client.encode([])


def test_cancel_from_progress_does_not_send_the_next_batch():
    received = []

    def endpoint(request):
        received.append(json.loads(request.content)["input"])
        return _success(received[-1])

    with _client(endpoint, batch_size=1) as client:
        with pytest.raises(EmbeddingCancelledError):
            client.encode_with_progress(["0", "1"], lambda *_: client.cancel())
        assert received == [["0"]]
        assert client.dimension == 0
        np.testing.assert_allclose(client.encode(["0"]), [[1, 0]])


def test_cancel_then_failed_recovery_is_unavailable_without_exposing_credentials(caplog):
    with _client(lambda _: _success(["0"])) as client:
        client.cancel()
        with patch("openai.OpenAI", side_effect=ValueError("Invalid key test-key")):
            with pytest.raises(RuntimeError, match="Failed to initialize"):
                client.encode(["0"])
        assert not client.available
        assert "test-key" not in client.error_message
        assert "test-key" not in caplog.text


def test_zero_retry_budget_disables_automatic_batch_reduction():
    received = []

    def endpoint(request):
        received.append(len(json.loads(request.content)["input"]))
        return httpx.Response(413)

    with _client(endpoint, max_retries=0) as client, pytest.raises(openai.APIStatusError):
        client.encode(["0", "1"])
    assert received == [2]
