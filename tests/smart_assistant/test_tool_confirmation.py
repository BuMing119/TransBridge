# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

import pytest

from transbridge.smart_assistant.tool_confirmation import confirmation_rejection


@pytest.mark.parametrize(
    ("name", "current_scope", "confirmed", "elapsed", "expected"),
    [
        ("terminology_sync_inbound_commit", "A", True, 30, None),
        ("terminology_sync_inbound_commit", "A", True, 30.1, "CONFIRMATION_EXPIRED"),
        ("terminology_sync_inbound_commit", "A", False, 31, "CONFIRMATION_DENIED"),
        ("terminology_sync_inbound_commit", "B", False, 31, "CONFIRMATION_SCOPE_CHANGED"),
        ("terminology_sync_mapping_confirmation", "B", True, 1, "CONFIRMATION_SCOPE_CHANGED"),
        ("stop_task", "B", True, 1, None),
    ],
)
def test_confirmation_scope_precedes_refusal_and_expiry(name, current_scope, confirmed, elapsed, expected):
    rejection = confirmation_rejection(
        name,
        "确认",
        initial_context="A",
        current_context=current_scope,
        confirmed=confirmed,
        elapsed=elapsed,
        ttl=30,
    )
    if expected is None:
        assert rejection is None
    else:
        assert rejection.error_category == "permission"
        assert rejection.error_code == expected
