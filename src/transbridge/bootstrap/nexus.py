# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compose a Nexus client for one saved or candidate credential generation."""

from collections.abc import Callable

from transbridge.nexus.client import NexusClient, NexusTransport


def build_nexus_client(
    api_key: str,
    *,
    transport: NexusTransport | None = None,
    is_current: Callable[[], bool] | None = None,
    on_unauthorized: Callable[[], None] | None = None,
) -> NexusClient:
    return NexusClient(api_key, transport=transport, is_current=is_current, on_unauthorized=on_unauthorized)
