# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Chat operations shared by request execution and source-input recovery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from transbridge.smart_assistant.conversation_manager import ConversationManager
    from transbridge.smart_assistant.session_controller import SessionController


@dataclass(frozen=True, slots=True)
class RequestChat:
    conversation: ConversationManager
    controller: SessionController
    invalidate_pending: Callable[[], None]
    abort_execution: Callable[[], None]
