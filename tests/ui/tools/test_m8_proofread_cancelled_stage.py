"""A completed proofread candidate keeps its stage through cancellation and later merge."""

from concurrent.futures import CancelledError
import json
from types import SimpleNamespace

import pytest

from transbridge.ai_translator.post_processor.proofread_pipeline import ProofreadPipeline
from transbridge.application.translation.proofread_stage import ProofreadStage
from transbridge.application.translation.result_merge import merge_result_entries
from transbridge.application.translation.saved_candidates import saved_candidate_change
from transbridge.application.translation.task_entry_results import TaskEntryResults
from transbridge.application.translation.task_result_recovery import recovery_result_rows
from transbridge.application.translation.task_scope import SourceTask
from transbridge.converter.translation_entry import STAGE_QUESTIONABLE, STAGE_TRANSLATED, TranslationEntry
from transbridge.ui.tools.ai_translator.source_outcome import SourceOutcome


@pytest.mark.parametrize(
    ("cancelled", "review", "text", "expected_stage"),
    [
        (True, "needs_review", "您好", STAGE_QUESTIONABLE),
        (False, "needs_review", "您好", STAGE_QUESTIONABLE),
        (True, "needs_review", "你好", STAGE_QUESTIONABLE),
        (True, "revised", "您好", STAGE_TRANSLATED),
    ],
    ids=["cancel-second-batch", "normal-completion", "stage-only", "ordinary-revision"],
)
def test_saved_proofread_candidate_merges_text_and_stage_together(cancelled, review, text, expected_stage):
    entries = tuple(TranslationEntry(key, key, "Hello", "你好", STAGE_TRANSLATED, "") for key in ("a", "b", "c"))
    first, second, third = entries

    class Client:
        def chat(self, messages, _tokens):
            (item,) = json.loads(messages[-1]["content"])["entries"]
            if cancelled and item["entry_key"] == second.identity.to_dict():
                raise CancelledError
            return {
                "results": [
                    {
                        "entry_key": item["entry_key"],
                        "final_translation": text,
                        "review_status": review,
                        "review_reason": "根据对话语境校对称呼。",
                    }
                ]
            }

    stage = ProofreadStage(Client(), max_items=1)
    pipeline = ProofreadPipeline(None, SimpleNamespace(enable_proofread=True), proofread_stage=stage)
    results = pipeline.process(entries, max_workers=1)
    task = SourceTask("source", "Source", None, None, (), entries)
    ledger = TaskEntryResults((task,), "m8")
    outcome = SourceOutcome(task, polish=results, cancelled=cancelled)
    ledger.ingest((outcome,), tuple(ledger.entries), cancelled=cancelled)

    completed = results[first.id]
    assert completed.processing_status == "completed"
    assert completed.review_status == review
    assert not ledger.applied_keys
    assert all((entry.translation, entry.stage) == ("你好", STAGE_TRANSLATED) for entry in entries)
    if cancelled:
        assert not completed.accepted
        assert completed.polished_translation == first.translation
        assert ledger.ready_keys == {first.identity}
        assert ledger.entries[second.identity].status == "cancelled"
        assert ledger.entries[third.identity].status == "not_started"
        for entry in (second, third):
            assert results[entry.id].target_stage is None
            row = ledger.entries[entry.identity]
            assert (row.text, row.stage) == (entry.translation, entry.stage)
    else:
        assert completed.accepted
        assert completed.polished_translation == text
        assert ledger.ready_keys == set(ledger.entries)

    saved = [saved_candidate_change(row) for row in recovery_result_rows(ledger)]
    assert {change.base.entry_key for change in saved} == ledger.ready_keys
    base = {change.base.entry_key: change.base for change in saved}
    incoming = {change.incoming.entry_key: change.incoming for change in saved}
    merge = merge_result_entries(base, base, incoming)
    assert {row.entry_key: (row.translation, row.stage) for row in merge.applied} == dict.fromkeys(
        ledger.ready_keys, (text, expected_stage)
    )
