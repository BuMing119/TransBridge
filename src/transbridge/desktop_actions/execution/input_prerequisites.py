# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Report missing source data for the current desktop operation."""

from transbridge.application.preflight.inputs import original_available

from .types import DesktopResult


def source_slot_for(ctx, entry):
    app = getattr(ctx, "app_context", None) or ctx
    slots = getattr(app, "slots", {})
    captured = getattr(ctx, "captured_source_key", None)
    if captured in slots and slots[captured].collection.get(entry.identity) is not None:
        return slots[captured]
    return next((slot for slot in slots.values() if slot.collection.get(entry.identity) is not None), None)


def source_input_failure(entries) -> DesktopResult | None:
    """Check only the rows admitted for this translation or import."""
    if all(original_available(entry) for entry in entries):
        return None
    return DesktopResult.fail(
        "本次操作缺少原文，请补充对应来源输入后重试。",
        error_code="SOURCE_INPUT_REQUIRED",
    )
