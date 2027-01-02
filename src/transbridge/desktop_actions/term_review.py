# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Review the same terminology facts in either conversation, without importing a tool registry."""

from dataclasses import asdict, fields
from datetime import datetime
from enum import Enum

from transbridge.application.terminology.ports import PageRequest, SnapshotCursor
from transbridge.application.terminology_sync.draft_import_models import DraftImportChoice
from transbridge.application.terminology_sync.inbound import INBOUND_PAGE_SIZE, InboundReviewDecision, InboundReviewPage
from transbridge.application.terminology_sync.result_rows import proposal_rows


def json_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if hasattr(value, "__dataclass_fields__"):
        return json_value(asdict(value))
    if isinstance(value, dict):
        return {str(key): json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [json_value(item) for item in value]
    return value


def plan_page(service, ref, cursor=None, *, limit=100):
    request = PageRequest(limit=limit, cursor=SnapshotCursor.decode(cursor) if cursor else None)
    page = service.page_plan(ref, request)
    return {
        "items": json_value(page.items),
        "next_cursor": None if page.next_cursor is None else page.next_cursor.encode(),
        "total": page.total,
        "plan_hash": page.snapshot_digest,
    }


def plan_preview(service, summary, *, limit=100):
    page = plan_page(service, summary.ref, limit=limit)
    del page["plan_hash"]  # Already included in the immutable summary reference.
    return {**json_value(summary), **page}


def inbound_summary(item):
    return {"change_set_id": item.change_set_id, "created_at": item.created_at.isoformat(), "total": len(item.items)}


def inbound_page(value, offset, *, limit=INBOUND_PAGE_SIZE):
    page = InboundReviewPage.from_items(value.items, offset, limit)
    data = {field.name: json_value(getattr(value, field.name)) for field in fields(value) if field.name != "items"}
    end = page.offset + len(page.items)
    data.update(
        items=json_value(page.items),
        offset=page.offset,
        total=page.total,
        next_offset=end if end < page.total else None,
    )
    return data


def inbound_preview(service, context, args):
    if set(args) != {"change_set_id", "choices"}:
        raise ValueError("请提供入站变化集 change_set_id 和逐项审核 choices")
    change_set = service.get_inbound(context, args["change_set_id"])
    items = {item.item_id: item for item in change_set.items}
    choices = []
    for choice in args["choices"]:
        decision = InboundReviewDecision(choice["decision"])
        expected = (
            {"item_id", "decision", "translation"}
            if decision is InboundReviewDecision.EDIT
            else {"item_id", "decision"}
        )
        if set(choice) != expected:
            raise ValueError("审核项需包含 item_id、decision，并仅在选择 edit 时提供 translation")
        choices.append(DraftImportChoice.from_review(items[choice["item_id"]], decision, choice.get("translation", "")))
    selection = service.prepare_import_selection(context, change_set.change_set_id, tuple(choices))
    proposal = service.preview_import(selection)
    return {
        "proposal_digest": proposal.proposal_digest,
        "counts": json_value(proposal.counts),
        "changes": json_value(proposal_rows(proposal)),
        "diagnostics": list(proposal.diagnostics),
        "committable": proposal.committable,
    }


CHOICES = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "item_id": {"type": "string"},
            "decision": {"type": "string", "enum": [d.value for d in InboundReviewDecision]},
            "translation": {"type": "string", "description": "Replacement text for edit"},
        },
        "required": ["item_id", "decision"],
        "if": {"properties": {"decision": {"const": "edit"}}},
        "then": {"required": ["translation"]},
        "else": {"not": {"required": ["translation"]}},
    },
}
