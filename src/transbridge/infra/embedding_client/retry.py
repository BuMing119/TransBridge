# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Retry a failed embedding batch without treating rate limits as a size limit."""

from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from math import isfinite
import time

import httpx


@dataclass(frozen=True)
class EmbeddingRetry:
    delay: float
    batch_size: int


def _retry_after(headers: httpx.Headers) -> float | None:
    for key, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        raw = headers.get(key)
        if not raw:
            continue
        try:
            delay = float(raw) * scale
        except ValueError:
            if key != "retry-after":
                continue
            try:
                date = parsedate_to_datetime(raw)
                if date.tzinfo is None:
                    date = date.replace(tzinfo=UTC)
                delay = date.timestamp() - time.time()
            except (TypeError, ValueError, OverflowError, OSError):
                continue
        if isfinite(delay) and delay >= 0:
            return delay
    return None


def plan_retry(exc: Exception, *, attempt: int, batch_size: int, allow_split: bool) -> EmbeddingRetry | None:
    import openai

    delay = None
    can_split = allow_split and batch_size > 1
    if isinstance(exc, (openai.APIStatusError, httpx.HTTPStatusError)):
        status = exc.response.status_code
        headers = exc.response.headers
        hint = headers.get("x-should-retry", "").strip().lower()
        retryable = status in (408, 409, 429) or status >= 500 or (status == 413 and can_split)
        if hint == "false" or (hint != "true" and not retryable):
            return None
        delay = _retry_after(headers)
        # A long server cooldown exceeds the interactive wait budget. Never retry early.
        if delay is not None and delay > 60:
            return None
        reduce_size = status in (408, 413, 500, 502, 504)
    elif isinstance(exc, (openai.APIConnectionError, httpx.TransportError)):
        timeout = exc.__cause__ if isinstance(exc, openai.APITimeoutError) and exc.__cause__ else exc
        reduce_size = isinstance(timeout, (openai.APITimeoutError, httpx.ReadTimeout, httpx.WriteTimeout))
    else:
        return None

    if delay is None:
        delay = 0.5 * 2 ** min(attempt, 3)
    return EmbeddingRetry(delay, batch_size // 2 if can_split and reduce_size else batch_size)
