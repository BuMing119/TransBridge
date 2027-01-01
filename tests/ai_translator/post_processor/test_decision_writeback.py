import pytest

from transbridge.ai_translator.post_processor import PostProcessExecutionResult
from transbridge.ai_translator.post_processor.base import PostProcessIssue, PostProcessResult
from transbridge.ai_translator.post_processor.decision_writeback import apply_decisions
from transbridge.ai_translator.post_processor.polisher import PolishResult
from transbridge.ai_translator.post_processor.post_processor import PostProcessor, PostProcessorConfig
from transbridge.ai_translator.post_processor.refinement_response import RefineResult
from transbridge.ai_translator.post_processor.review_decision import ArbiterDecision
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection


@pytest.mark.parametrize("apply_changes", [False, True])
def test_review_writeback_preserves_pending_missing_and_preview_entries(apply_changes):
    verdicts = {"polished": "pass", "refined": "pass", "original": "pass", "rejected": "reject", "pending": "pending"}
    entries = [TranslationEntry(key, key, "source", "before", 3, None) for key in [*verdicts, "missing"]]
    captured = tuple(entries)
    original = [entry.snapshot() for entry in entries]
    refined = {key: RefineResult(key, "before", "after refine") for key in verdicts if key != "original"}
    polished = {"polished": PolishResult("polished", "before", "after polish")}
    decisions = {key: ArbiterDecision(key, verdict, "review", 1.0, "") for key, verdict in verdicts.items()}
    result = PostProcessResult()
    counts = apply_decisions(entries, refined, polished, decisions, result, apply_changes=apply_changes)
    assert [entry.snapshot() for entry in captured] == original
    assert counts == PostProcessExecutionResult(passed=3, rejected=1, pending=1)
    assert result.needs_review == ["pending"]
    if apply_changes:
        assert [(entry.translation, entry.stage) for entry in entries[:4]] == [
            ("after polish", 1),
            ("after refine", 1),
            ("before", 1),
            ("before", 0),
        ]
        assert [entry.snapshot() for entry in entries[4:]] == original[4:]
    else:
        assert [entry.snapshot() for entry in entries] == original


def test_collection_review_commits_changed_rows_once_and_keeps_captured_entries():
    entries = [
        TranslationEntry(key, key, "source", "before", stage, None) for key, stage in (("a", 3), ("b", 2), ("c", 1))
    ]
    collection = TranslationEntryCollection(entries)
    revision = collection.collection_revision
    processor = PostProcessor(
        PostProcessorConfig(enable_quality_gate=False, enable_llm_arbitration=False, enable_refinement=False)
    )
    result = processor.process(collection)
    assert result.execution_result.passed == 3
    assert collection.collection_revision == revision.next()
    assert [entry.stage for entry in collection] == [1, 1, 1]
    assert [entry.stage for entry in entries] == [3, 2, 1]
    assert collection.get(entries[2].identity) is entries[2]


def test_stage_reset_writes_only_errors_and_rejects_ambiguous_ids():
    entries = [TranslationEntry("shared", key, "source", "before", 3, None) for key in ("a", "b")]
    collection = TranslationEntryCollection(entries)
    processor = PostProcessor(PostProcessorConfig(reset_stage_on_error=True))
    result = PostProcessResult()
    result.add_issue(PostProcessIssue("a", "broken", "error", "reason", "source", "before"))
    result.add_issue(PostProcessIssue("shared", "broken", "error", "reason", "source", "before"))
    with pytest.raises(ValueError, match="完整 EntryKey"):
        processor.update_entry_stages(collection, result)
    assert [entry.stage for entry in collection] == [3, 3]
    result.issues[1].entry_id = "b"
    result.issues[1].severity = "warning"
    assert processor.update_entry_stages(collection, result) == {"reset_to_untranslated": 1, "kept_for_review": 1}
    assert [entry.stage for entry in collection] == [0, 3]


@pytest.mark.parametrize(
    ("id_severity", "key_severity", "reset"),
    [("error", "error", True), ("warning", "error", True), ("error", "warning", True), ("warning", "warning", False)],
)
def test_stage_reset_combines_aliases_before_counting_and_writing(id_severity, key_severity, reset):
    first, second = [TranslationEntry(f"id-{key}", key, "source", "before", 3, None) for key in ("a", "b")]
    collection = TranslationEntryCollection([first, second])
    revision = collection.collection_revision
    result = PostProcessResult()
    for alias, severity in ((first.id, id_severity), (second.id, "error"), (first.key, key_severity)):
        result.add_issue(PostProcessIssue(alias, "broken", severity, "reason", "source", "before"))

    processor = PostProcessor(PostProcessorConfig(reset_stage_on_error=True))
    stats = processor.update_entry_stages(collection, result)

    assert stats == {"reset_to_untranslated": 2 if reset else 1, "kept_for_review": 0 if reset else 1}
    assert collection.collection_revision == revision.next()
    assert [entry.stage for entry in collection] == [0 if reset else 3, 0]
    assert collection.get(first.identity).revision == (first.revision.next() if reset else first.revision)
    assert collection.get(second.identity).revision == second.revision.next()
