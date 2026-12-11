import pytest

from transbridge.ai_translator.post_processor import PostProcessExecutionResult
from transbridge.ai_translator.post_processor.base import PostProcessResult
from transbridge.ai_translator.post_processor.decision_writeback import apply_decisions
from transbridge.ai_translator.post_processor.polisher import PolishResult
from transbridge.ai_translator.post_processor.refinement_response import RefineResult
from transbridge.ai_translator.post_processor.review_decision import ArbiterDecision
from transbridge.converter.translation_entry import TranslationEntry


@pytest.mark.parametrize("apply_changes", [False, True])
def test_review_writeback_preserves_pending_missing_and_preview_entries(apply_changes):
    verdicts = {"polished": "pass", "refined": "pass", "original": "pass", "rejected": "reject", "pending": "pending"}
    entries = [TranslationEntry(key, key, "source", "before", 3, None) for key in [*verdicts, "missing"]]
    original = [entry.snapshot() for entry in entries]
    refined = {key: RefineResult(key, "before", "after refine") for key in verdicts if key != "original"}
    polished = {"polished": PolishResult("polished", "before", "after polish")}
    decisions = {key: ArbiterDecision(key, verdict, "review", 1.0, "") for key, verdict in verdicts.items()}
    result = PostProcessResult()
    counts = apply_decisions(entries, refined, polished, decisions, result, apply_changes=apply_changes)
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
